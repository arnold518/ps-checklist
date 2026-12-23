"""Validate full-page PDF equivalence without discarding navigation."""
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import UUID

import fitz

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REVIEWS = ROOT / 'raw/audit/problem-corpus-packet-equivalence.json'
HEX = re.compile(r'[0-9a-f]{64}')
METHOD = 'whole-page-member-equivalence'
VERSION = 1
EXCERPT_NAVIGATION = 'resolved-within-selection-v1'
PRESENTATION_NAVIGATION = 'beamer-presentation-v1'


def same_page(first, second, *, render_scales=None):
    if first.rect != second.rect:
        return False
    # Copied pages can repair a text map without changing their appearance.
    same_text = first.get_text() == second.get_text()
    for scale in (.8, 1, 1.5, 2):
        matrix = fitz.Matrix(scale, scale)
        actual, expected = first.get_pixmap(matrix=matrix), second.get_pixmap(matrix=matrix)
        if (actual.width, actual.height, actual.n) != (expected.width, expected.height, expected.n):
            return False
        a, b = actual.samples, expected.samples
        if a == b or (same_text and all(abs(x - y) <= 1 for x, y in zip(a, b))):
            if render_scales is not None:
                render_scales[str(scale)] += 1
            return True
    return False


def internal_destination(page, link):
    """Read PDF /XYZ directly: the SDK mixes coordinate systems and loses zoom."""
    document, backend = page.parent, fitz.mupdf
    number = link.get('page', -1)
    if type(number) is not int or not 0 <= number < len(document) or not link.get('xref'):
        raise ValueError('An unresolved internal PDF link requires separate packet review.')
    pdf = fitz._as_pdf_document(document)
    annotation = backend.pdf_load_object(pdf, link['xref'])
    action = backend.pdf_dict_gets(annotation, 'A')
    if backend.pdf_is_dict(action):
        if backend.pdf_to_name(backend.pdf_dict_gets(action, 'S')) != 'GoTo':
            raise ValueError('An unsupported internal PDF action requires separate review.')
        target = backend.pdf_dict_gets(action, 'D')
    else:
        target = backend.pdf_dict_gets(annotation, 'Dest')
    if backend.pdf_is_name(target) or backend.pdf_is_string(target):
        target = backend.pdf_lookup_dest(pdf, target)
    target = backend.pdf_resolve_indirect(target)
    if backend.pdf_is_dict(target):
        target = backend.pdf_resolve_indirect(backend.pdf_dict_gets(target, 'D'))
    if (not backend.pdf_is_array(target) or backend.pdf_array_len(target) != 5
            or backend.pdf_to_name(backend.pdf_array_get(target, 1)) != 'XYZ'):
        raise ValueError('An internal PDF link lacks a reviewed /XYZ destination.')
    target_page = backend.pdf_array_get(target, 0)
    if (backend.pdf_to_num(target_page) != document.page_xref(number)
            and not (backend.pdf_is_int(target_page) and backend.pdf_to_int(target_page) == number)):
        raise ValueError('An internal PDF link resolves to a different source page.')
    coordinates = [backend.pdf_array_get(target, index) for index in (2, 3, 4)]
    if (any(not backend.pdf_is_number(value) for value in coordinates[:2])
            or not (backend.pdf_is_number(coordinates[2]) or backend.pdf_is_null(coordinates[2]))):
        raise ValueError('An internal PDF link needs a separate null-coordinate review.')
    values = [backend.pdf_to_real(value) for value in coordinates]
    if not all(math.isfinite(value) for value in values) or values[2] < 0:
        raise ValueError('An internal PDF link has an invalid destination coordinate or zoom.')
    point = fitz.Point(values[:2]) * document[number].transformation_matrix
    return number, list(point), values[2]


LINK_APPEARANCE = ('Border', 'BS', 'C', 'H', 'F')


