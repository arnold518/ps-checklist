"""Check corpus memberships, provenance, Markdown assets, and PDF file slots."""

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sys
from uuid import UUID
from zipfile import ZipFile

from bs4 import BeautifulSoup
import fitz
from urllib.parse import quote, urljoin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import (  # noqa: E402
    ASSET_PATH, CONVERTED, DEFAULT_COVERAGE_REVIEWS, DEFAULT_OUTPUT, DEFAULT_REPOSITORY_EDITORIALS, DEFAULT_SELECTIONS, DEFAULT_TRANSCRIPTIONS, MAX_FILE,
    Pdf, PdfStore, ROLES, NAVIGATION_COPY_VERSION, catalog_records, checked_regions,
    coverage_review, insert_pdf_pages, load_coverage_reviews, material_sources, original_packet_coverage,
    original_packet_order, physical_page, read_json, scoped_problem_sources,
    section_transcription, source_info, split_problem, verify_assets, reviewed_judge_original,
)
from storage.archive import LOCAL_ROOT  # noqa: E402
from corpus.sources.codeforces_corpus_editorials import validate_review as validate_cf_editorial  # noqa: E402
from corpus.sources.usaco_corpus_sources import validate_binding as validate_usaco_binding  # noqa: E402
from corpus.sources.tjsct_corpus_statements import validate_review as validate_tjsct_statement  # noqa: E402
from corpus.sources.bzoj_corpus_statements import validate_review as validate_bzoj_statement  # noqa: E402
from corpus.sources.classic_bzoj_corpus_statements import validate_review as validate_classic_bzoj_statement  # noqa: E402
from corpus.sources.qoj_corpus_statements import validate_review as validate_qoj_statement  # noqa: E402
from corpus.sources.repository_corpus_editorials import validate_review as validate_repository_editorial  # noqa: E402
from corpus.sources.published_corpus_pdfs import (  # noqa: E402
    DEFAULT_BINDINGS as DEFAULT_PUBLISHED_PDFS, bindings as published_pdf_bindings,
    validate_review as validate_published_pdf,
    materialize_pdf as materialize_published_pdf,
)
from corpus.sources.native_corpus_resources import (  # noqa: E402
    DEFAULT_REQUIREMENTS as DEFAULT_NATIVE_RESOURCES, load_requirements as load_native_resource_requirements,
    validate as validate_native_resources,
)
from corpus.sources.editorial_corpus_versions import (  # noqa: E402
    DEFAULT_BINDINGS as DEFAULT_EDITORIAL_VERSIONS, bindings as editorial_version_bindings,
    reconcile as reconcile_editorial_versions,
)

from corpus.problem_corpus_content import content_issues  # noqa: E402
from corpus.packet_corpus_equivalence import (  # noqa: E402
    DEFAULT_REVIEWS as DEFAULT_PACKET_REVIEWS, load_reviews as load_packet_reviews,
    page_navigation, same_navigation, same_page,
    validate_binding as validate_packet_binding,
    check_navigation_locator, check_selected_navigation, PRESENTATION_NAVIGATION,
)

STATUSES = {'ready', 'partial', 'pending', 'missing'}
HEX = re.compile('[0-9a-f]{64}')


@lru_cache(maxsize=None)
def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_source(item):
    if not isinstance(item.get('url'), str) or not item['url'].startswith(('https://', 'http://')):
        raise ValueError('Source URL must identify an HTTP resource.')
    for key in ('source_sha256', 'source_page_sha256'):
        if item.get(key) and not HEX.fullmatch(item[key]):
            raise ValueError(f'Invalid source hash for {item["url"]}.')


def check_pdf_figure(store, pdf, asset):
    source = (pdf or {}).get('source') or {}
    if (asset.get('source_url') != source.get('url')
            or asset.get('source_sha256') != source.get('source_sha256')):
        raise ValueError('PDF figure provenance differs from its selected PDF.')
    selected = Pdf(pdf['sha256'], (store.output / pdf['path']).resolve(), pdf['kind'])
    locator = source.get('locator') or {}
    location = asset['locator']
    with fitz.open(selected.path) as document:
        positions = [number for number in range(1, len(document) + 1)
                     if physical_page(locator, number) == location['page']
                     and (not locator.get('regions') or fitz.Rect(locator['regions'][number - 1]['box'])
                          .contains(fitz.Rect(location['box'])))]
    if len(positions) != 1:
        raise ValueError('PDF figure does not identify one selected source page.')
    expected = store.figure(selected, source, locator,
        {'page': positions[0], 'box': location['box'], 'xref': location.get('xref'), 'alt': asset['alt'],
         'image_copy_version': asset.get('image_copy_version'),
         'vector_copy_version': asset.get('vector_copy_version')},
        write=False)
    if expected != asset:
        raise ValueError('PDF figure bytes differ from its source image, mask, or region.')


def check_pdf_slot(output, archive, scope, identifier, role, pdf, pdf_info):
    if not HEX.fullmatch(pdf['sha256']):
        raise ValueError(f'Invalid PDF hash for {scope} {identifier} {role}.')
    expected = Path('pdf') / scope / identifier / (role + '.pdf')
    if pdf['path'] != expected.as_posix():
        raise ValueError(f'PDF slot has an unexpected path for {identifier} {role}.')
    target = (output / expected).resolve(strict=True)
    if not (target.is_relative_to(output / 'objects') or target.is_relative_to(archive.resolve())):
        raise ValueError(f'PDF target escapes the corpus and archive for {identifier} {role}.')
    if sha256(target) != pdf['sha256']:
        raise ValueError(f'PDF bytes differ from their hash for {identifier} {role}.')
    if target not in pdf_info:
        with fitz.open(target) as document:
            if not document.is_pdf or not document.page_count or document.needs_pass:
                raise ValueError(f'PDF is empty, encrypted, or invalid for {identifier} {role}.')
            pdf_info[target] = document.page_count
    return target


