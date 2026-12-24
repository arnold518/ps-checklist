"""Bind SUA's current original EC-Final slides to their reviewed catalog editions."""
import json
import re
import unicodedata
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import fitz

from corpus.sources.organizer_corpus_pdfs import FORMAT, capture, digest, retained

PROFILE = 'sua-2025-ecfinal'
CONTEST = '8ce545b5-4bae-5ea1-853f-25bf3a3ab11d'
CONTEST_TITLE = 'The 4th Universal Cup. Stage 15: Grand Prix of China'
INDEX_URL = 'https://sua.ac/wiki/2025-icpc-ecfinal/'
INDEX_SHA256 = 'e179030cdce02949e0aba9227f296a5e3b00a606755738b51a173b78f13096ee'
PACKET_URL = INDEX_URL + 'tutorial-sketch-zh.pdf'
PACKET_SHA256 = '966650ecee50386e82f33eaefe45e5e3e3caec9067505d4e797a3216031edc5c'
STATEMENT_URL = INDEX_URL + 'contest-en.pdf'
STATEMENT_SHA256 = '14d6a5f33836c381019c725b739f0697119959a631287233a79533dc2ce0742a'
# This completed review pins all twelve task identities, exact catalog statement
# editions, current native pages, existing excerpt bytes and reviewed Markdown.
REVIEW_SHA256 = 'cc58fd5fdab0942df3db27a78f28d1e903dc6e47702e69bf45441993b36099fd'


def normalized(value):
    return re.sub('[^a-z0-9]', '', unicodedata.normalize('NFKC', value).lower())


def selection(row):
    first, last = row['native_editorial_pages']
    bounds = [0.0, 0.0, 362.8299865722656, 272.1300048828125]
    return {'regions': [{'page': number, 'box': bounds.copy(),
        **({'context': True} if number in (1, 45) else {})}
        for number in [1, *range(first, last + 1), 45]]}


