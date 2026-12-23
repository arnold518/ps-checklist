"""Archive selected public DOJ downloads without replacing catalog selections.

Run after backfill_doj_materials.py apply. The default lists pending downloads;
--apply stores verified bytes with the shared archiver and attaches archive IDs.
"""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from storage.app import StorageApp, StorageError, read_environment
from storage.archive import ArchiveStore, LOCAL_ROOT, MAX_FILE


def selected(app):
    offset = 0
    while True:
        rows = app.request('/rest/v1/materials?' + urlencode({
            'select': 'id,contest_id,payload,updated_at', 'is_public': 'eq.true',
            'position': 'not.is.null',
            'payload->>url': 'like.https://doj.kr/*', 'order': 'id',
            'limit': 500, 'offset': offset}), schema='catalog', privileged=True)
        yield from (row for row in rows if not row['payload'].get('archiveId'))
        if len(rows) < 500:
            return
        offset += len(rows)


def attach(app, row, archive_id):
    payload = {**row['payload'], 'archiveId': archive_id}
    app.request('/rest/v1/materials?' + urlencode({
        'id': 'eq.' + row['id'], 'updated_at': 'eq.' + row['updated_at'],
        'is_public': 'eq.true'}), schema='catalog', privileged=True,
        method='PATCH', body={'payload': payload})
    current = app.request('/rest/v1/materials?' + urlencode({
        'select': 'payload,is_public', 'id': 'eq.' + row['id']}),
        schema='catalog', privileged=True)
    if len(current) != 1 or not current[0]['is_public'] or current[0]['payload'] != payload:
        raise StorageError('The selected material changed during archiving; reload and retry.',
                           409, 'STALE_CATALOG')
    # Refresh the parent version so an older admin draft must reload its files.
    if row.get('contest_id'):
        app.request('/rest/v1/contests?' + urlencode({'id': 'eq.' + row['contest_id']}),
            schema='catalog', privileged=True, method='PATCH',
            body={'updated_at': datetime.now(timezone.utc).isoformat()})


def archive_selected(app, store, report, apply=False):
    rows = list(selected(app))
    print(f'{len(rows)} selected DOJ links need archiving ({store.backend}).', flush=True)
    counts = Counter(pending=len(rows))
    cached = {}
    for row in rows:
        url = row['payload']['url']
        if (urlsplit(url).hostname != 'doj.kr'
                or not urlsplit(url).path.startswith(('/api/problem-statements/',
                    '/api/problem-attachments/', '/api/contest-attachments/',
                    '/api/category-attachments/'))):
            raise StorageError('A selected DOJ material is not a supported download URL.')
        if not apply:
            continue
        try:
            if url not in cached:
                if store.backend == 'local' and shutil.disk_usage(LOCAL_ROOT.parent).free < MAX_FILE * 2:
                    raise StorageError('Local disk has insufficient room for DOJ downloads.',
                                       503, 'ARCHIVE_UNAVAILABLE')
                prepared, files, skipped = store.prepare({'materials': [row['payload']]})
                if skipped or len(files) != 1 or 'archiveId' not in prepared['materials'][0]:
                    raise StorageError('The selected DOJ download did not return a file.',
                                       502, 'ARCHIVE_FETCH_FAILED')
                manifest = files[0]
                # Store the object first. A conflicting material update can leave
                # a retained object, but never a reference to missing file bytes.
                app.request('/rest/v1/objects', schema='archive', privileged=True,
                    method='POST', body={'id': manifest['id'], 'owner_id': None,
                        'is_public': True, 'payload': {key: value for key, value in manifest.items()
                            if key not in ('id', 'finalUrl')}})
                cached[url] = manifest
                counts['files'] += 1
                counts['bytes'] += manifest['size']
            manifest = cached[url]
            attach(app, row, manifest['id'])
            counts['archived'] += 1
            record = {'materialId': row['id'], 'url': url, 'status': 'archived', **manifest}
        except StorageError as error:
            counts['failed'] += 1
            record = {'materialId': row['id'], 'url': url, 'status': 'failed',
                      'code': error.code, 'error': str(error)}
        if report is not None:
            report.write(json.dumps(record, ensure_ascii=False) + '\n')
            report.flush()
        print(f'{counts["archived"]} archived, {counts["failed"]} failed: {url}', flush=True)
        if counts['failed'] and record.get('code') in ('ARCHIVE_UNAVAILABLE', 'ARCHIVE_RATE_LIMITED'):
            break
    print(json.dumps(dict(counts)), flush=True)
    return dict(counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env.storage')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--report', type=Path, help='Append per-material archive receipts as JSONL.')
    args = parser.parse_args()
    app = StorageApp(read_environment(args.env_file))
    try:
        store = ArchiveStore(app.config)
        if args.apply and args.report is None:
            parser.error('--apply requires --report to retain archive receipts.')
        if args.report is not None and args.apply:
            with args.report.open('a', encoding='utf-8') as report:
                counts = archive_selected(app, store, report, apply=True)
        else:
            counts = archive_selected(app, store, None)
        return bool(counts.get('failed'))
    except (OSError, StorageError, ValueError) as error:
        sys.exit(str(error))


if __name__ == '__main__':
    sys.exit(main())