def same_region(excerpt, original, region):
    # A CropBox gives an independent rendering of the source coordinates.
    # Region exports use a clipped Form XObject and retain vector content.
    with fitz.open() as reference:
        insert_pdf_pages(reference, original, from_page=region['page'] - 1, to_page=region['page'] - 1)
        reference[0].set_cropbox(fitz.Rect(region['box']))
        expected = reference[0]
        if any(abs(a - b) > .01 for a, b in zip(excerpt.rect, expected.rect)):
            return False
        matrix = fitz.Matrix(.8, .8)
        first = excerpt.get_pixmap(matrix=matrix, alpha=False)
        second = expected.get_pixmap(matrix=matrix, alpha=False)
        if (first.width, first.height) != (second.width, second.height):
            return False
        actual, reference = first.samples, second.samples
        if actual == reference:
            return True
        # Independent CropBox and Form rendering can differ by one channel
        # quantization step at a fractional origin. Text must still be exact.
        return (excerpt.get_text(sort=True) == expected.get_text(sort=True)
                and all(abs(a - b) <= 1 for a, b in zip(actual, reference)))


def same_region_links(excerpt, original, region, source_url):
    box = fitz.Rect(region['box'])
    expected = []
    for link in original.get_links():
        visible = fitz.Rect(link['from']) & box
        if visible.is_empty:
            continue
        if link['kind'] == fitz.LINK_URI:
            uri = link['uri']
        elif link['kind'] == fitz.LINK_GOTO and link.get('page', -1) >= 0:
            uri = source_url.split('#', 1)[0] + '#page=' + str(link['page'] + 1)
        elif link['kind'] == fitz.LINK_NAMED and link.get('nameddest'):
            uri = source_url.split('#', 1)[0] + '#nameddest=' + quote(link['nameddest'], safe='')
        else:
            return False
        expected.append((uri, [visible.x0 - box.x0, visible.y0 - box.y0,
                               visible.x1 - box.x0, visible.y1 - box.y0]))
    actual = excerpt.get_links()
    return len(actual) == len(expected) and all(
        link['kind'] == fitz.LINK_URI and link['uri'] == uri
        and all(abs(a - b) < .02 for a, b in zip(link['from'], bounds))
        for link, (uri, bounds) in zip(actual, expected))


def collect_pdf_diagnostics(records, scope, identifier, role, pdf, operation):
    messages = fitz.TOOLS.mupdf_warnings(reset=True)
    if messages:
        records.append({'scope': scope, 'id': identifier, 'role': role,
                        'path': pdf['path'], 'sha256': pdf['sha256'],
                        'operation': operation, 'messages': messages.splitlines()})


