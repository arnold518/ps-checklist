"""Validate native editorial PDFs recovered from a pinned publication mirror."""
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import subprocess
import unicodedata
from uuid import UUID

from bs4 import BeautifulSoup
import fitz

from corpus.sources.organizer_corpus_pdfs import FORMAT as ORGANIZER_FORMAT
from corpus.packet_corpus_equivalence import EXCERPT_NAVIGATION, PRESENTATION_NAVIGATION, selected_page_navigation

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINDINGS = ROOT / 'raw/audit/problem-corpus-published-pdfs.json'
FORMAT = 'boi-repository-pdf-v1'
REVIEWED_FORMAT = 'boi-repository-reviewed-pdf-v1'
SELECTED_FORMAT = 'boi-repository-selected-pdf-v1'
MARKDOWN_FORMAT = 'boi-repository-markdown-v1'
TEXT_FORMAT = 'boi-repository-text-v1'
LINKED_MARKDOWN_FORMAT = 'boi-linked-markdown-v1'
NATIVE_TEXT_FORMATS = (MARKDOWN_FORMAT, TEXT_FORMAT)
REVIEWED_FORMATS = (REVIEWED_FORMAT, SELECTED_FORMAT)


def digest(body):
    return hashlib.sha256(body).hexdigest()


def git_blob(body):
    return hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest()


def bindings(path=DEFAULT_BINDINGS):
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text())
    if payload.get('schema_version') != 1 or not isinstance(payload.get('sources'), list):
        raise ValueError('Invalid published PDF registry.')
    result = {}
    for source in payload['sources']:
        key = source['problem_id'], source['role']
        if key in result:
            raise ValueError('A published PDF has conflicting source bindings.')
        UUID(source['problem_id'])
        UUID(source['contest_id'])
        if source.get('binding_format') not in (FORMAT, *REVIEWED_FORMATS, ORGANIZER_FORMAT) or source['role'] != 'editorial':
            raise ValueError('Unsupported published PDF binding format or role.')
        result[key] = source
    return result


def source_urls(source):
    repository = source['repository_url']
    match = re.fullmatch(r'https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)', repository)
    revision = source['revision']
    member = source['file']
    readme = source['readme_file']
    extension = {MARKDOWN_FORMAT: 'md', TEXT_FORMAT: 'txt'}.get(source.get('binding_format'), 'pdf')
    if (not match or not re.fullmatch('[0-9a-f]{40}', revision)
            or not re.fullmatch(r'editions/\d{4}/[a-z0-9_-]+\.' + extension, member)
            or readme not in ('README.md', 'readme.md')
            or PurePosixPath(member).is_absolute()):
        raise ValueError('Published PDFs require a pinned revision and safe source paths.')
    prefix = f'https://raw.githubusercontent.com/{match[1]}/{match[2]}/{revision}/'
    return prefix + member, prefix + readme


def snapshot_directory(output, source):
    source_urls(source)
    repository_key = digest(source['repository_url'].encode())[:16]
    return output / 'inputs/published-pdfs/repositories' / repository_key / source['revision']