def link_appearance(page, link):
    document = page.parent
    if not link.get('xref'):
        raise ValueError('PDF link appearance lacks a source annotation object.')
    for key in ('AP', 'AS', 'AA'):
        if document.xref_get_key(link['xref'], key)[0] != 'null':
            raise ValueError('Custom PDF link appearances or actions require separate review.')
    result = {}
    for key in LINK_APPEARANCE:
        kind, value = document.xref_get_key(link['xref'], key)
        if kind != 'null':
            if kind == 'xref' or re.search(r'\b\d+\s+\d+\s+R\b', value):
                raise ValueError('Indirect PDF link appearance resources require separate review.')
            result[key] = value
    return result


def page_navigation(page, *, offset=0, appearance=False, policy=None):
    if policy == PRESENTATION_NAVIGATION:
        from scripts.presentation_corpus_navigation import page_navigation as presentation_navigation
        return presentation_navigation(page, offset=offset, appearance=appearance)
    if policy not in (None, EXCERPT_NAVIGATION):
        raise ValueError('Unknown PDF navigation policy.')
    # The first reviewed corpus batch has no annotations or widgets. New
    # interactive content needs an explicit policy rather than disappearing.
    if next(page.annots() or iter(()), None) or next(page.widgets() or iter(()), None):
        raise ValueError('PDF annotations or form fields require separate packet review.')
    records = []
    for link in page.get_links():
        kind = link['kind']
        if kind == fitz.LINK_URI:
            uri = link.get('uri')
            if not isinstance(uri, str) or not uri or not urlsplit(uri).scheme:
                raise ValueError('A relative or unresolved PDF URL requires a base-URI review.')
            target = {'type': 'uri', 'uri': uri}
        elif kind in (fitz.LINK_GOTO, fitz.LINK_NAMED):
            number, point, zoom = internal_destination(page, link)
            # A named destination is equivalent to the resolved destination,
            # independently of its document-local name or object number.
            target = {'type': 'internal', 'page': number + offset,
                      'point': point, 'zoom': zoom}
        else:
            raise ValueError('An unsupported PDF link requires separate packet review.')
        record = {'box': list(link['from']), 'target': target}
        if appearance:
            record['appearance'] = link_appearance(page, link)
        records.append(record)
    return sorted(records, key=lambda record: (record['box'], json.dumps(record['target'], sort_keys=True)))


def same_navigation(first, second):
    def equal(a, b, key=None):
        if key == 'page':
            return type(a) is int and type(b) is int and a == b
        if key == 'zoom':
            return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 1e-6
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return abs(a - b) < .02
        if type(a) is not type(b):
            return False
        if isinstance(a, dict):
            return a.keys() == b.keys() and all(equal(a[name], b[name], name) for name in a)
        if isinstance(a, list):
            return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
        return a == b
    return equal(first, second)


def check_navigation_locator(locator):
    if (locator.get('navigation') not in (EXCERPT_NAVIGATION, PRESENTATION_NAVIGATION) or not locator.get('pages')
            or locator.get('regions') or locator.get('archive_member')):
        raise ValueError('Reviewed PDF navigation needs whole-page ranges and a supported policy.')


def selected_page_navigation(document, locator):
    """Resolve named targets before copying a closed selection of source pages."""
    check_navigation_locator(locator)
    physical, previous = [], 0
    for span in [*locator.get('context_pages', []), locator['pages']]:
        if (not isinstance(span, list) or len(span) != 2
                or any(type(number) is not int for number in span)
                or not previous < span[0] <= span[1] <= len(document)):
            raise ValueError('Reviewed PDF navigation has invalid or overlapping page ranges.')
        physical.extend(range(span[0] - 1, span[1]))
        previous = span[1]
    positions = {number: index for index, number in enumerate(physical)}
    navigation = []
    for number in physical:
        page = document[number]
        if page.rotation:
            raise ValueError('Rotated PDF navigation requires a separate coordinate review.')
        links = page_navigation(page, appearance=True, policy=locator['navigation'])
        for link in links:
            target = link['target']
            if target['type'] == 'internal':
                if target['page'] not in positions:
                    raise ValueError('A PDF link leaves the selected pages and requires separate review.')
                target['page'] = positions[target['page']]
        navigation.append(links)
    return physical, navigation