def check_corpus(args):
    # A new verification call must observe files changed since an earlier call.
    sha256.cache_clear()
    output = args.output.resolve()
    manifest = read_json(output / 'manifest.json')
    catalog = read_json(output / 'inputs/catalog.json')
    contests, problems, memberships = catalog_records(catalog, set())
    native_requirements = load_native_resource_requirements(
        getattr(args, 'native_resources', DEFAULT_NATIVE_RESOURCES), problems)
    direct_sources, shared_sources = material_sources(contests)
    published_registry = published_pdf_bindings(getattr(args, 'published_pdfs', DEFAULT_PUBLISHED_PDFS))
    version_registry = editorial_version_bindings(getattr(args, 'editorial_versions', DEFAULT_EDITORIAL_VERSIONS))
    archives = read_json(output / 'inputs/archive-index.json')
    store = PdfStore(output, args.archive, archives)
    coverage = load_coverage_reviews(getattr(args, 'coverage_reviews', DEFAULT_COVERAGE_REVIEWS),
                                    contests, (direct_sources, shared_sources), archives, output, args.archive)
    if manifest.get('source_coverage_reviews', []) != list(coverage.values()):
        raise ValueError('Manifest source coverage differs from the pinned reviews.')
    packet_reviews = load_packet_reviews(getattr(args, 'packet_reviews', DEFAULT_PACKET_REVIEWS),
                                        contests, shared_sources, archives)
    if manifest.get('packet_equivalence_reviews', []) != list(packet_reviews.values()):
        raise ValueError('Manifest packet equivalence differs from its pinned reviews.')
    if manifest['problems'].keys() != problems.keys() or manifest['contests'].keys() != contests.keys():
        raise ValueError('Corpus manifest does not cover the saved curated catalog.')
    if {path.stem for path in (output / 'problems').glob('*.md')} != problems.keys():
        raise ValueError('Markdown files do not cover the manifest problem UUIDs.')
    selections = read_json(args.selections)
    counts = Counter()
    kinds = Counter()
    assets = set()
    targets = {}
    pdf_info = {}
    pdf_diagnostics = []
    html_receipts = Counter()
    published_presentation = Counter()
    render_scales = Counter()
    excluded_edges = 0
    transcription_count = conversion_count = 0
    navigation_excerpts, navigation_links = 0, 0
    published_links = 0
    published_reviews = {}
    archive_member_count = 0
    retained_markdown, retained_pdf_slots = set(), set()
    retained_versions = []
    retained_version_count = 0
    for pid, record in manifest['problems'].items():
        str(UUID(pid))
        metadata, _, contents = split_problem((output / 'problems' / f'{pid}.md').read_text(), pid)
        if metadata['contest_memberships'] != memberships[pid] or record['memberships'] != memberships[pid]:
            raise ValueError(f'Problem memberships differ from the catalog for {pid}.')
        for role in ROLES:
            section = metadata[role]
            material = record['materials'][role]
            status = material['markdown_status']
            shared = []
            for member in memberships[pid]:
                shared.extend(shared_sources[member['contest_id'], None, role])
                if member['group_id'] is not None:
                    shared.extend(shared_sources[member['contest_id'], member['group_id'], role])
            direct, shared, excluded = scoped_problem_sources(pid, role, direct_sources[pid, role], shared,
                                                             coverage, archives)
            if (material['direct_sources'] != [source_info(source, archives) for source in direct]
                    or material['shared_candidates'] != [source_info(source, archives) for source in shared]
                    or material.get('excluded_sources', []) != excluded
                    or section.get('excluded_sources', []) != excluded):
                raise ValueError(f'Problem source coverage differs from its review for {pid} {role}.')
            excluded_edges += len(excluded)
            if excluded:
                if status == 'ready' and any((source['url'], source.get('contest_id')) ==
                        (item['source']['url'], item['source']['contest_id'])
                        for source in section['sources'] for item in excluded):
                    raise ValueError(f'A ready section uses an excluded source for {pid} {role}.')
                if (not direct and not shared and not material['preferred_source']
                        and not contents[role].strip() and status != 'missing'):
                    raise ValueError(f'An excluded link still counts as an available source for {pid} {role}.')
                slot = output / 'pdf/problems' / pid / (role + '.pdf')
                if not material['pdf'] and (slot.exists() or slot.is_symlink()):
                    raise ValueError(f'An excluded PDF slot is still present for {pid} {role}.')
            if status not in STATUSES:
                raise ValueError(f'Unrecognized {role} status for {pid}.')
            if status != section['status'] and not material.get('review_issue'):
                raise ValueError(f'Manifest status differs from frontmatter for {pid} {role}.')
            if (material['markdown_sources'] != section['sources'] or material['assets'] != section.get('assets', [])
                    or material.get('resources', []) != section.get('resources', [])):
                raise ValueError(f'Manifest provenance differs from frontmatter for {pid} {role}.')
            for key in ('retained_versions', 'version_reconciliation'):
                if material.get(key) != section.get(key):
                    raise ValueError(f'Manifest editorial versions differ from frontmatter for {pid}.')
            for source in section['sources']:
                check_source(source)
            pdf = material['pdf']
            checked_figures = set()
            for asset in [*material.get('source_figures', []), *material['assets']]:
                if asset.get('kind') != 'pdf_figure':
                    continue
                fingerprint = json.dumps(asset, sort_keys=True)
                if fingerprint not in checked_figures:
                    check_pdf_figure(store, pdf, asset)
                    checked_figures.add(fingerprint)
            transcription = section_transcription(getattr(args, 'transcriptions', DEFAULT_TRANSCRIPTIONS), store,
                pid, role, Pdf(pdf['sha256'], (output / pdf['path']).resolve(), pdf['kind']) if pdf else None,
                pdf.get('source') if pdf else None,
                resource_requirement=native_requirements.get((pid, role)))
            published = validate_published_pdf(output, problems[pid], memberships[pid], role, contests, published_registry)
            if published:
                expected = published['source']
                expected_pdf = materialize_published_pdf(store, published, write=False)
                if (not pdf or pdf['kind'] != expected_pdf.kind or pdf['sha256'] != expected_pdf.digest
                        or pdf.get('source') != expected
                        or len(section['sources']) != 1
                        or any(section['sources'][0].get(key) != value for key, value in expected.items() if key != 'method')
                        or any(material['preferred_source'].get(key) != value for key, value in expected.items() if key != 'method')
                        or section.get('kind') != published['kind']):
                    raise ValueError(f'Published PDF content or provenance differs for {pid} {role}.')
                if status == 'ready' and not transcription:
                    raise ValueError(f'A published PDF needs a reviewed Markdown transcription before it is ready: {pid}.')
                published_reviews[pid, role] = published
                published_links += published['navigation_links']
                published_presentation.update(published['review'].get('presentation', {}))
                html_receipts['published-pdfs'] += 1
            elif pdf and (pdf['kind'] == 'published_pdf'
                          or (pdf.get('source') or {}).get('source_family') == 'published-pdf'):
                raise ValueError(f'Published PDF receipt is unavailable for {pid} {role}.')
            if transcription:
                if (section['sources'] != [transcription['source']]
                        or status != transcription['status'] or section['issues'] != transcription['issues']
                        or section.get('language') != transcription['source']['language']
                        or (role == 'editorial' and section.get('kind') != transcription['kind'])
                        or material['assets'] != transcription['assets']
                        or section.get('resources', []) != transcription.get('resources', [])
                        or contents[role].strip('\n') != transcription['body'].strip('\n')
                        or (transcription['task_mode'] is not None
                            and metadata.get('task_mode') != transcription['task_mode'])):
                    raise ValueError(f'Transcription differs from the corpus for {pid} {role}.')
                if transcription['source']['method'] == CONVERTED:
                    conversion_count += 1
                else:
                    transcription_count += 1
            elif any(source.get('transcription_review') for source in section['sources']):
                raise ValueError(f'Transcription review files are unavailable for {pid} {role}.')
            selection = selections.get(pid, {}).get(role) or {}
            if selection.get('figures') and not transcription:
                selected_pdf = Pdf(pdf['sha256'], (output / pdf['path']).resolve(), pdf['kind'])
                expected_figures = [store.figure(selected_pdf, pdf['source'],
                    pdf['source'].get('locator') or {}, figure, write=False)
                    for figure in selection['figures']]
                if material.get('source_figures', []) != expected_figures:
                    raise ValueError(f'PDF figures differ from the pinned selection for {pid} {role}.')
            verify_assets(output, material['assets'])
            if status == 'ready' and not transcription and (section.get('resources') or (pid, role) in native_requirements):
                validate_native_resources(output, section.get('resources', []), contents[role],
                    pdf_sha256=pdf['sha256'] if pdf else None,
                    requirement=native_requirements.get((pid, role)))
            references = set(ASSET_PATH.findall(contents[role]))
            if status == 'ready':
                if not contents[role].strip() or not section['sources'] or section['issues']:
                    raise ValueError(f'Ready section lacks content or has unresolved issues for {pid} {role}.')
                if found := content_issues(role, contents[role]):
                    raise ValueError(f'Ready section is incomplete for {pid} {role}. {" ".join(found)}')
                if references != {asset['path'] for asset in material['assets']}:
                    raise ValueError(f'Image links differ from their provenance records for {pid} {role}.')
                if re.search(r'!\[[^\]]*\]\(https?://|<img\b[^>]*src=["\x27]https?://', contents[role]):
                    raise ValueError(f'Ready section still has an external image for {pid} {role}.')
            assets.update(asset['sha256'] for asset in material['assets'])
            counts[f'markdown_{role}_{status}'] += 1
            repository = (validate_repository_editorial(output, problems[pid], memberships[pid],
                          getattr(args, 'repository_editorials', DEFAULT_REPOSITORY_EDITORIALS), contests=contests, problems=problems)
                          if role == 'editorial' else None)
            version_binding = version_registry.get(pid) if role == 'editorial' else None
            legacy = ({'source': repository['source'], 'markdown': repository['markdown'], 'pdf': repository['pdf'],
                       'assets': repository['review']['assets'], 'issues': repository['review'].get('issues', [])}
                      if repository and (version_binding or published) else None)
            reconciliation = reconcile_editorial_versions(output, problems[pid], memberships[pid],
                version_binding, published, legacy, transcription, pdf['sha256'] if pdf else None, store)
            for key in ('retained_versions', 'version_reconciliation'):
                if section.get(key) != (reconciliation.get(key) if reconciliation else None):
                    raise ValueError(f'Retained editorial version provenance is unavailable or changed for {pid}.')
            if reconciliation:
                for version in reconciliation['retained_versions']:
                    retained_markdown.add(output / version['markdown']['path'])
                    record_pdf = version['pdf']
                    retained_versions.append((pid, role, version))
                    retained_pdf_slots.add(output / record_pdf['path'])
                    assets.update(asset['sha256'] for asset in version['section']['assets'])
                    retained_version_count += 1
            if repository:
                expected_issues = repository['review'].get('issues', []) or content_issues(role, repository['markdown'])
                expected_status = 'partial' if expected_issues else 'ready'
                if not reconciliation and (section['sources'] != [repository['source']]
                        or material['preferred_source'] != repository['source']
                        or section.get('kind') != repository['source']['editorial_kind'] or status != expected_status
                        or section['issues'] != expected_issues or material['assets'] != repository['review']['assets']
                        or contents[role].strip('\n') != repository['markdown'].strip('\n')):
                    raise ValueError(f'Repository editorial content or provenance differs from its review for {pid}.')
                pdf = material['pdf']
                if not reconciliation and pdf and pdf['kind'] == 'rendered_source' and (
                        pdf['sha256'] != repository['review']['pdf_sha256']
                        or pdf['source'] != repository['source']):
                    raise ValueError(f'Repository editorial PDF differs from its native rendering for {pid}.')
                html_receipts['repository-editorials'] += 1
            elif pdf and (pdf.get('source') or {}).get('source_family') in ('repository-markdown', 'repository-text', 'linked-markdown', 'archived-usaco-html'):
                raise ValueError(f'Repository Markdown source receipt is unavailable for {pid}.')
            for family in ('html', 'judge-statements'):
                receipt = output / 'inputs' / family / pid / f'{role}.json'
                if not receipt.is_file():
                    continue
                review = read_json(receipt)
                if family == 'judge-statements' and review.get('source_family') in ('usaco-tjsct', 'usaco-bzoj', 'usaco-classic-bzoj', 'qoj-native-html', 'qoj-bound-archive-html'):
                    if role != 'statement':
                        raise ValueError('The TJ historical source only supplies problem statements.')
                    validator = {'usaco-tjsct': validate_tjsct_statement,
                                 'usaco-bzoj': validate_bzoj_statement,
                                 'usaco-classic-bzoj': validate_classic_bzoj_statement,
                                 'qoj-native-html': validate_qoj_statement,
                                 'qoj-bound-archive-html': validate_qoj_statement}[review['source_family']]
                    validator(output, receipt.with_suffix(''), review, problems[pid], contests, problems)
                    native_mode = review.get('source_binding', {}).get('task_mode')
                    if native_mode is not None and metadata.get('task_mode') != native_mode:
                        raise ValueError(f'Native statement task mode differs from its reviewed protocol for {pid}.')
                    expected = {'url': review['url'], 'source_sha256': review['html_sha256'],
                        'source_family': review['source_family'], 'source_binding': review['source_binding'],
                        'locator': review['locator'], 'judge_url': review['judge_url']}
                    if (len(section['sources']) != 1 or any(section['sources'][0].get(key) != value
                                                           for key, value in expected.items())
                            or any(material['preferred_source'].get(key) != value for key, value in expected.items())):
                        raise ValueError(f'Historical statement provenance differs from its source review for {pid}.')
                if family == 'html' and (review.get('organizer') == 'usaco' or review.get('organizer_binding')):
                    validate_usaco_binding(output, review, problems[pid], role, contests, problems)
                    expected = {'url': review['url'], 'source_sha256': review['html_sha256'],
                                'organizer_binding': review['organizer_binding']}
                    if (len(section['sources']) != 1 or any(section['sources'][0].get(key) != value
                                                           for key, value in expected.items())
                            or any(material['preferred_source'].get(key) != value for key, value in expected.items())):
                        raise ValueError(f'USACO organizer provenance differs from its review for {pid} {role}.')
                    if role == 'editorial' and section.get('kind') != 'official':
                        raise ValueError(f'The organizer-linked USACO solution is mislabeled for {pid}.')
                if family == 'judge-statements' and review.get('original_pdf'):
                    if (role != 'statement'
                            or review['judge_url'] != problems[pid]['link'].get(review.get('judge', 'ojuz'))):
                        raise ValueError(f'Judge booklet task binding differs for {pid}.')
                    original = reviewed_judge_original(output, review, receipt.with_suffix('.html').read_bytes())
                    expected = {'url': review['url'], 'source_sha256': original.digest,
                        'source_page_sha256': review['html_sha256'], 'judge_url': review['judge_url'],
                        'original_pdf': review['original_pdf'], 'locator': review['locator']}
                    bound = [material['preferred_source']]
                    if (material['pdf'] and (material['pdf'].get('source') or {}).get('original_pdf')):
                        bound.append(material['pdf']['source'])
                    if any(source.get(key) != value for source in bound for key, value in expected.items()):
                        raise ValueError(f'Judge booklet provenance differs from its review for {pid}.')
                if family == 'html' and review.get('judge') == 'cf' and not transcription:
                    validate_cf_editorial(output, receipt.with_suffix(''), review, problems[pid])
                    if section.get('kind') != review.get('kind'):
                        raise ValueError(f'Editorial publication kind differs from its review for {pid}.')
                    expected = {'url': review['url'], 'source_sha256': review['html_sha256'],
                                'locator': review['locator'], 'source_parts': review.get('source_parts', [])}
                    if review.get('judge_binding'):
                        expected['judge_binding'] = review['judge_binding']
                        expected['judge_url'] = review['judge_url']
                    if len(section['sources']) != 1 or any(
                            section['sources'][0].get(key, [] if key == 'source_parts' else None) != value
                            for key, value in expected.items()):
                        raise ValueError(f'Editorial source payload provenance differs from its review for {pid}.')
                has_markdown = family == 'html' or review.get('method') != 'pdf'
                for extension in ('html', 'pdf', *(['md'] if has_markdown else [])):
                    if sha256(receipt.with_suffix('.' + extension)) != review[extension + '_sha256']:
                        raise ValueError(f'Reviewed source bytes changed for {pid} {role} {extension}.')
                pdf = material['pdf']
                pdf_source = (pdf.get('source') or material['preferred_source']) if pdf else None
                if (pdf and pdf['kind'] == 'rendered_html' and pdf_source['url'] == review['url']
                        and pdf['sha256'] != review['pdf_sha256']):
                    raise ValueError(f'The PDF slot uses an older native rendering for {pid} {role}.')
                if has_markdown and not transcription:
                    expected_issues = review.get('issues') or content_issues(role, contents[role])
                    expected_status = 'partial' if expected_issues else 'ready'
                    if status != expected_status or section['issues'] != expected_issues:
                        raise ValueError(f'Checked Markdown review status differs from the corpus for {pid} {role}.')
                    if receipt.with_suffix('.md').read_text().strip('\n') != contents[role].strip('\n'):
                        raise ValueError(f'Reviewed Markdown differs from the corpus for {pid} {role}.')
                    if review['assets'] != material['assets']:
                        raise ValueError(f'Reviewed image provenance differs from the corpus for {pid} {role}.')
                    if review['assets']:
                        with fitz.open(receipt.with_suffix('.pdf')) as native:
                            if any(not (page.rect + (-1, -1, 1, 1)).contains(fitz.Rect(item['bbox']))
                                   for page in native for item in page.get_image_info()):
                                raise ValueError(f'A native PDF splits a source figure across pages for {pid} {role}.')
                    if review.get('media'):
                        page = BeautifulSoup(receipt.with_suffix('.html').read_bytes(), 'html.parser')
                        frames = page.select('iframe[src]')
                        if len(frames) != len(review['media']):
                            raise ValueError(f'Embedded media count differs from the source for {pid} {role}.')
                        for frame, media in zip(frames, review['media'], strict=True):
                            if (media['url'] != urljoin(review['url'], frame['src'])
                                    or media['element_sha256'] != hashlib.sha256(str(frame).encode()).hexdigest()
                                    or media['url'] not in contents[role]):
                                raise ValueError(f'Embedded media provenance differs from the source for {pid} {role}.')
                if review.get('math_renderer'):
                    tool = review['math_renderer']
                    renderer = Path(tool['path'])
                    if not renderer.is_file():
                        # Receipts can name the path on another computer.
                        renderer = output / 'inputs/renderers' / renderer.name
                    if sha256(renderer.resolve()) != tool['sha256']:
                        raise ValueError(f'Math renderer bytes changed for {pid} {role}.')
                html_receipts[family] += 1

    if (set((output / 'versions').glob('*.editorial.*.md')) != retained_markdown
            or set((output / 'pdf/versions').glob('*/*/editorial.pdf')) != retained_pdf_slots):
        raise ValueError('Retained editorial version files or PDF slots differ from their manifest bindings.')
    for scope in ('problems', 'contests'):
        for identifier, record in manifest[scope].items():
            if scope == 'contests' and record['problems'] != contests[identifier]['problems']:
                raise ValueError(f'Contest problem order differs from the catalog for {identifier}.')
            for role in ROLES:
                material = record['materials'][role]
                pdf = material['pdf']
                if not pdf:
                    continue
                target = check_pdf_slot(output, args.archive, scope, identifier, role, pdf, pdf_info)
                targets[scope, identifier, role] = target
                kinds[scope, role, pdf['kind']] += 1
                counts[f'{"problem" if scope == "problems" else "contest"}_{role}_pdf'] += 1
                if scope == 'problems':
                    source = pdf.get('source') or material['preferred_source']
                    locator = source.get('locator') or {}
                    if pdf['kind'] == 'archive_member':
                        selection = selections.get(identifier, {}).get(role) or {}
                        eligible = [*material['direct_sources'], *material['shared_candidates']]
                        identity = ('url', 'contest_id', 'archive_id', 'source_sha256')
                        matches = [item for item in eligible
                                   if all(item.get(key) == source.get(key) for key in identity)]
                        if (len(matches) != 1 or not isinstance(locator.get('archive_member'), str)
                                or any(locator.get(key) for key in ('pages', 'context_pages', 'regions'))
                                or any(selection.get(key) != source.get(key)
                                       for key in ('url', 'contest_id', 'source_sha256'))
                                or selection.get('locator') != locator):
                            raise ValueError(f'Archive member provenance differs from its selection for {identifier} {role}.')
                        archived = store.verified_archive({'archiveId': source.get('archive_id')})
                        if not archived or archived.name != source['source_sha256']:
                            raise ValueError(f'Archive member original changed for {identifier} {role}.')
                        with ZipFile(archived) as container:
                            member = container.getinfo(locator['archive_member'])
                            if member.is_dir() or member.file_size > MAX_FILE:
                                raise ValueError(f'Invalid archive PDF member for {identifier} {role}.')
                            with container.open(member) as stream:
                                member_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                        if member_digest != pdf['sha256']:
                            raise ValueError(f'Archived PDF member content differs from its source ZIP for {identifier} {role}.')
                        archive_member_count += 1
                    rendered_original = None
                    if locator.get('document_render'):
                        selection = selections.get(identifier, {}).get(role, {})
                        if (selection.get('source_sha256') != source['source_sha256']
                                or selection.get('locator') != locator):
                            raise ValueError(f'Document conversion provenance differs for {identifier} {role}.')
                        rendered_original = store.rendered_document(
                            {'archiveId': source.get('archive_id')}, locator)
                    checked = published_reviews.get((identifier, role)) if scope == 'problems' else None
                    if 'navigation' in locator and checked:
                        if not checked or source != checked['source']:
                            raise ValueError(f'Published PDF navigation provenance differs for {identifier} {role}.')
                        if pdf['kind'] == 'excerpt':
                            with fitz.open(checked['native_path']) as original, fitz.open(target) as excerpt:
                                navigation_links += check_selected_navigation(excerpt, original, locator)
                                navigation_excerpts += 1
                    if 'navigation' in locator and not checked:
                        check_navigation_locator(locator)
                        selection = selections.get(identifier, {}).get(role, {})
                        eligible = [*material['direct_sources'], *material['shared_candidates']]
                        identity = ('url', 'contest_id', 'archive_id', 'source_sha256')
                        matches = [item for item in eligible
                                   if all(item.get(key) == source.get(key) for key in identity)]
                        if (pdf['kind'] != 'excerpt' or len(matches) != 1
                                or selection.get('locator') != locator
                                or any(selection.get(key) != source.get(key)
                                       for key in ('url', 'contest_id', 'source_sha256'))):
                            raise ValueError(f'Reviewed PDF navigation provenance differs for {identifier} {role}.')
                        original_path = (rendered_original.path if rendered_original
                                         else args.archive / source['source_sha256'])
                        original_digest = (rendered_original.digest if rendered_original
                                           else source['source_sha256'])
                        if sha256(original_path) != original_digest:
                            raise ValueError(f'Reviewed PDF navigation original changed for {identifier} {role}.')
                        with fitz.open(original_path) as original, fitz.open(target) as excerpt:
                            navigation_links += check_selected_navigation(excerpt, original, locator)
                            navigation_excerpts += 1
                    for page in pdf.get('visual_pages', []):
                        if (not 1 <= page['page'] <= pdf_info[target]
                                or page['source_page'] != physical_page(locator, page['page'])):
                            raise ValueError(f'Graphic location differs from source pages for {identifier} {role}.')
                        if locator.get('regions'):
                            box = locator['regions'][page['page'] - 1]['box']
                            expected = [[x0 + box[0], y0 + box[1], x1 + box[0], y1 + box[1]]
                                        for x0, y0, x1, y1 in page['raster_boxes']]
                            if page.get('source_box') != box or page.get('source_raster_boxes') != expected:
                                raise ValueError(f'Cropped graphic coordinates differ from their source for {identifier} {role}.')
                    if args.check_pages and pdf['kind'] == 'excerpt':
                        if checked:
                            if source != checked['source']:
                                raise ValueError(f'Published excerpt provenance differs for {identifier} {role}.')
                            original_path, original_digest = checked['native_path'], checked['review']['pdf_sha256']
                        elif source.get('original_pdf'):
                            prefix = output / 'inputs/judge-statements' / identifier / 'statement'
                            review = read_json(prefix.with_suffix('.json'))
                            original = reviewed_judge_original(output, review, prefix.with_suffix('.html').read_bytes())
                            if (not original or review['original_pdf'] != source['original_pdf']
                                    or review['url'] != source['url'] or review['locator'] != locator):
                                raise ValueError(f'Judge booklet provenance differs for {identifier}.')
                            original_path, original_digest = original.path, original.digest
                        else:
                            original_path = (rendered_original.path if rendered_original
                                             else args.archive / source['source_sha256'])
                            original_digest = (rendered_original.digest if rendered_original
                                               else source['source_sha256'])
                            selection = selections[identifier][role]
                            if selection['source_sha256'] != source['source_sha256'] or selection['locator'] != locator:
                                raise ValueError(f'Excerpt provenance differs from reviewed selection for {identifier} {role}.')
                        if sha256(original_path) != original_digest:
                            raise ValueError(f'Excerpt original has changed for {identifier} {role}.')
                        with fitz.open(original_path) as original, fitz.open(target) as excerpt:
                            if locator.get('regions'):
                                checked_regions(original, locator['regions'])
                                valid = len(locator['regions']) == excerpt.page_count and all(
                                    same_region(excerpt[index], original, region)
                                    and same_region_links(excerpt[index], original[region['page'] - 1], region, source['url'])
                                    for index, region in enumerate(locator['regions']))
                            else:
                                ranges = [*locator.get('context_pages', []), locator['pages']]
                                physical = [page for first, last in ranges for page in range(first, last + 1)]
                                valid = len(physical) == excerpt.page_count and all(
                                    same_page(excerpt[index], original[page - 1], render_scales=render_scales)
                                    for index, page in enumerate(physical))
                            if not valid:
                                raise ValueError(f'Excerpt page content changed for {identifier} {role}.')
                collect_pdf_diagnostics(pdf_diagnostics, scope, identifier, role, pdf, 'verify_pdf')
    if dict(counts) != manifest['counts']:
        raise ValueError(f'Corpus counts differ from verified contents: {dict(counts)}.')
    # Source and figure validators can queue MuPDF warnings. Keep version slot
    # diagnostics in the PDF phase, after the existing primary collectors drain
    # those warnings, rather than attributing them to an unrelated alternative.
    for pid, role, version in retained_versions:
        pdf = version['pdf']
        identifier = pid + '/' + version['version_id']
        target = check_pdf_slot(output, args.archive, 'versions', identifier, role, pdf, pdf_info)
        targets['versions', identifier, role] = target
        collect_pdf_diagnostics(pdf_diagnostics, 'versions', identifier, role, pdf, 'verify_retained_version')
    packets, packet_pages, originals = 0, 0, 0
    equivalence_pages, equivalence_links = 0, 0
    used_packet_reviews = set()
    packet_order = Counter()
    packet_coverage = Counter()
    for cid, contest in manifest['contests'].items():
        for role in ROLES:
            material = contest['materials'][role]
            expected_sources = [source_info(item, archives) for item in shared_sources[cid, None, role]]
            if material['sources'] != expected_sources:
                raise ValueError(f'Contest sources differ from the catalog for {cid} {role}.')
            expected_reviews = sorted({review['review_id'] for source in shared_sources[cid, None, role]
                if (review := coverage_review(source, role, coverage, archives))})
            if material.get('source_coverage_reviews', []) != expected_reviews:
                raise ValueError(f'Contest source coverage review bindings differ for {cid} {role}.')
            pdf = material['pdf']
            expected_order = 'verified' if pdf and pdf['kind'] == 'compiled' else 'missing' if not pdf else None
            expected_coverage = expected_order
            equivalence = None
            if material.get('original_order'):
                digest = material['original_order']['source_sha256']
                equivalence = packet_reviews.get((cid, role, digest))
                if equivalence:
                    proof = validate_packet_binding(equivalence, contest['problems'], manifest['problems'], role,
                        digest, args.archive / digest,
                        {member['problemId']: targets['problems', member['problemId'], role]
                         for member in contest['problems'] if ('problems', member['problemId'], role) in targets},
                        check_pages=args.check_pages, render_scales=render_scales)
                    equivalence_pages += proof['pages_checked']
                    equivalence_links += proof['links_checked']
                    used_packet_reviews.add((cid, role, digest))
                    collect_pdf_diagnostics(pdf_diagnostics, 'contests', cid, role,
                        material.get('original_pdf') or pdf, 'verify_packet_equivalence')
                sources = [source for source in shared_sources[cid, None, role]
                           if archives.get(source.get('archiveId'), {}).get('sha256') == digest]
                if not sources:
                    raise ValueError(f'Original coverage source is absent from the catalog for {cid} {role}.')
                original_order = original_packet_order(contest['problems'], manifest['problems'], role,
                    digest, equivalence=equivalence,
                    source_review=coverage_review(sources[0], role, coverage, archives))
                if original_order != material['original_order']:
                    raise ValueError(f'Original problem order differs from its evidence for {cid} {role}.')
                original_coverage = original_packet_coverage(contest['problems'], role, sources[0], original_order,
                                                            coverage, archives)
                if material.get('original_coverage') != original_coverage:
                    raise ValueError(f'Original problem coverage differs from its evidence for {cid} {role}.')
                if original_coverage['status'] == 'partial' or original_coverage.get('additional_problem_ids'):
                    if (pdf and pdf['kind'] == 'archived') or not material.get('original_pdf'):
                        raise ValueError(f'A partial or broader original is presented as a complete contest PDF for {cid} {role}.')
                    slot = output / 'pdf/contests' / cid / (role + '.pdf')
                    if not pdf and (slot.exists() or slot.is_symlink()):
                        raise ValueError(f'A partial contest PDF slot is still present for {cid} {role}.')
                if pdf and pdf['kind'] == 'archived':
                    if pdf['sha256'] != original_order['source_sha256']:
                        raise ValueError(f'Original packet source changed for {cid} {role}.')
                    expected_order = original_order['status']
                    expected_coverage = original_coverage['status']
                elif original_order['status'] == 'different' and not material.get('original_pdf'):
                    raise ValueError(f'Reordered contest packet lost its original PDF for {cid} {role}.')
            if expected_order is None or material.get('order_status') != expected_order:
                raise ValueError(f'Contest PDF order status differs for {cid} {role}.')
            packet_order[expected_order] += 1
            if expected_coverage is None or material.get('coverage_status') != expected_coverage:
                raise ValueError(f'Contest PDF coverage status differs for {cid} {role}.')
            packet_coverage[expected_coverage] += 1
            original = material.get('original_pdf')
            if original:
                source = original['source']
                check_source(source)
                if (original['kind'] != 'archived' or source not in expected_sources
                        or source['source_sha256'] != original['sha256']
                        or original['sha256'] != material['original_order']['source_sha256']):
                    raise ValueError(f'Preserved contest original has invalid provenance for {cid} {role}.')
                original_target = check_pdf_slot(output, args.archive, 'originals/contests', cid, role, original, pdf_info)
                if original_target != (args.archive / original['sha256']).resolve():
                    raise ValueError(f'Preserved original does not point to its archive for {cid} {role}.')
                targets['originals/contests', cid, role] = original_target
                collect_pdf_diagnostics(pdf_diagnostics, 'originals/contests', cid, role, original, 'verify_original')
                originals += 1
            if not pdf or pdf['kind'] != 'compiled':
                continue
            needs_navigation = any(
                (((manifest['problems'][member['problemId']]['materials'][role]['pdf'] or {})
                  .get('source') or {}).get('locator') or {}).get('navigation')
                for member in contest['problems'])
            if needs_navigation and pdf.get('navigation_copy_version') != NAVIGATION_COPY_VERSION:
                raise ValueError(f'Compiled packet navigation copy version differs for {cid} {role}.')
            offset = 0
            with fitz.open(targets['contests', cid, role]) as packet:
                for member in contest['problems']:
                    path = targets['problems', member['problemId'], role]
                    source = manifest['problems'][member['problemId']]['materials'][role]['pdf'].get('source') or {}
                    navigation_policy = (source.get('locator') or {}).get('navigation')
                    navigation_reviewed = equivalence or (source.get('locator') or {}).get('navigation')
                    if args.check_pages or navigation_reviewed:
                        with fitz.open(path) as task:
                            if offset + task.page_count > packet.page_count:
                                raise ValueError(f'Compiled packet is too short for {cid} {role}.')
                            for index, page in enumerate(task):
                                if args.check_pages and not same_page(packet[offset + index], page, render_scales=render_scales):
                                    raise ValueError(f'Compiled packet page content differs for {cid} {role}, '
                                                     f'problem {member["problemId"]}, page {index + 1}.')
                                if navigation_reviewed and not same_navigation(
                                        page_navigation(page, offset=offset, appearance=bool(navigation_policy), policy=navigation_policy),
                                        page_navigation(packet[offset + index], appearance=bool(navigation_policy), policy=navigation_policy)):
                                    raise ValueError(f'Compiled packet navigation differs for {cid} {role}.')
                                if navigation_policy == PRESENTATION_NAVIGATION:
                                    from corpus.presentation_corpus_navigation import same_presentation_state
                                    if not same_presentation_state(page, packet[offset + index]):
                                        raise ValueError(f'Compiled presentation widgets or transitions differ for {cid} {role}.')
                                packet_pages += bool(args.check_pages)
                                if getattr(args, 'progress', False) and packet_pages % 1000 == 0:
                                    print(f'Compiled pages compared: {packet_pages}; packets finished: {packets}.',
                                          file=sys.stderr, flush=True)
                    offset += pdf_info[path]
                if offset != packet.page_count:
                    raise ValueError(f'Compiled packet has an incorrect page count for {cid} {role}.')
            collect_pdf_diagnostics(pdf_diagnostics, 'contests', cid, role, pdf, 'verify_packet')
            packets += 1
    if used_packet_reviews != set(packet_reviews):
        raise ValueError('A packet equivalence review no longer identifies the selected original.')
    return {**({'retained_editorial_versions': retained_version_count} if retained_version_count else {}),
            'problems': len(problems), 'contests': len(contests), 'pdf_slots': len(targets),
            'unique_pdf_files': len(pdf_info), 'unique_markdown_images': len(assets),
            'compiled_packets': packets, 'source_receipts': dict(html_receipts),
            'compiled_pages_checked': packet_pages, 'preserved_contest_originals': originals,
            'contest_pdf_order': dict(packet_order),
            'contest_pdf_coverage': dict(packet_coverage), 'excluded_problem_source_bindings': excluded_edges,
            'source_coverage_reviews': len(coverage),
            'packet_equivalence_reviews': len(packet_reviews),
            'packet_equivalence_pages_checked': equivalence_pages,
            'packet_equivalence_links_checked': equivalence_links,
            'reviewed_navigation_excerpts': navigation_excerpts,
            'reviewed_navigation_links': navigation_links,
            'published_pdf_navigation_links': published_links,
            'published_pdf_presentation_widgets': published_presentation['widgets'],
            'published_pdf_named_viewer_actions': published_presentation['named_viewer_actions'],
            'published_pdf_page_transitions': published_presentation['page_transitions'],
            'reviewed_pdf_transcriptions': transcription_count,
            'converted_pdf_sections': conversion_count,
            'full_page_comparison_scales': dict(render_scales),
            'page_content_checked': bool(args.check_pages), 'archive_member_pdfs_checked': archive_member_count,
            'pdf_diagnostics': pdf_diagnostics, 'counts': dict(counts)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--archive', type=Path, default=LOCAL_ROOT)
    parser.add_argument('--selections', type=Path, default=DEFAULT_SELECTIONS)
    parser.add_argument('--coverage-reviews', type=Path, default=DEFAULT_COVERAGE_REVIEWS)
    parser.add_argument('--packet-reviews', type=Path, default=DEFAULT_PACKET_REVIEWS)
    parser.add_argument('--transcriptions', type=Path, default=DEFAULT_TRANSCRIPTIONS)
    parser.add_argument('--native-resources', type=Path, default=DEFAULT_NATIVE_RESOURCES)
    parser.add_argument('--repository-editorials', type=Path, default=DEFAULT_REPOSITORY_EDITORIALS)
    parser.add_argument('--published-pdfs', type=Path, default=DEFAULT_PUBLISHED_PDFS)
    parser.add_argument('--editorial-versions', type=Path, default=DEFAULT_EDITORIAL_VERSIONS)
    parser.add_argument('--check-pages', action='store_true', help='Compare excerpts, compiled packets and reviewed original packet pages, including graphics.')
    parser.add_argument('--progress', action='store_true', help='Write page comparison progress to stderr.')
    args = parser.parse_args()
    fitz.TOOLS.mupdf_display_errors(False)
    fitz.TOOLS.mupdf_display_warnings(False)
    fitz.TOOLS.mupdf_warnings(reset=True)
    result = check_corpus(args)
    messages = fitz.TOOLS.mupdf_warnings(reset=True)
    if messages:
        result['pdf_reader_messages'] = messages.splitlines()
    print(json.dumps(result, ensure_ascii=False, indent=4))


if __name__ == '__main__':
    main()
