"""Adopt reviewed native organizer packet excerpts with their actual provenance."""
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import fitz

FORMAT = 'organizer-event-section-pdf-v1'
INDEX_URL = 'https://hsin.hr/ceoi2006/index.php?page=tasks'
INDEX_SHA256 = '48a7aa43a4c4fdb6e7ac8ee7b6ef405e14de096c027f4f710d2e82162daee9dd'
PACKET_URL = 'https://hsin.hr/ceoi2006/tasks/solutions.pdf'
PACKET_SHA256 = '01d00ac0279899775bcdb3dd487771352b291fe28185fc9a7426de6bf6f1e46a'
# These six source identities and native excerpt bytes were individually reviewed.
# A new organizer/event requires its own source profile, never a BOI identity.
TASKS = (
    ('Antenna', 'a8767bbf-d041-4a49-a426-6586db1fbdeb',
     'ed6f6b2fa1e2f62e6a070a7df6e9a1c1f4e85ce82911d56efcb254847db2a658',
     '7d297bef70b241f801fa5fc4634c99bd5396b9617c343996bfe7d11e63e81443'),
    ('Queue', 'eb601de1-6eb1-4fdb-88c4-824664b3b568',
     '1624128952ef8ea2cf5a650ca883f17a69ec019b1d0b3e135978456e71c2cf2c',
     '430f7bb1bd1ece374bfdfa532e9dd613eaf1138f07cc7f246b54e85ba4f7a82b'),
    ('Walk', '7c38187c-5a20-47ac-8f5e-a4a3751d290c',
     '27b4567f320a8dd97d3ad069a7d3647b7bc20c904fc04455bc504229af4e50ce',
     '0b5a17e0c15423221b1171ff36cbade2f47c1380cae853a117a4d579bc278686'),
    ('Connect', 'fdca1a94-2f34-479a-a519-951cc5efc3c3',
     '4a7313c375f9352d445611a26e33413b93004a86fd066ff273ee862531765058',
     '48598a89e2fbd546b278dad0a611a6a79d229a8c0a5a9e9f61707d159760e7b8'),
    ('Link', '94096066-1d8d-4cba-b660-d39c377c9ec0',
     'c2b0cbf11c5098d581ae69786091a8466038a474cb32889a8ff839944d7d4455',
     '82daa94b436344788c1efc5465914b7f671a359c18b377c7b49a6e76fe13a9fa'),
    ('Meandian', '8c407c00-2863-4000-905b-fb5a17099e38',
     'ce0c59b121b59ffc27cde73692a5883bc263fd5e6a0e8852f938dc292f7f4a4f',
     '19158ab528be53f4eb8ea0e2c09b5a822583af331f53fbfa8cc174539a0ebb1f'),
)
CONTESTS = ('ba58e5a0-bb9a-59fb-93d0-52644f5a7694', '07749be3-dc3e-5d57-8ca0-dd37183d99a7')
BOUNDARIES = ((1, 304.589111328125), (2, 526.4591064453125),
    (4, 378.9981689453125), (6, 501.20416259765625),
    (8, 370.10113525390625), (10, 371.0421142578125), (11, 841.8900146484375))


def digest(body):
    return hashlib.sha256(body).hexdigest()


def retained(output, reference):
    relative = Path(reference.get('path', ''))
    path = (output / relative).resolve()
    if (relative.is_absolute() or not path.is_relative_to((output / 'inputs').resolve())
            or not re.fullmatch('[0-9a-f]{64}', reference.get('sha256', '')) or not path.is_file()
            or digest(path.read_bytes()) != reference['sha256']):
        raise ValueError('Organizer evidence needs exact retained bytes inside corpus inputs.')
    return path


def capture(output, reference, url, body):
    record = json.loads(retained(output, reference).read_bytes())
    requested = record.get('requested_url', record.get('url', record.get('source', {}).get('url')))
    resolved = record.get('retrieved_url', record.get('resolved_url'))
    if (record.get('status') != 200 or requested != url or resolved != url
            or record.get('sha256') != digest(body) or record.get('bytes') != len(body)):
        raise ValueError('Organizer capture differs from its native URL, status or body.')