def check_selected_navigation(excerpt, original, locator):
    physical, expected = selected_page_navigation(original, locator)
    if len(excerpt) != len(physical):
        raise ValueError('Reviewed PDF navigation page count changed.')
    for page, links in zip(excerpt, expected, strict=True):
        if not same_navigation(page_navigation(page, appearance=True, policy=locator['navigation']), links):
            raise ValueError('Reviewed PDF navigation targets or geometry differ from the original.')
        if locator['navigation'] == PRESENTATION_NAVIGATION:
            from scripts.presentation_corpus_navigation import same_presentation_state
            if not same_presentation_state(original[physical[page.number]], page):
                raise ValueError('Presentation helper widgets or transitions differ from the original.')
    return sum(map(len, expected))


def equivalent_page(member, original, *, member_offset=0, render_scales=None):
    if not same_navigation(page_navigation(member, offset=member_offset), page_navigation(original)):
        return False
    return same_page(member, original, render_scales=render_scales)


def review_id(review):
    return hashlib.sha256(json.dumps(review, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def load_reviews(path, contests, shared_sources, archives):
    if not path.is_file():
        return {}
    document = json.loads(path.read_text())
    if (not isinstance(document, dict) or document.get('schema_version') != VERSION
            or not isinstance(document.get('packets'), list)):
        raise ValueError('Invalid packet equivalence review document.')
    result = {}
    for raw in document['packets']:
        if not isinstance(raw, dict):
            raise ValueError('Invalid packet equivalence review entry.')
        cid = raw.get('contest_id')
        if cid not in contests:
            continue
        role, fingerprint = raw.get('role'), raw.get('source_sha256')
        required = {'contest_id', 'role', 'url', 'source_sha256', 'method',
                    'members', 'review_notes', 'evidence'}
        if (set(raw) != required or role not in ('statement', 'editorial')
                or not isinstance(fingerprint, str) or not HEX.fullmatch(fingerprint)
                or raw.get('method') != METHOD or not isinstance(raw.get('url'), str)
                or not raw.get('review_notes', '').strip()):
            raise ValueError('Invalid packet equivalence source identity or review.')
        key = cid, role, fingerprint
        if key in result:
            raise ValueError('Duplicate packet equivalence review.')
        sources = [source for source in shared_sources.get((cid, None, role), [])
                   if source['url'] == raw['url']
                   and archives.get(source.get('archiveId'), {}).get('sha256') == fingerprint
                   and archives.get(source.get('archiveId'), {}).get('contentType') == 'application/pdf']
        if len(sources) != 1:
            raise ValueError('Packet equivalence source is absent or ambiguous in the catalog.')
        members = raw['members']
        expected = [member['problemId'] for member in contests[cid]['problems']]
        if (not isinstance(members, list) or len(members) != len(expected)
                or len(set(expected)) != len(expected)):
            raise ValueError('Packet equivalence must cover every contest member exactly once.')
        ids, last = [], 0
        for member in members:
            if not isinstance(member, dict) or set(member) != {'problem_id', 'pdf_sha256', 'source', 'pages'}:
                raise ValueError('Invalid packet equivalence member fields.')
            pid, digest, pages, source = (member['problem_id'], member['pdf_sha256'],
                                         member['pages'], member['source'])
            if (not isinstance(pid, str) or str(UUID(pid)) != pid
                    or not isinstance(digest, str) or not HEX.fullmatch(digest)
                    or not isinstance(source, dict) or not isinstance(source.get('url'), str)
                    or not isinstance(source.get('source_sha256'), str)
                    or not HEX.fullmatch(source['source_sha256'])
                    or not isinstance(pages, list) or len(pages) != 2
                    or any(type(number) is not int for number in pages)
                    or pages[0] != last + 1 or pages[1] < pages[0]):
                raise ValueError('Packet equivalence member pages, PDF hash or provenance are invalid.')
            ids.append(pid)
            last = pages[1]
        if len(set(ids)) != len(ids) or set(ids) != set(expected):
            raise ValueError('Packet equivalence omits or duplicates a contest member.')
        proof = raw['evidence']
        if (not isinstance(proof, dict) or proof.get('version') != VERSION
                or not isinstance(proof.get('renderer'), str) or not proof['renderer'].strip()
                or type(proof.get('packet_pages')) is not int or proof['packet_pages'] != last
                or type(proof.get('pages_compared')) is not int or proof['pages_compared'] != last
                or type(proof.get('links_compared')) is not int or proof['links_compared'] < 0
                or type(proof.get('annotations')) is not int or proof['annotations'] != 0
                or type(proof.get('widgets')) is not int or proof['widgets'] != 0
                or not isinstance(proof.get('render_scales'), dict) or not proof['render_scales']
                or not set(proof['render_scales']) <= {'0.8', '1', '1.5', '2'}
                or any(type(count) is not int or count < 1 for count in proof['render_scales'].values())
                or sum(proof['render_scales'].values()) != last):
            raise ValueError('Packet equivalence proof does not cover every source page.')
        result[key] = {**raw, 'review_id': review_id(raw)}
    return result


def validate_binding(review, members, problems, role, packet_sha256, packet_path, member_paths,
                     *, check_pages=False, render_scales=None, progress=None):
    """Bind a checked mapping to current bytes; optionally repeat all pixel checks."""
    catalog_ids = [member['problemId'] for member in members]
    if (review.get('review_id') != review_id({key: value for key, value in review.items() if key != 'review_id'})
            or review['role'] != role or review['source_sha256'] != packet_sha256
            or set(catalog_ids) != {member['problem_id'] for member in review['members']}):
        raise ValueError('Packet equivalence differs from the selected source or contest.')
    # The raw review is immutable evidence. A changed member PDF or source
    # binding requires reconciliation even when its title and page count agree.
    with packet_path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != packet_sha256:
            raise ValueError('Packet equivalence original bytes changed.')
    page_count, links, compared = 0, 0, 0
    with fitz.open(packet_path) as original:
        if len(original) != review['evidence']['packet_pages']:
            raise ValueError('Packet equivalence original page count changed.')
        for member in review['members']:
            pid = member['problem_id']
            pdf = problems[pid]['materials'][role]['pdf']
            path = member_paths.get(pid)
            if (not pdf or path is None or pdf['sha256'] != member['pdf_sha256']
                    or pdf.get('source') != member['source']):
                raise ValueError('Packet equivalence member PDF or source binding changed.')
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != member['pdf_sha256']:
                    raise ValueError('Packet equivalence member bytes changed.')
            first, last = member['pages']
            with fitz.open(path) as document:
                if len(document) != last - first + 1:
                    raise ValueError('Packet equivalence member page count changed.')
                for index, page in enumerate(document):
                    target = original[first - 1 + index]
                    native_links = page_navigation(target)
                    if not same_navigation(page_navigation(page, offset=first - 1), native_links):
                        raise ValueError('Packet equivalence navigation targets or geometry differ.')
                    links += len(native_links)
                    if check_pages:
                        if not same_page(page, target, render_scales=render_scales):
                            raise ValueError('Packet equivalence page content differs from the original.')
                        compared += 1
                        if progress is not None:
                            progress(compared)
            page_count += last - first + 1
    if page_count != review['evidence']['packet_pages'] or links != review['evidence']['links_compared']:
        raise ValueError('Packet equivalence page or link coverage changed.')
    return {'pages_checked': compared, 'links_checked': links}


def packet_order(review, members, problems, role, digest):
    if review['role'] != role or review['source_sha256'] != digest:
        raise ValueError('Packet equivalence order source changed.')
    ids = [member['problemId'] for member in members]
    ranges = {member['problem_id']: member for member in review['members']}
    if set(ids) != set(ranges):
        raise ValueError('Packet equivalence order membership changed.')
    for pid in ids:
        pdf = problems[pid]['materials'][role]['pdf']
        if not pdf or (pdf['sha256'], pdf.get('source')) != (ranges[pid]['pdf_sha256'], ranges[pid]['source']):
            raise ValueError('Packet equivalence order uses a changed member PDF or source.')
    positions = [{'problem_id': pid, 'source_start': [ranges[pid]['pages'][0], 0]} for pid in ids]
    return {'status': 'verified' if ids == list(ranges) else 'different',
            'source_sha256': digest, 'members': positions, 'method': METHOD,
            'review_id': review['review_id']}