def publication_binding(output, source, problem, memberships, contests):
    url, _ = source_urls(source)
    cid = source['contest_id']
    contest = contests.get(cid)
    if not contest or cid not in {member['contest_id'] for member in memberships}:
        raise ValueError('Published PDF belongs to a different contest membership.')
    title = re.fullmatch(r'Baltic Olympiad in Informatics (\d{4}) Day ([12])', contest['title'])
    if (not title or [int(value) for value in title.groups()] != [source['year'], source['day']]
            or problem['title'] != source['catalog_title']
            or problem['id'] != source['problem_id']
            or source['file'].split('/')[1] != str(source['year'])):
        raise ValueError('Published PDF contest year, day or problem title changed.')
    lineup = [member['problemId'] for member in contest['problems']]
    if lineup != source['catalog_lineup'] or len(lineup) != 3:
        raise ValueError('Published PDF contest lineup changed.')
    index = lineup.index(problem['id'])
    if contest['problems'][index]['index'] != source['index']:
        raise ValueError('Published PDF problem index changed.')
    statement_url = f'https://boi.cses.fi/files/boi{source["year"]}_day{source["day"]}.pdf'
    if (source['statement_url'] != statement_url
            or not any(item['role'] == 'statement' and item['url'] == statement_url
                       for item in contest.get('materials', []))):
        raise ValueError('Published PDF lost its catalogued BOI statement publication.')
    if (source.get('kind') not in (None, 'official', 'community')
            or not isinstance(source.get('review_notes'), str) or not source['review_notes'].strip()
            or not re.fullmatch('[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*', source['language'])):
        raise ValueError('Published PDF classification, language or review is invalid.')

    directory = snapshot_directory(output, source)
    raw_readme = (directory / 'readme.md').read_bytes()
    raw_commit = (directory / 'commit.json').read_bytes()
    raw_tree = (directory / 'tree.json').read_bytes()
    if (digest(raw_readme) != source['readme_sha256'] or git_blob(raw_readme) != source['readme_git_blob_sha1']
            or digest(raw_commit) != source['commit_sha256'] or digest(raw_tree) != source['tree_sha256']):
        raise ValueError('Published PDF repository snapshot bytes changed.')
    commit, tree = json.loads(raw_commit), json.loads(raw_tree)
    if (commit.get('sha') != source['revision'] or tree.get('truncated') is not False
            or tree.get('sha') != commit['commit']['tree']['sha']):
        raise ValueError('Published PDF repository revision or tree changed.')
    entries = {entry['path']: entry for entry in tree['tree']}
    if (len(entries) != len(tree['tree'])
            or entries.get(source['file'], {}).get('sha') != source['git_blob_sha1']
            or entries.get(source['file'], {}).get('type') != 'blob'
            or entries.get(source['readme_file'], {}).get('sha') != source['readme_git_blob_sha1']):
        raise ValueError('Published PDF is not the registered repository blob.')
    converted = subprocess.run(['pandoc', '--from', 'gfm', '--to', 'html'],
        input=raw_readme.decode('utf-8-sig'), text=True, capture_output=True, check=True)
    if converted.stderr:
        raise ValueError('Published PDF source index failed to parse.')
    soup = BeautifulSoup(converted.stdout, 'lxml')
    rows = [row for row in soup.select('tr') if row.find('td')
            and row.find('td').get_text(strip=True) == str(source['year'])]
    column = 1 + (source['day'] - 1) * 3 + index
    if len(rows) != 1 or len(rows[0].find_all('td', recursive=False)) <= column:
        raise ValueError('Published PDF source index has no unique year/task cell.')
    cell = rows[0].find_all('td', recursive=False)[column]
    links = cell.select('a[href]')
    if (len(links) != 1 or ' '.join(links[0].get_text().split()) != source['index_title']
            or links[0]['href'] != source['file']):
        raise ValueError('Published PDF source index identifies a different task.')
    if source['binding_format'] in REVIEWED_FORMATS:
        content = source.get('content_review', {})
        region_selection = source['binding_format'] == SELECTED_FORMAT and bool(source.get('selection', {}).get('regions'))
        if (set(content) != {'status', 'context', 'statement_url', 'statement_sha256', 'native_anchors', 'differences', 'notes'}
                or content['status'] != 'applicable'
                or content['context'] not in ('solution-slides', 'solution-notes', 'proposal-analysis')
                or not isinstance(content['notes'], str) or not content['notes'].strip()
                or not isinstance(content['differences'], list)
                or any(not isinstance(note, str) or not note.strip() for note in content['differences'])
                or not isinstance(content['native_anchors'], list) or len(content['native_anchors']) < 2
                or (content['context'] == 'proposal-analysis' and not content['differences'])
                or source.get('navigation_policy') not in ((None,) if region_selection else (EXCERPT_NAVIGATION, PRESENTATION_NAVIGATION))
                or (source['navigation_policy'] == PRESENTATION_NAVIGATION and content['context'] != 'solution-slides')):
            raise ValueError('Published PDF needs an applicable content and source-version review.')
        materials = [item for item in contest.get('problemMaterials', [])
                     if item.get('problemId') == problem['id'] and item['role'] == 'statement'
                     and item['url'] == content['statement_url']]
        index_path = output / 'inputs/archive-index.json'
        archives = json.loads(index_path.read_text()) if index_path.is_file() else {}
        if (len(materials) != 1 or not re.fullmatch('[0-9a-f]{64}', content['statement_sha256'])
                or archives.get(materials[0].get('archiveId'), {}).get('sha256') != content['statement_sha256']):
            raise ValueError('Published PDF content review lost its current problem statement binding.')
    return url


