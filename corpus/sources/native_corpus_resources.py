"""Validate native attachments against their publication and complete original ZIP."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urljoin, urlsplit
from uuid import UUID
from zipfile import ZipFile

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REQUIREMENTS = ROOT / 'raw/audit/problem-corpus-native-resources.json'
ROLES = ('required-library', 'solution-code', 'test-data', 'contest-overview')


def digest(body):
    return hashlib.sha256(body).hexdigest()


def retained(output, record):
    relative = Path(record.get('path', ''))
    path = (output / relative).resolve()
    if (relative.is_absolute() or not path.is_relative_to((output / 'inputs').resolve())
            or not re.fullmatch('[0-9a-f]{64}', record.get('sha256', '')) or not path.is_file()
            or digest(path.read_bytes()) != record['sha256']):
        raise ValueError('A native resource needs its exact retained input bytes and safe source path.')
    return path


def zip_inventory(path):
    members = []
    with ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > 10000 or sum(info.file_size for info in infos) > 2 * 1024 ** 3:
            raise ValueError('The native resource archive exceeds the reviewed inventory limits.')
        for ordinal, info in enumerate(infos):
            fingerprint = hashlib.sha256()
            with archive.open(info) as member:
                while chunk := member.read(1024 * 1024):
                    fingerprint.update(chunk)
            members.append({'ordinal': ordinal, 'filename': info.filename, 'bytes': info.file_size,
                'sha256': fingerprint.hexdigest(), 'CRC': info.CRC, 'compression': info.compress_type,
                'compressed_size': info.compress_size, 'external_attr': info.external_attr,
                'flag_bits': info.flag_bits, 'date_time': list(info.date_time), 'directory': info.is_dir()})
        comment = archive.comment.hex()
    return {'members': members, 'all_member_CRCs_and_SHA256_checked': True,
            'files_executed_or_extracted': False, 'comment_hex': comment}


def load_requirements(path=DEFAULT_REQUIREMENTS, problem_ids=None):
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text())
    if payload.get('schema_version') != 1 or not isinstance(payload.get('problems'), list):
        raise ValueError('Invalid native-resource requirement registry.')
    result = {}
    for row in payload['problems']:
        UUID(row['problem_id'])
        key = row['problem_id'], row['role']
        if (key in result or row['role'] not in ('statement', 'editorial')
                or not re.fullmatch('[0-9a-f]{64}', row.get('pdf_sha256', ''))
                or not isinstance(row.get('required_resources'), list) or not row['required_resources']
                or any(not isinstance(r, str) or not re.fullmatch('[0-9a-f]{64}', r) for r in row['required_resources'])
                or len(set(row['required_resources'])) != len(row['required_resources'])
                or not isinstance(row.get('review_notes'), str) or not row['review_notes'].strip()):
            raise ValueError('Native-resource requirements need a unique role, PDF and complete required-file hashes.')
        result[key] = row
    return {key: value for key, value in result.items() if problem_ids is None or key[0] in problem_ids}


def validate(output, resources, body, *, pdf_sha256, requirement=None, install=False):
    from corpus.export_problem_corpus import write_file

    if not isinstance(resources, list) or any(not isinstance(resource, dict) for resource in resources):
        raise ValueError('Native resources must be an explicit list.')
    links_in_body = set()
    if any(isinstance(resource, dict) and resource.get('required') for resource in resources):
        from corpus.sources.repository_corpus_editorials import pandoc
        links_in_body = {anchor['href'] for anchor in BeautifulSoup(pandoc(body, 'html'), 'html5lib').select('a[href]')}
    seen = set()
    for resource in resources:
        fingerprint = resource.get('sha256', '')
        url = resource.get('source_url', '')
        extension = Path(urlsplit(url).path).suffix.lower()
        if (resource.get('kind') != 'native_attachment' or resource.get('role') not in ROLES
                or type(resource.get('required')) is not bool
                or resource['required'] != (resource['role'] == 'required-library')
                or not re.fullmatch('[0-9a-f]{64}', fingerprint) or fingerprint in seen
                or not url.startswith(('http://', 'https://')) or extension not in ('.zip', '.pdf')
                or resource.get('path') != '../attachments/' + fingerprint + extension):
            raise ValueError('A native resource needs a unique source, role and content-addressed attachment path.')
        seen.add(fingerprint)
        original = retained(output, resource['original'])
        if resource['original']['sha256'] != fingerprint:
            raise ValueError('Native attachment bytes differ from their original download.')
        captured = json.loads(retained(output, resource['capture']).read_text())
        if (captured.get('status') not in (200, 206) or captured.get('native_validation_passed') is not True
                or captured.get('sha256') != fingerprint or captured.get('bytes') != original.stat().st_size
                or (captured.get('source') or {}).get('url') != url
                or captured.get('resolved_url') != url):
            raise ValueError('Native resource download evidence differs from its exact bytes or source URL.')
        index = resource['publication_index']
        raw_index = retained(output, index['snapshot']).read_bytes()
        if not index.get('url', '').startswith(('http://', 'https://')):
            raise ValueError('A native resource needs its original publication index URL.')
        anchors = BeautifulSoup(raw_index, 'html5lib').select('a[href]')
        links = [a for a in anchors if a['href'] == index.get('href')]
        if (len(links) != 1 or urljoin(index['url'], links[0]['href']) != url
                or captured.get('official_index_sha256') != index['snapshot']['sha256']):
            raise ValueError('The original publication index does not uniquely link this native resource.')
        if extension == '.zip':
            actual = zip_inventory(original)
            inventory = captured.get('ZIP', {})
            if (inventory.get('members') != actual['members'] or inventory.get('comment_hex') != actual['comment_hex']
                    or inventory.get('all_member_CRCs_and_SHA256_checked') is not True):
                raise ValueError('Native ZIP members, exact bytes or metadata differ from their captured inventory.')
            selection = resource.get('selected_members')
            files = [m['filename'] for m in actual['members'] if not m['directory']]
            if (not isinstance(selection, list) or not selection or len(set(selection)) != len(selection)
                    or not set(selection) <= set(files)
                    or resource['required'] and set(selection) != set(files)):
                raise ValueError('Required native ZIPs need all original files; selected members must actually exist.')
        else:
            if 'selected_members' in resource:
                raise ValueError('Only a ZIP resource can select native archive members.')
            import fitz
            with fitz.open(original) as document:
                if not document.is_pdf or document.needs_pass or not len(document) or captured.get('PDF', {}).get('pages') != len(document):
                    raise ValueError('A native PDF attachment differs from its captured document.')
        if resource['required'] and resource['path'] not in links_in_body:
            raise ValueError('A required native resource must be linked from its Markdown explanation.')
        target = (output / 'problems' / resource['path']).resolve()
        if not target.is_relative_to((output / 'attachments').resolve()):
            raise ValueError('A native resource escapes its public attachment directory.')
        if install and not target.exists():
            write_file(target, original.read_bytes(), keep=True)
        if not target.is_file() or digest(target.read_bytes()) != fingerprint:
            raise ValueError('A local native attachment is missing or differs from its original file.')
    if requirement is not None:
        required = {r['sha256'] for r in resources if r['required']}
        if requirement['pdf_sha256'] != pdf_sha256 or not set(requirement['required_resources']) <= required:
            raise ValueError('The reviewed PDF requires its complete registered native resources before readiness.')
    return resources