def selection(number):
    width, height = 595.2760009765625, 841.8900146484375
    first_page, first_y = BOUNDARIES[number]
    last_page, last_y = BOUNDARIES[number + 1]
    regions = []
    if number:
        regions.append({'page': 1, 'box': [0, 0, width, BOUNDARIES[0][1]], 'context': True, 'column': 0})
    for page in range(first_page, last_page + 1):
        regions.append({'page': page, 'box': [0,
            first_y if page == first_page and number else 0, width,
            last_y if page == last_page else height]})
    return {'regions': regions}


def validate_binding(output, source, problem, memberships, contests):
    """Check native event/day/task, source versions, exact section and excerpt."""
    if source.get('profile') == 'sua-2025-ecfinal':
        from corpus.sources.sua_corpus_pdfs import validate_binding as validate_sua
        return validate_sua(output, source, problem, memberships, contests)
    from corpus.export_problem_corpus import checked_regions
    from corpus.check_problem_corpus import same_region, same_region_links

    matches = [number for number, task in enumerate(TASKS) if task[1] == problem['id']]
    if source.get('profile') != 'ceoi-2006' or len(matches) != 1 or source.get('binding_format') != FORMAT:
        raise ValueError('Organizer PDF needs a registered and reviewed native event/task profile.')
    number = matches[0]
    title, pid, statement_hash, excerpt_hash = TASKS[number]
    day, index = number // 3 + 1, 'ABC'[number % 3]
    cid = CONTESTS[day - 1]
    contest = contests.get(cid)
    lineup = [task[1] for task in TASKS[(day-1)*3:day*3]]
    expected = {'problem_id': pid, 'contest_id': cid, 'role': 'editorial', 'catalog_title': title,
        'catalog_lineup': lineup, 'index': index, 'year': 2006, 'day': day, 'language': 'en',
        'kind': 'official', 'pages': 11, 'pdf_sha256': PACKET_SHA256, 'selection': selection(number)}
    if (any(source.get(key) != value for key, value in expected.items())
            or problem['title'] != title or not contest
            or cid not in {member['contest_id'] for member in memberships}
            or contest['title'] != f'Central European Olympiad in Informatics 2006 (CEOI 2006) Day {day}'
            or contest['problems'] != [{'index': label, 'problemId': task} for label, task in zip('ABC', lineup)]):
        raise ValueError('Organizer PDF native task/day/lineup or reviewed section changed.')
    if (not source.get('review_notes', '').strip() or not isinstance(source.get('differences'), list)
            or any(not isinstance(note, str) or not note.strip() for note in source['differences'])):
        raise ValueError('Organizer PDF needs its source applicability and differences review.')
    publication = source['publication_index']
    index_path = retained(output, publication['snapshot'])
    index_body = index_path.read_bytes()
    if publication['url'] != INDEX_URL or digest(index_body) != INDEX_SHA256:
        raise ValueError('Organizer native index identity changed.')
    capture(output, publication['capture'], INDEX_URL, index_body)
    soup = BeautifulSoup(index_body, 'html5lib')
    links = soup.select('a[href="tasks/solutions.pdf"]')
    if len(links) != 1 or urljoin(INDEX_URL, links[0]['href']) != PACKET_URL:
        raise ValueError('Organizer index lost its original solution packet link.')
    headings = [cell for cell in soup.select('#tasks td') if cell.get_text(' ', strip=True) == f'COMPETITION DAY #{day}']
    if len(headings) != 1:
        raise ValueError('Organizer index has no unique competition-day task group.')
    day_row = headings[0].find_parent('tr').find_next_sibling('tr')
    native_lineup = [anchor['href'] for anchor in day_row.select('a[href]')
        if anchor['href'].endswith('.pdf') and not anchor['href'].endswith('/overview.pdf')]
    if native_lineup != [f'tasks/day{day}/{task[0].lower()}.pdf' for task in TASKS[(day-1)*3:day*3]]:
        raise ValueError('Organizer index task order differs from the catalog day lineup.')
    statement = source['statement']
    href = f'tasks/day{day}/{title.lower()}.pdf'
    native_statement_url = urljoin(INDEX_URL, href)
    statement_path = retained(output, statement['original'])
    statement_body = statement_path.read_bytes()
    if statement.get('url') != native_statement_url or digest(statement_body) != statement_hash:
        raise ValueError('Organizer native statement version or task identity changed.')
    capture(output, statement['capture'], native_statement_url, statement_body)
    archives = json.loads((output / 'inputs/archive-index.json').read_bytes())
    materials = [item for item in contest.get('problemMaterials', []) if item.get('problemId') == pid
        and item.get('role') == 'statement' and item.get('url') == statement.get('catalog_url')]
    if len(materials) != 1 or archives.get(materials[0].get('archiveId'), {}).get('sha256') != statement_hash:
        raise ValueError('Organizer statement lost its byte-identical catalog source binding.')
    with fitz.open(statement_path) as document:
        if any(f'COMPETITION DAY #{day} – {title.upper()}' not in page.get_text() for page in document):
            raise ValueError('Organizer statement native header identifies a different task or day.')
    original = retained(output, source['original'])
    body = original.read_bytes()
    if digest(body) != PACKET_SHA256:
        raise ValueError('Organizer original solution packet version changed.')
    capture(output, source['capture'], PACKET_URL, body)
    excerpt = retained(output, source['excerpt'])
    if source['excerpt']['sha256'] != excerpt_hash:
        raise ValueError('Organizer excerpt differs from its individually reviewed native PDF bytes.')
    navigation = 0
    with fitz.open(original) as native, fitz.open(excerpt) as derived:
        regions = source['selection']['regions']
        if len(native) != 11 or len(derived) != len(regions):
            raise ValueError('Organizer native packet or excerpt page count changed.')
        checked_regions(native, regions)
        for page, region in zip(derived, regions):
            if not same_region(page, native, region) or not same_region_links(page, native[region['page']-1], region, PACKET_URL):
                raise ValueError('Organizer excerpt content or navigation differs from the original native section.')
            navigation += len(page.get_links())
    return {'native_path': original, 'pdf': body, 'excerpt_path': excerpt,
        'excerpt_pdf': excerpt.read_bytes(), 'navigation_links': navigation}


