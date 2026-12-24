"""Publish explicitly reviewed native rosters and official documents.

Use for editions without a supported contest-level judge source, or organizer
days split from one annual roster. Review files keep exact task identities and
document associations; publication uses the same validation, archive and RPC as
the admin editor. The default only prepares drafts.
"""

import argparse
import copy
import json
from pathlib import Path
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from catalog.fetch_raw_contests import atomic_json  # noqa: E402
from catalog.catalog_maintenance import MaintenanceApp  # noqa: E402
from catalog.publish_raw_contests import ensure_archive_space  # noqa: E402
from storage.admin import empty_links, validate_form  # noqa: E402
from storage.app import StorageApp, StorageError, read_environment  # noqa: E402
from storage.archive import ArchiveStore  # noqa: E402
from storage.refresh import policy  # noqa: E402


def identity(key):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'ps-checklist:reviewed-contest:' + key))


def validate_archives(edition, contest, files, skipped):
    """Only explicitly reviewed online editorials may remain source links."""
    materials = [*contest['materials'], *contest.get('problemMaterials', [])]
    online = set(edition.get('onlineEditorialUrls', []))
    if any(not any(m['url'] == url for m in materials)
            or any(m['url'] == url and m['role'] != 'editorial' for m in materials)
            for url in online):
        raise StorageError('Reviewed online URLs must refer only to selected editorials.')
    urls = {m['url'] for m in materials}
    if (set(skipped) != online or len(files) != len(urls - online)
            or {f['sourceUrl'] for f in files} != urls - online):
        raise StorageError('A reviewed document did not return an archivable file.')
    for proof in edition.get('archiveProofs', []):
        if not any(f['sourceUrl'] == proof['url'] and f.get('sha256') == proof['sha256']
                and f.get('size') == proof['size'] for f in files):
            raise StorageError('A selected document differs from its reviewed checksum or size.')


def prepare(review, edition, catalog):
    key = review['year'] + ':' + edition['key']
    contest = {'id': identity(key), 'title': edition['title'], 'year': review['year'],
        'category': edition['category'], 'link': {**empty_links(True), **edition['link']},
        'problems': [], 'materials': copy.deepcopy(edition['materials']), 'problemMaterials': []}
    if edition.get('contestLabel'):
        contest['contestLabel'] = edition['contestLabel']
    if any(c['id'] != contest['id'] and any(url and c['link'].get(judge) == url
            for judge, url in edition['link'].items() if judge not in ('official', 'standings'))
            for c in catalog['contests']):
        raise StorageError('A reviewed judge URL belongs to a different contest.')
    by_url = {url: p for p in catalog['problems'] for url in p['link'].values() if url}
    problems, rules = [], {}
    for position, task in enumerate(edition['problems']):
        matches = {by_url[url]['id']: by_url[url] for url in task['link'].values() if url in by_url}
        if len(matches) > 1:
            raise StorageError('Reviewed task URLs belong to different shared problems.')
        problem = copy.deepcopy(next(iter(matches.values()))) if matches else {
            'id': identity(key + ':task:' + str(position)), 'title': task['title'],
            'link': {**empty_links(), **task['link']}}
        for judge, url in task['link'].items():
            if problem['link'].get(judge) not in (None, url):
                raise StorageError('A reviewed task would replace an existing judge identity.')
            problem['link'][judge] = url
        if problem['id'] in rules:
            raise StorageError('A reviewed roster repeats a shared problem.')
        problems.append(problem)
        rules[problem['id']] = policy(problem,
            catalog.get('refresh', {}).get('problems', {}).get(problem['id']), problem=True)
        contest['problems'].append({'problemId': problem['id'], 'index': task['index']})
        contest['problemMaterials'].extend({'problemId': problem['id'], **material}
            for material in task['materials'])
    versions = {kind: {key: value for key, value in catalog['versions'].get(kind, {}).items()
        if key in ({contest['id']} if kind == 'contests' else set(rules))}
        for kind in ('contests', 'problems')}
    body = {'contest': contest, 'problems': problems, 'versions': versions,
        'refresh': {'contest': {'source': None, 'manual': [
            'title', 'year', 'category', 'problems', 'link.official'], 'fields': {}}, 'problems': rules}}
    validate_form(body)
    return body


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--env-file', type=Path, default=ROOT / '.env.storage')
    parser.add_argument('--direct-db', action='store_true')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--only', action='append')
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    review = json.loads(args.review.read_text())
    app = MaintenanceApp(read_environment(args.env_file), direct_db=args.direct_db)
    catalog = app.rpc('catalog', 'admin_catalog', {}, privileged=True)
    store = ArchiveStore(app.config) if args.publish else None
    for edition in review['contests']:
        if args.only and edition['key'] not in args.only:
            continue
        key = edition['key']
        body = prepare(review, edition, catalog)
        current = next((c for c in catalog['contests'] if c['id'] == body['contest']['id']), None)
        if current:
            if (current['title'] != body['contest']['title']
                    or current['category'] != body['contest']['category']
                    or current['problems'] != body['contest']['problems']):
                raise StorageError('The existing reviewed edition differs; review it in the admin editor.')
            files_path = args.output / (key + '-archives.json')
            files = json.loads(files_path.read_text()) if files_path.exists() else []
            atomic_json(args.output / (key + '-receipt.json'), {
                'status': 'published', 'contestId': current['id'], 'reconciled': True,
                'problemCount': len(current['problems']),
                'archivedFiles': len({m['archiveId'] for m in [*current['materials'],
                    *current.get('problemMaterials', [])] if m.get('archiveId')}),
                'archivedBytes': sum(f['size'] for f in files)})
            print(f'{key}: already published', flush=True)
            continue
        atomic_json(args.output / (key + '-draft.json'), body)
        if not args.publish:
            print(f'{key}: ready, {len(body["problems"])} problems', flush=True)
            continue
        contest, files = body['contest'], []
        try:
            ensure_archive_space(store)
            contest, files, skipped = store.prepare(body['contest'])
            validate_archives(edition, contest, files, skipped)
            atomic_json(args.output / (key + '-archives.json'), files)
            catalog = app.rpc('catalog', 'admin_publish_archived', {
                'p_contest': contest, 'p_problems': body['problems'],
                'p_versions': body['versions'], 'p_refresh': body['refresh'],
                'p_archives': files}, privileged=True)
            receipt = {'status': 'published', 'contestId': contest['id'],
                'problemCount': len(body['problems']), 'archivedFiles': len(files),
                'archivedBytes': sum(f['size'] for f in files), 'sourceOnlyLinks': len(skipped)}
            atomic_json(args.output / (key + '-receipt.json'), receipt)
            print(key + ': ' + json.dumps(receipt), flush=True)
        except StorageError as error:
            atomic_json(args.output / (key + '-receipt.json'), {
                'status': 'blocked', 'code': error.code, 'reason': str(error)})
            print(f'{key}: blocked: {error}', flush=True)
            # Reload after an ambiguous RPC response before any further writes.
            catalog = app.rpc('catalog', 'admin_catalog', {}, privileged=True)
            if any(c == contest for c in catalog['contests']):
                atomic_json(args.output / (key + '-receipt.json'), {
                    'status': 'published', 'contestId': contest['id'], 'reconciled': True,
                    'problemCount': len(body['problems']), 'archivedFiles': len(files),
                    'archivedBytes': sum(f['size'] for f in files)})
                print(f'{key}: publication confirmed after reloading', flush=True)


if __name__ == '__main__':
    main()