def validate_pdf(body, source):
    if digest(body) != source['pdf_sha256'] or git_blob(body) != source['git_blob_sha1']:
        raise ValueError('Published PDF bytes differ from the pinned source blob.')
    if type(source['pages']) is not int or source['pages'] < 1:
        raise ValueError('Published PDF needs a positive reviewed page count.')
    selected = source.get('binding_format') == SELECTED_FORMAT
    if not selected and 'selection' in source:
        raise ValueError('A task selection requires the selected publication format.')
    policy = source.get('navigation_policy', EXCERPT_NAVIGATION) if source.get('binding_format') in REVIEWED_FORMATS else EXCERPT_NAVIGATION
    locator = source.get('selection') if selected else {'pages': [1, source['pages']], 'navigation': policy}
    if not isinstance(locator, dict) or not locator:
        raise ValueError('Published PDF needs a reviewed task selection.')
    regions = bool(locator.get('regions'))
    if ((regions and (not selected or set(locator) != {'regions'} or policy is not None))
            or (not regions and (policy not in (EXCERPT_NAVIGATION, PRESENTATION_NAVIGATION)
                or locator.get('navigation') != policy or not locator.get('pages')
                or set(locator) - {'pages', 'context_pages', 'navigation'}))):
        raise ValueError('Published PDF has an invalid task selection or navigation policy.')
    with fitz.open(stream=body) as document:
        if not document.is_pdf or document.needs_pass or len(document) != source['pages']:
            raise ValueError('Published PDF page count or encryption changed.')
        normalize = lambda value: ' '.join(unicodedata.normalize('NFKC', value).split())
        if regions:
            from corpus.export_problem_corpus import checked_regions
            selected_boxes = checked_regions(document, locator['regions'])
            navigation_count = 0
            for number, box in selected_boxes:
                page = document[number - 1]
                if (any(box.intersects(a.rect) for a in page.annots() or [])
                        or any(box.intersects(w.rect) for w in page.widgets() or [])):
                    raise ValueError('A published PDF region has annotations or form fields requiring review.')
                for image in page.get_image_info():
                    visible = fitz.Rect(image['bbox']) & page.rect
                    if visible.intersects(box) and not box.contains(visible):
                        raise ValueError('A published PDF task selection clips a source image.')
                for link in page.get_links():
                    if (fitz.Rect(link['from']) & box).is_empty:
                        continue
                    if not (link['kind'] == fitz.LINK_URI
                            or (link['kind'] == fitz.LINK_GOTO and link.get('page', -1) >= 0)
                            or (link['kind'] == fitz.LINK_NAMED and link.get('nameddest'))):
                        raise ValueError('A published PDF region has an unsupported link requiring review.')
                    navigation_count += 1
        else:
            physical, navigation = selected_page_navigation(document, locator)
            selected_boxes = [(number + 1, document[number].rect) for number in physical]
            navigation_count = sum(map(len, navigation))
        if source.get('binding_format') in REVIEWED_FORMATS:
            anchors = source.get('content_review', {}).get('native_anchors', [])
            if len(anchors) < 2:
                raise ValueError('Published PDF content review lacks native evidence anchors.')
            for anchor in anchors:
                number, bounds, text = anchor.get('page'), anchor.get('box'), anchor.get('text')
                if (type(number) is not int or not 1 <= number <= len(document)
                        or not isinstance(bounds, list) or len(bounds) != 4
                        or any(type(value) not in (int, float) or not math.isfinite(value) for value in bounds)
                        or not isinstance(text, str) or not normalize(text)):
                    raise ValueError('Published PDF native evidence anchor is invalid.')
                box, page = fitz.Rect(bounds), document[number - 1]
                if box.is_empty or not page.rect.contains(box) or normalize(text) not in normalize(page.get_textbox(box)):
                    raise ValueError('Published PDF native evidence differs from its content review.')
                if selected and not any(number == physical and bounds.contains(box) for physical, bounds in selected_boxes):
                    raise ValueError('Published PDF native evidence is outside its task selection.')
        else:
            for page in document:
                lines = {normalize(line) for line in page.get_textbox(fitz.Rect(0, 0, page.rect.width, 140)).splitlines()}
                labels = {f'BOI {source["year"]}', f'Day {source["day"]}', f'Task: {source["pdf_task"]}'}
                if not labels <= lines:
                    raise ValueError('Published PDF native year/day/task header differs from its binding.')
    return locator, navigation_count