def validate_review(output, source, problem, memberships, contests):
    if source.get('profile') == 'sua-2025-ecfinal':
        from corpus.sources.sua_corpus_pdfs import validate_review as validate_sua
        return validate_sua(output, source, problem, memberships, contests)
    checked = validate_binding(output, source, problem, memberships, contests)
    receipt = output / 'inputs/published-pdfs' / problem['id'] / 'editorial.json'
    if not receipt.is_file():
        raise ValueError('Organizer PDF is missing its reviewed publication receipt.')
    review_bytes = receipt.read_bytes()
    review = json.loads(review_bytes)
    if review != {'schema_version': 1, 'binding': source, 'pdf_sha256': PACKET_SHA256,
            'excerpt_sha256': source['excerpt']['sha256'], 'navigation_links': checked['navigation_links']}:
        raise ValueError('Organizer PDF receipt differs from its exact source binding.')
    detail = {'url': PACKET_URL, 'language': source['language'], 'material_id': None, 'archive_id': None,
        'source_sha256': PACKET_SHA256, 'method': None, 'scope': 'problem',
        'contest_id': source['contest_id'], 'locator': source['selection'], 'source_family': 'published-pdf',
        'publication_url': INDEX_URL, 'publication_original': source['original'],
        'publication_context': {'kind': 'organizer-solution-notes', 'differences': source['differences'],
            'statement_url': source['statement']['catalog_url'], 'statement_sha256': source['statement']['original']['sha256']},
        'published_pdf_review': {'path': str(receipt.relative_to(output)), 'sha256': digest(review_bytes)}}
    return {**checked, 'source': detail, 'kind': source['kind'], 'review': review}


def materialize_pdf(store, published, *, write=True):
    from corpus.export_problem_corpus import Pdf
    # Adoption never reprints or reconverts an already reviewed native excerpt.
    body = published['excerpt_pdf']
    if write:
        existing = store.output / 'objects' / (digest(body) + '.pdf')
        if existing.exists() and existing.read_bytes() != body:
            raise ValueError('Organizer excerpt conflicts with an existing content-addressed object.')
        return store.object(body, 'excerpt')
    return Pdf(digest(body), published['excerpt_path'], 'excerpt')