def validate_binding(output, source, problem, memberships, contests):
    from corpus.export_problem_corpus import checked_regions
    from corpus.check_problem_corpus import same_region, same_region_links

    if source.get('profile') != PROFILE or source.get('binding_format') != FORMAT:
        raise ValueError('SUA PDF needs its registered native event/task profile.')
    review_body = retained(output, source['applicability_review']).read_bytes()
    if digest(review_body) != REVIEW_SHA256:
        raise ValueError('SUA source applicability differs from its completed edition review.')
    review = json.loads(review_body)
    rows = review['rows']
    matches = [row for row in rows if row['problem_id'] == problem['id']]
    if ([row['index'] for row in rows] != list('ABCDEFGHIJKL') or len(matches) != 1
            or len({row['problem_id'] for row in rows}) != 12):
        raise ValueError('SUA source review does not identify its twelve native tasks.')
    row = matches[0]
    number = rows.index(row)
    pid, title, index = row['problem_id'], row['title'], row['index']
    lineup = [item['problem_id'] for item in rows]
    contest = contests.get(CONTEST)
    expected = {'problem_id': pid, 'contest_id': CONTEST, 'role': 'editorial',
        'catalog_title': title, 'catalog_lineup': lineup, 'index': index,
        'catalog_year': '2025', 'native_edition_year': 2025, 'native_held_on': '2026-02-02',
        'language': 'zh-CN', 'kind': 'official', 'pages': 45, 'pdf_sha256': PACKET_SHA256,
        'selection': selection(row), 'differences': row['source_and_applicability_differences']}
    if (any(source.get(key) != value for key, value in expected.items())
            or not source.get('review_notes', '').strip() or problem['title'] != title
            or problem.get('link', {}).get('qoj') != f'https://qoj.ac/problem/{16328+number}'
            or not contest or contest['title'] != CONTEST_TITLE or contest['year'] != '2025'
            or contest.get('link', {}).get('qoj') != 'https://qoj.ac/contest/3295'
            or contest['problems'] != [{'index': item['index'], 'problemId': item['problem_id']} for item in rows]
            or not any(member['contest_id'] == CONTEST and member['index'] == index for member in memberships)
            or any(key in source for key in ('day', 'year', 'repository_url', 'revision', 'file'))):
        raise ValueError('SUA PDF catalog/native task, lineup, edition dates or reviewed section changed.')

    publication = source['publication_index']
    index_body = retained(output, publication['snapshot']).read_bytes()
    if publication.get('url') != INDEX_URL or digest(index_body) != INDEX_SHA256:
        raise ValueError('SUA native publication index identity changed.')
    capture(output, publication['capture'], INDEX_URL, index_body)
    anchors = BeautifulSoup(index_body, 'html5lib').select('a[href]')
    for url in (PACKET_URL, STATEMENT_URL, 'https://qoj.ac/contest/3295?v=1'):
        if sum(urljoin(INDEX_URL, anchor['href']) == url for anchor in anchors) != 1:
            raise ValueError('SUA index lost a unique native booklet or QOJ practice link.')

    statement = source['statement']
    catalog_url = f'https://qoj.ac/download.php?id={16328+number}&type=statement'
    if (statement.get('url') != STATEMENT_URL or statement.get('catalog_url') != catalog_url
            or statement.get('catalog_sha256') != row['catalog_statement_pdf_sha256']
            or statement.get('native_pages') != row['native_statement_pages']):
        raise ValueError('SUA statement applicability changed native pages or the selected catalog version.')
    statement_path = retained(output, statement['original'])
    statement_body = statement_path.read_bytes()
    if digest(statement_body) != STATEMENT_SHA256:
        raise ValueError('SUA native statement booklet version changed.')
    capture(output, statement['capture'], STATEMENT_URL, statement_body)
    archives = json.loads((output / 'inputs/archive-index.json').read_bytes())
    materials = [item for item in contest.get('problemMaterials', []) if item.get('problemId') == pid
        and item.get('role') == 'statement' and item.get('url') == catalog_url]
    if (len(materials) != 1 or archives.get(materials[0].get('archiveId'), {}).get('sha256')
            != row['catalog_statement_pdf_sha256']):
        raise ValueError('SUA editorial lost its reviewed catalog statement-version binding.')
    with fitz.open(statement_path) as document:
        if len(document) != 28 or any(normalized('Problem '+index+' '+title)
                not in normalized(document[page-1].get_text()) for page in statement['native_pages']):
            raise ValueError('SUA native statement pages identify a different task.')

    partial = json.loads(retained(output, row['partial_review']).read_bytes())
    markdown_path = (output / row['partial_review']['path']).with_suffix('.md').resolve()
    if (not markdown_path.is_relative_to((output / 'inputs').resolve()) or not markdown_path.is_file()
            or digest(markdown_path.read_bytes()) != row['editorial_markdown_sha256']
            or partial.get('markdown_sha256') != row['editorial_markdown_sha256']
            or partial.get('pdf_sha256') != row['editorial_excerpt_sha256']
            or partial.get('source_content_review_complete') is not True
            or row.get('source_content_review_complete') is not True
            or row.get('native_source_problem_identity_and_objective_match') is not True):
        raise ValueError('SUA current-edition content differs from its completed native Markdown review.')
    original = retained(output, source['original'])
    body = original.read_bytes()
    if digest(body) != PACKET_SHA256:
        raise ValueError('SUA current native editorial packet version changed.')
    capture(output, source['capture'], PACKET_URL, body)
    excerpt = retained(output, source['excerpt'])
    if source['excerpt']['sha256'] != row['editorial_excerpt_sha256']:
        raise ValueError('SUA excerpt differs from its individually reviewed native PDF bytes.')
    navigation = rasters = 0
    with fitz.open(original) as native, fitz.open(excerpt) as derived:
        regions = source['selection']['regions']
        if len(native) != 45 or len(derived) != len(regions):
            raise ValueError('SUA native packet or excerpt page count changed.')
        checked_regions(native, regions)
        for page, region in zip(derived, regions):
            original_page = native[region['page']-1]
            images = len(page.get_image_info())
            if (not same_region(page, native, region)
                    or not same_region_links(page, original_page, region, PACKET_URL)
                    or images != len(original_page.get_image_info())):
                raise ValueError('SUA excerpt content, inline images or named-target links changed.')
            navigation += len(page.get_links())
            rasters += images
    return {'native_path': original, 'pdf': body, 'excerpt_path': excerpt,
        'excerpt_pdf': excerpt.read_bytes(), 'navigation_links': navigation,
        'native_raster_placements': rasters}


def validate_review(output, source, problem, memberships, contests):
    checked = validate_binding(output, source, problem, memberships, contests)
    receipt = output / 'inputs/published-pdfs' / problem['id'] / 'editorial.json'
    if not receipt.is_file():
        raise ValueError('SUA PDF is missing its reviewed publication receipt.')
    review_bytes = receipt.read_bytes()
    review = json.loads(review_bytes)
    if review != {'schema_version': 1, 'binding': source, 'pdf_sha256': PACKET_SHA256,
            'excerpt_sha256': source['excerpt']['sha256'], 'navigation_links': checked['navigation_links']}:
        raise ValueError('SUA PDF receipt differs from its exact source binding.')
    detail = {'url': PACKET_URL, 'language': source['language'], 'material_id': None, 'archive_id': None,
        'source_sha256': PACKET_SHA256, 'method': None, 'scope': 'problem',
        'contest_id': CONTEST, 'locator': source['selection'], 'source_family': 'published-pdf',
        'publication_url': INDEX_URL, 'publication_original': source['original'],
        'publication_context': {'kind': 'organizer-solution-slides', 'profile': PROFILE,
            'native_edition_year': 2025, 'native_held_on': '2026-02-02',
            'catalog_contest_title': CONTEST_TITLE, 'catalog_year': '2025',
            'differences': source['differences'], 'statement_url': source['statement']['catalog_url'],
            'statement_sha256': source['statement']['catalog_sha256'],
            'native_statement_url': STATEMENT_URL, 'native_statement_sha256': STATEMENT_SHA256,
            'applicability_review': source['applicability_review'],
            'native_raster_placements': checked['native_raster_placements']},
        'published_pdf_review': {'path': str(receipt.relative_to(output)), 'sha256': digest(review_bytes)}}
    return {**checked, 'source': detail, 'kind': source['kind'], 'review': review}