def presentation_counts(body, source):
    if source.get('navigation_policy') != PRESENTATION_NAVIGATION:
        return {'widgets': 0, 'named_viewer_actions': 0, 'page_transitions': 0}
    from corpus.presentation_corpus_navigation import presentation_state, page_navigation
    with fitz.open(stream=body) as document:
        states = [presentation_state(page) for page in document]
        names = [widget['name'] for state in states for widget in state['widgets']]
        if len(names) != len(set(names)):
            raise ValueError('Presentation helper names must be unique in the source document.')
        return {'widgets': len(names),
                'named_viewer_actions': sum(link['target']['type'] == 'named-action' for page in document for link in page_navigation(page)),
                'page_transitions': sum(state['transition'] is not None for state in states)}


def validate_review(output, problem, memberships, role, contests, registry):
    source = registry.get((problem['id'], role))
    prefix = output / 'inputs/published-pdfs' / problem['id'] / role
    receipt = prefix.with_suffix('.json')
    if source is None:
        if receipt.exists():
            raise ValueError('A published PDF receipt lost its source registry binding.')
        return None
    if source.get('binding_format') == ORGANIZER_FORMAT:
        from corpus.sources.organizer_corpus_pdfs import validate_review as validate_organizer
        return validate_organizer(output, source, problem, memberships, contests)
    if not receipt.is_file() or not prefix.with_suffix('.pdf').is_file():
        raise ValueError('A registered published PDF is missing its native bytes or receipt.')
    review_bytes = receipt.read_bytes()
    review = json.loads(review_bytes)
    if review.get('schema_version') != 1 or review.get('binding') != source:
        raise ValueError('Published PDF receipt differs from its reviewed source binding.')
    url = publication_binding(output, source, problem, memberships, contests)
    body = prefix.with_suffix('.pdf').read_bytes()
    locator, links = validate_pdf(body, source)
    if review.get('pdf_sha256') != source['pdf_sha256'] or review.get('navigation_links') != links:
        raise ValueError('Published PDF receipt content or navigation count changed.')
    if source['binding_format'] in REVIEWED_FORMATS and review.get('presentation') != presentation_counts(body, source):
        raise ValueError('Published PDF presentation receipt differs from its native content.')
    detail = {'url': url, 'language': source['language'], 'material_id': None, 'archive_id': None,
        'source_sha256': source['pdf_sha256'], 'method': None, 'scope': 'problem',
        'contest_id': source['contest_id'], 'locator': locator, 'source_family': 'published-pdf',
        'publication_url': source['repository_url'] + '/blob/' + source['revision'] + '/' + source['file'],
        'repository_revision': source['revision'],
        'published_pdf_review': {'path': str(receipt.relative_to(output)), 'sha256': digest(review_bytes)}}
    if source['binding_format'] in REVIEWED_FORMATS:
        content = source['content_review']
        detail['publication_context'] = {'kind': content['context'], 'differences': content['differences'],
                                        'statement_url': content['statement_url'], 'statement_sha256': content['statement_sha256']}
    if source['binding_format'] == SELECTED_FORMAT:
        detail['publication_original'] = {'path':str(prefix.with_suffix('.pdf').relative_to(output)),
                                          'sha256':source['pdf_sha256']}
    return {'source': detail, 'pdf': body, 'kind': source['kind'], 'review': review,
            'native_path':prefix.with_suffix('.pdf'), 'navigation_links': links}


def materialize_pdf(store, published, *, write=True):
    """Retain native originals; label page/region selections as derived excerpts."""
    if published['review']['binding']['binding_format'] == ORGANIZER_FORMAT:
        from corpus.sources.organizer_corpus_pdfs import materialize_pdf as materialize_organizer
        return materialize_organizer(store, published, write=write)
    from corpus.export_problem_corpus import Pdf
    original = Pdf(published['review']['pdf_sha256'], published['native_path'], 'published_pdf')
    if published['review']['binding']['binding_format'] == SELECTED_FORMAT:
        return store.selected_pdf(published['source'], published['source']['locator'], original=original, write=write)
    return store.object(published['pdf'], 'published_pdf') if write else original
