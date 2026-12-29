"""Save a private copy of the online database and notes. Online data is only read.

Copies go to local/hosted-backups/<UTC time>/ and contain accounts and private
notes, so never publish them. Archived PDFs are not copied again: the script
checks that local/files already has each one.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.deploy_database import connection, environment, psql  # noqa: E402
from storage.archive import LOCAL_ROOT, ArchiveStore  # noqa: E402
from storage.problem_extras import KEY  # noqa: E402

BACKUPS = ROOT / 'local/hosted-backups'
IMAGE = 'postgres:17-alpine'
# Everything the site owns. Supabase recreates its other schemas itself.
SCHEMAS = ('auth', 'public', 'catalog', 'user_data', 'archive', 'app_private', 'supabase_migrations')
COUNTS_SQL = f"""
    SELECT n.nspname||'.'||c.relname||' '||(xpath('/row/n/text()',query_to_xml(
        format('SELECT count(*) AS n FROM %I.%I',n.nspname,c.relname),false,true,'')))[1]::text
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE c.relkind IN ('r','p') AND n.nspname IN ({','.join(f"'{name}'" for name in SCHEMAS)}) ORDER BY 1;"""
NOTES_SQL = "SELECT object_key FROM user_data.problem_notes;"
FILES_SQL = "SELECT DISTINCT payload->>'sha256' FROM archive.objects;"


def read(config, sql):
    result = psql(config, 'SET default_transaction_read_only=on;\n' + sql)
    return result.removeprefix('SET').strip().splitlines()


def dump_database(config, target):
    values = connection(config)
    # Only variable names appear in the process list, never the password.
    command = ['docker', 'run', '--rm', '--network', 'host', *(part for name in values for part in ('--env', name)),
               IMAGE, 'pg_dump', '-Fc', '--no-owner', *(f'--schema={name}' for name in SCHEMAS)]
    with target.open('xb') as stream:
        completed = subprocess.run(command, stdout=stream, stderr=subprocess.PIPE, env={**os.environ, **values})
    if completed.returncode:
        raise ValueError('The database copy failed.\n' + completed.stderr.decode(errors='replace').strip())
    # A cut-off file has no readable table of contents.
    with target.open('rb') as stream:
        listing = subprocess.run(['docker', 'run', '--rm', '-i', IMAGE, 'pg_restore', '--list'],
                                 stdin=stream, capture_output=True, text=True)
    if listing.returncode or 'TABLE DATA user_data practice_sessions' not in listing.stdout:
        raise ValueError('The database copy cannot be read back.')


def copy_notes(client, bucket, expected, folder):
    """Copy every note in the bucket. Return their number and the keys the database expects but R2 lacks."""
    found = set()
    for page in client.get_paginator('list_objects_v2').paginate(Bucket=bucket):
        for item in page.get('Contents', []):
            key = item['Key']
            if not KEY.fullmatch(key):
                raise ValueError(f'Unexpected file in the notes bucket: {key}')
            target = folder / key
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(client.get_object(Bucket=bucket, Key=key)['Body'].read())
            found.add(key)
    return len(found), sorted(set(expected) - found)


def missing_files(hashes, folder=LOCAL_ROOT):
    return sorted(name for name in hashes if not (folder / name).is_file())


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(ROOT / '.env.deployment'))
    config = environment(parser.parse_args().config)
    if not config.get('R2_NOTES_BUCKET'):
        raise ValueError('Set R2_NOTES_BUCKET in .env.deployment.')
    os.umask(0o077)
    BACKUPS.mkdir(parents=True, exist_ok=True)
    BACKUPS.chmod(0o700)
    target = BACKUPS / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    temporary = Path(tempfile.mkdtemp(prefix='.tmp-', dir=BACKUPS))
    try:
        counts = dict(line.rsplit(' ', 1) for line in read(config, COUNTS_SQL))
        dump_database(config, temporary / 'database.dump')
        notes, lost_notes = copy_notes(ArchiveStore(config).client(), config['R2_NOTES_BUCKET'],
                                       read(config, NOTES_SQL), temporary)
        lost_files = missing_files(read(config, FILES_SQL))
        (temporary / 'summary.json').write_text(json.dumps({
            'rows': {name: int(count) for name, count in counts.items()}, 'notes': notes,
            'notesMissingOnline': lost_notes, 'filesMissingLocally': lost_files}, indent=2) + '\n')
        files = sorted(path for path in temporary.rglob('*') if path.is_file())
        (temporary / 'SHA256SUMS').write_text(
            ''.join(f'{digest(path)}  {path.relative_to(temporary)}\n' for path in files))
        temporary.rename(target)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    print(f'Online backup ready: {target}')
    print(f'{sum(map(int, counts.values()))} rows in {len(counts)} tables, {notes} notes.')
    if lost_notes:
        print(f'Warning: {len(lost_notes)} notes in the database have no file online. See summary.json.')
    if lost_files:
        print(f'Warning: {len(lost_files)} PDFs or attachments are not in local/files. '
              'Run scripts/pull_hosted_catalog.py --apply to copy them.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None
