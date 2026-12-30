"""Replace the local preview's shared catalog with a complete copy of the hosted one.

Archived files are copied too, so the local site then works without the hosted
one. Hosted data is only read. Accounts, personal records, judge accounts,
submissions, admin drafts and queued jobs are never downloaded.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402
from scripts.deploy_database import OUTPUT, environment, private_output, psql  # noqa: E402
from storage.archive import LOCAL_ROOT, MAX_FILE, ArchiveStore  # noqa: E402

LOCAL = 'supabase_db_ps-checklist-beta'
IMAGE = 'postgres:17-alpine'
# Shared catalog data only. Add a table here only if it holds no user data.
TABLES = (
    'catalog.contests', 'catalog.problems', 'catalog.categories', 'catalog.contest_problems',
    'catalog.category_entries', 'catalog.statement_variants', 'catalog.materials', 'catalog.problem_testing', 'archive.objects',
    'app_private.boj_contest_sources', 'app_private.boj_problems', 'app_private.boj_contest_slots',
    'app_private.boj_edition_pages', 'app_private.catalog_boj_contests', 'app_private.catalog_boj_problems',
    'app_private.solvedac_difficulty', 'app_private.boj_solvedac_links', 'app_private.doj_solvedac_links',
)
NAMES = ','.join(f"'{name}'" for name in TABLES)
COLUMNS_SQL = f"""SELECT table_schema||'.'||table_name||'.'||column_name||' '||data_type
    FROM information_schema.columns WHERE table_schema||'.'||table_name IN ({NAMES}) ORDER BY 1;"""
COUNTS_SQL = ' UNION ALL '.join(f"SELECT '{name} '||count(*) FROM {name}" for name in TABLES) + ' ORDER BY 1;'
# Hosted account IDs do not exist locally.
CLEAR_ACCOUNTS_SQL = """
    UPDATE app_private.catalog_boj_contests SET reviewed_by=NULL WHERE reviewed_by IS NOT NULL;
    UPDATE app_private.catalog_boj_problems SET reviewed_by=NULL WHERE reviewed_by IS NOT NULL;
"""
# The copied files are read from local/files instead of R2.
LOCAL_FILES_SQL = """
    UPDATE archive.objects SET payload=jsonb_set(payload,'{backend}','"local"') WHERE payload->>'backend'='r2';
"""
FILES_SQL = """SELECT DISTINCT ON (o.payload->>'sha256') jsonb_build_object('id',o.id,'key',o.payload->>'key',
        'sha256',o.payload->>'sha256','type',o.payload->>'contentType','public',m.found)
    FROM archive.objects o CROSS JOIN LATERAL (SELECT o.is_public AND EXISTS(SELECT 1 FROM catalog.materials m
        WHERE m.is_public AND m.payload->>'archiveId'=o.id::text) AS found) m
    ORDER BY o.payload->>'sha256',m.found DESC;"""
# Foreign keys are off while loading, so verify each one that touches a copied table.
CHECK_REFERENCES_SQL = f"""
DO $check$
DECLARE key record; missing bigint;
BEGIN
    FOR key IN
        SELECT c.conname, c.conrelid::regclass AS child, c.confrelid::regclass AS parent,
            string_agg(format('p.%I=c.%I',f.attname,a.attname),' AND ' ORDER BY k.n) AS matches,
            string_agg(format('c.%I IS NOT NULL',a.attname),' AND ' ORDER BY k.n) AS present
        FROM pg_catalog.pg_constraint c
        CROSS JOIN LATERAL unnest(c.conkey,c.confkey) WITH ORDINALITY k(child,parent,n)
        JOIN pg_catalog.pg_attribute a ON a.attrelid=c.conrelid AND a.attnum=k.child
        JOIN pg_catalog.pg_attribute f ON f.attrelid=c.confrelid AND f.attnum=k.parent
        WHERE c.contype='f' AND (c.conrelid IN (SELECT unnest(ARRAY[{NAMES}])::regclass)
            OR c.confrelid IN (SELECT unnest(ARRAY[{NAMES}])::regclass))
        GROUP BY c.oid
    LOOP
        EXECUTE format('SELECT count(*) FROM %s c WHERE %s AND NOT EXISTS(SELECT 1 FROM %s p WHERE %s)',
            key.child,key.present,key.parent,key.matches) INTO missing;
        IF missing>0 THEN
            RAISE EXCEPTION '% rows in % reference % rows absent from the hosted catalog (%)',
                missing,key.child,key.parent,key.conname;
        END IF;
    END LOOP;
