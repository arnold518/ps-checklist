"""Retain a reviewed native repository editorial when selecting a published PDF."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINDINGS = ROOT / 'raw/audit/problem-corpus-editorial-versions.json'
FORMAT = 'repository-published-editorial-versions-v1'
HEX = re.compile(r'[0-9a-f]{64}')


def digest(body):
    return hashlib.sha256(body).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=4) + '\n').encode()


def body_digest(body):
    return digest(body.strip('\n').encode())


def bindings(path=DEFAULT_BINDINGS):
    if not path.is_file():
        return {}
    payload = json.loads(path.read_bytes())
    if set(payload) != {'schema_version', 'reconciliations'} or payload['schema_version'] != 1 or not isinstance(payload['reconciliations'], list):
        raise ValueError('Invalid editorial version reconciliation registry.')
    result = {}
    for item in payload['reconciliations']:
        if (set(item) != {'binding_format', 'problem_id', 'catalog_title', 'contest_id', 'role', 'primary', 'retained', 'review_notes'}
                or item['binding_format'] != FORMAT or item['role'] != 'editorial'
                or not isinstance(item['review_notes'], str) or not item['review_notes'].strip()
                or not isinstance(item['catalog_title'], str) or not item['catalog_title'].strip()):
            raise ValueError('Unsupported or incomplete editorial version reconciliation.')
        for key in ('problem_id', 'contest_id'):
            if str(UUID(item[key])) != item[key]:
                raise ValueError('Editorial versions require canonical catalog UUIDs.')
        primary, retained = item['primary'], item['retained']
        if (not isinstance(primary, dict) or set(primary) != {'url', 'source_sha256', 'pdf_sha256', 'markdown_sha256', 'transcription_review_sha256'}
                or not isinstance(retained, dict) or set(retained) != {'url', 'source_sha256', 'pdf_sha256', 'section', 'markdown'}):
            raise ValueError('Editorial versions must pin both complete source identities.')
        for source in (primary, retained):
            if not isinstance(source['url'], str) or not source['url'].startswith(('https://', 'http://')):
                raise ValueError('An editorial version needs its original publication URL.')
            if any(not isinstance(value, str) or not HEX.fullmatch(value)
                   for key, value in source.items() if key.endswith('sha256')):
                raise ValueError('An editorial version has an invalid source or content hash.')
        if primary['source_sha256'] == retained['source_sha256']:
            raise ValueError('Editorial reconciliation needs two distinct source versions.')
        for key in ('section', 'markdown'):
            file = retained[key]
            if (not isinstance(file, dict) or set(file) != {'path', 'sha256'}
                    or not isinstance(file['path'], str) or not isinstance(file['sha256'], str)
                    or not HEX.fullmatch(file['sha256'])):
                raise ValueError('The retained editorial needs exact section and Markdown snapshots.')
        if item['problem_id'] in result:
            raise ValueError('A problem has conflicting editorial version reconciliations.')
        result[item['problem_id']] = item
    return result


def snapshot(output, binding, key):
    file = binding['retained'][key]
    relative = PurePosixPath(file['path'])
    expected = PurePosixPath('inputs/editorial-versions') / binding['problem_id'] / binding['retained']['source_sha256'] / (
        'section.json' if key == 'section' else 'body.md')
    path = output / relative.as_posix()
    if (relative != expected or not path.resolve().is_relative_to(output.resolve())
            or not path.resolve().is_relative_to((output / 'inputs/editorial-versions').resolve())
            or not path.is_file()):
        raise ValueError('A retained editorial snapshot is missing or outside its version directory.')
    content = path.read_bytes()
    if digest(content) != file['sha256']:
        raise ValueError('Retained editorial snapshot bytes differ from the reconciliation.')
    return content


def reconcile(output, problem, memberships, binding, published, repository, transcription,
              primary_pdf_sha256, store, *, write=False):
    """Validate both live source validators and preserve the old body without edits."""
    if binding is None:
        if published and repository:
            raise ValueError('Published PDF source requires explicit editorial version reconciliation.')
        return None
    if (not published or not repository or not transcription or transcription['status'] != 'ready'
            or problem['id'] != binding['problem_id'] or problem['title'] != binding['catalog_title']
            or binding['contest_id'] not in {member['contest_id'] for member in memberships}):
        raise ValueError('Editorial reconciliation needs the exact task and two validated sources plus a ready primary transcription.')
    primary, retained = binding['primary'], binding['retained']
    source, old_source = published['source'], repository['source']
    if (any(source.get(key) != primary[key] for key in ('url', 'source_sha256'))
            or any(old_source.get(key) != retained[key] for key in ('url', 'source_sha256'))
            or source.get('contest_id') != binding['contest_id'] or old_source.get('contest_id') != binding['contest_id']
            or primary_pdf_sha256 != primary['pdf_sha256']
            or digest(transcription['body'].encode()) != primary['markdown_sha256']
            or transcription['source'].get('transcription_review', {}).get('sha256') != primary['transcription_review_sha256']
            or any(transcription['source'].get(key) != source.get(key) for key in ('url', 'source_sha256', 'contest_id'))
            or transcription['kind'] != published['kind']
            or digest(repository['pdf']) != retained['pdf_sha256']):
        raise ValueError('An editorial reconciliation source, PDF, Markdown or review identity changed.')
    raw_body = snapshot(output, binding, 'markdown')
    body = raw_body.decode()
    section = json.loads(snapshot(output, binding, 'section'))
    expected = {'status': 'partial' if repository['issues'] else 'ready', 'language': old_source['language'],
                'representation': 'transcription', 'sources': [old_source], 'assets': repository['assets'],
                'issues': repository['issues'], 'kind': old_source.get('editorial_kind'),
                'generated_sha256': body_digest(repository['markdown'])}
    if section != expected or body.strip('\n') != repository['markdown'].strip('\n'):
        raise ValueError('The retained editorial does not preserve its validated native body, source, assets, status and issues.')
    from scripts.export_problem_corpus import ASSET_PATH, verify_assets, write_file
    verify_assets(output, section['assets'])
    if set(ASSET_PATH.findall(body)) != {asset['path'] for asset in section['assets']}:
        raise ValueError('Retained editorial image links differ from their native source assets.')
    pid, version = problem['id'], retained['source_sha256']
    relative = 'versions/' + pid + '.editorial.' + version + '.md'
    metadata = {'schema_version': 1, 'problem_id': pid, 'role': 'editorial', 'version_id': version, 'section': section}
    content = b'---\n' + json_bytes(metadata) + b'---\n' + raw_body
    path = output / relative
    if not path.resolve().is_relative_to(output.resolve()):
        raise ValueError('The retained editorial Markdown path escapes its corpus.')
    # Sibling problems/ and versions/ directories keep original ../assets and
    # ../attachments references valid without rewriting the old Markdown.
    if path.exists() and path.read_bytes() != content:
        raise ValueError('A retained editorial version was edited; refusing to overwrite it.')
    identifier = pid + '/' + version
    pdf_record = {'kind': 'rendered_source', 'sha256': retained['pdf_sha256'],
                  'path': 'pdf/versions/' + identifier + '/editorial.pdf', 'source': old_source}
    if not (output / pdf_record['path']).parent.resolve().is_relative_to(output.resolve()):
        raise ValueError('The retained editorial PDF slot escapes its corpus.')
    descriptor = {'version_id': version, 'section': section,
                  'markdown': {'path': relative, 'sha256': digest(content)}, 'pdf': pdf_record}
    evidence = {'binding': binding, 'binding_sha256': digest(json.dumps(binding, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())}
    canonical = output / 'problems' / (pid + '.md')
    if canonical.exists():
        from scripts.export_problem_corpus import split_problem
        current, _, bodies = split_problem(canonical.read_text(), pid)
        expected_primary = {'status': 'ready', 'language': transcription['source']['language'],
            'representation': 'transcription', 'sources': [transcription['source']], 'assets': transcription['assets'],
            'issues': transcription['issues'], 'kind': transcription['kind'],
            'generated_sha256': body_digest(transcription['body']),
            'retained_versions': [descriptor], 'version_reconciliation': evidence}
        if transcription.get('resources'):
            expected_primary['resources'] = transcription['resources']
        previous_matches = current['editorial'] == section and bodies['editorial'] == body
        primary_matches = current['editorial'] == expected_primary and bodies['editorial'].strip('\n') == transcription['body'].strip('\n')
        if not primary_matches and not (write and previous_matches):
            raise ValueError('The current editorial was edited or its source version needs a new reconciliation.')
    if write:
        pdf = store.object(repository['pdf'], 'rendered_source')
        write_file(path, content, keep=True)
        slot = store.slot('versions', identifier, 'editorial', pdf)
        if any(slot[key] != pdf_record[key] for key in ('kind', 'sha256', 'path')):
            raise ValueError('Retained editorial PDF slot changed during creation.')
    elif not path.is_file() or path.read_bytes() != content:
        raise ValueError('The retained editorial Markdown version is missing or changed.')
    return {'retained_versions': [descriptor], 'version_reconciliation': evidence,
            'previous_section': section, 'previous_body': body}


def matches_previous(section, body, reconciliation):
    return bool(reconciliation and section == reconciliation['previous_section']
                and body == reconciliation['previous_body'])