END $check$;
"""


def local_psql(sql):
    completed = subprocess.run(['docker', 'exec', '-i', LOCAL, 'psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1',
        '-At', '-U', 'postgres', '-d', 'postgres'], input=sql, text=True, capture_output=True)
    if completed.returncode:
        raise ValueError('Local database command failed; the transaction was rolled back.\n' + completed.stderr.strip())
    return completed.stdout.strip()


def hosted(config, sql):
    result = psql(config, 'SET default_transaction_read_only=on;\n' + sql)
    return result.removeprefix('SET').strip()


def dump(command, target, env=None):
    arguments = [*command, '--data-only', '--no-owner', '--no-privileges', *(f'--table={name}' for name in TABLES)]
    with target.open('x') as stream:
        target.chmod(0o600)
        completed = subprocess.run(arguments, stdout=stream, stderr=subprocess.PIPE, text=True, env=env)
    if completed.returncode:
        target.unlink(missing_ok=True)
        raise ValueError('Database dump failed.\n' + completed.stderr.strip())


def dump_hosted(config, target):
    url = urlsplit(config['SUPABASE_DB_URL'])
    values = {'PGHOST': url.hostname, 'PGPORT': str(url.port or 5432), 'PGDATABASE': unquote(url.path.lstrip('/')),
              'PGUSER': unquote(url.username or 'postgres'), 'PGPASSWORD': unquote(url.password or ''),
              'PGSSLMODE': 'require', 'PGCONNECT_TIMEOUT': '15'}
    # Only variable names appear in the process list, never the password.
    dump(['docker', 'run', '--rm', '--network', 'host', *(part for name in values for part in ('--env', name)),
          IMAGE, 'pg_dump'], target, {**os.environ, **values})


def missing_files(config):
    files = [json.loads(line) for line in hosted(config, FILES_SQL).splitlines()]
    if any(not re.fullmatch('[0-9a-f]{64}', item['key']) or item['key'] != item['sha256'] for item in files):
        raise ValueError('A hosted archive key is not the SHA-256 of its file.')
    return [item for item in files if not (LOCAL_ROOT / item['key']).is_file()], len(files)


def copy_file(api, store, item):
    """Download one published file and keep it only if its checksum matches."""
    if not item['public']:
        raise ValueError(f'Archived file {item["id"]} is not published, so it cannot be downloaded.')
    chunks, size = [], 0
    with requests.get(f'{api}/archive/{item["id"]}', stream=True, timeout=(10, 60)) as response:
        response.raise_for_status()
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > MAX_FILE:
                raise ValueError(f'Archived file {item["id"]} is too large.')
            chunks.append(chunk)
    body = b''.join(chunks)
    if hashlib.sha256(body).hexdigest() != item['sha256']:
        raise ValueError(f'Archived file {item["id"]} failed its checksum.')
    store.put(item['key'], body, item['type'])


def copy_files(api, items):
    # A local store by construction: production R2 keys are never used here.
    store = ArchiveStore({'SUPABASE_URL': 'http://127.0.0.1:54321'})
    failures = []

    def attempt(item):
        for remaining in (2, 1, 0):
            try:
                return copy_file(api, store, item)
            except (requests.RequestException, ValueError) as error:
                if not remaining:
                    failures.append(str(error))

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(attempt, items))
    if failures:
        raise ValueError(f'{len(failures)} archived files were not copied; the local catalog is unchanged.\n'
                         + '\n'.join(failures[:5]))


def load(source):
    local_psql('BEGIN; SET LOCAL session_replication_role=replica;\n'
        + ''.join(f'DELETE FROM {name};\n' for name in TABLES)
        + source.read_text() + CLEAR_ACCOUNTS_SQL + LOCAL_FILES_SQL + CHECK_REFERENCES_SQL + 'COMMIT;\nANALYZE;')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default=str(ROOT / '.env.deployment'))
    parser.add_argument('--apply', action='store_true', help='Replace the local catalog; otherwise only compare.')
    args = parser.parse_args()
    config = environment(args.config)
    if hosted(config, COLUMNS_SQL) != local_psql(COLUMNS_SQL):
        raise ValueError('Hosted and local table columns differ. Apply the same migrations to both first.')
    before = dict(line.split() for line in local_psql(COUNTS_SQL).splitlines())
    remote = dict(line.split() for line in hosted(config, COUNTS_SQL).splitlines())
    for name in TABLES:
        print(f'{name}: local {before[name]}, hosted {remote[name]}')
    missing, total = missing_files(config)
    print(f'archived files: {total - len(missing)} of {total} stored locally')
    if not args.apply:
        print('Nothing changed. Use --apply to replace the local copy, including local catalog edits.')
        return
    copy_files(config['DEPLOYMENT_API_URL'].rstrip('/'), missing)
    private_output()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup, snapshot = OUTPUT / f'local-catalog-{stamp}.sql', OUTPUT / f'hosted-catalog-{stamp}.sql'
    dump_hosted(config, snapshot)
    dump(['docker', 'exec', LOCAL, 'pg_dump', '-U', 'postgres', '-d', 'postgres'], backup)
    load(snapshot)
    print(f'Local catalog replaced and all {total} archived files are stored locally. Previous rows: {backup}')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from None
