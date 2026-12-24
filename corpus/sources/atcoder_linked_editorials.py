"""Bind an original task's explicit pointer and its complete separately credited solution."""

import copy
from io import BytesIO
import json
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import fitz
from PIL import Image

from corpus.sources.atcoder_corpus_editorials import retained, json_record, CONFIG_SHA
from corpus.sources.atcoder_linked_profiles import PROFILES
from corpus.sources.classic_bzoj_corpus_statements import digest, signature
from corpus.export_problem_corpus import write_file
from corpus.sources.native_inline_links import verify as verify_links
from corpus.sources.native_unicode_code import verify as verify_code
from corpus.sources.qoj_corpus_statements import CSS, literal_markdown

FORMAT = 'atcoder-linked-editorial-html-v1'
FAMILY = 'atcoder-linked-native-editorial-html'


def selected(output, source, problem, memberships, contests):
    profile = copy.deepcopy(PROFILES.get(problem['id']))
    if (not profile or source != profile['source'] or source.get('binding_format') != FORMAT
            or source.get('role') != 'editorial' or source.get('kind') is not None
            or source.get('language') != 'ja' or source['judge_url'] != problem['link'].get('atcoder')
            or source['contest_id'] not in {m['contest_id'] for m in memberships}
            or source['contest_id'] not in contests
            or problem['id'] not in {m['problemId'] for m in contests[source['contest_id']]['problems']}):
        raise ValueError('The linked editorial needs its exact original task, source parts and equivalence review.')
    if [p['role'] for p in source['parts']] != ['original-linked-pointer', 'linked-complete-editorial']:
        raise ValueError('The original pointer and complete linked solution cannot be substituted or reordered.')
    original_task = source['original_task']
    original = retained(output, original_task['snapshot'])
    statement = json_record(output, original_task['receipt'])
    if (original_task['url'] != source['judge_url'] or statement.get('judge_url') != source['judge_url']
            or statement.get('html_sha256') != digest(original) or statement.get('language') != 'ja'
            or statement.get('contest_id') != source['contest_id']):
        raise ValueError('The already reviewed original task statement was changed or replaced by the linked task.')
    diagram = retained(output, original_task['diagram'])
    expected_image = '../' + original_task['original_asset_path']
    if not any(a['path'] == expected_image and a['sha256'] == digest(diagram) for a in statement['assets']):
        raise ValueError('The original task diagram no longer matches its native statement receipt.')
    task = source['linked_task']
    linked_task = retained(output, task['snapshot'])
    linked_response = json_record(output, task['response'])
    if (linked_response.get('url') != task['url'] or linked_response.get('retrieved_url') != task['url']
            or linked_response.get('status') != 200 or linked_response.get('sha256') != digest(linked_task)):
        raise ValueError('The separately identified linked task response changed.')
    equivalence = json_record(output, source['equivalence_review'])
    if (equivalence.get('problem_id') != problem['id']
            or equivalence['original_statement']['sha256'] != digest(original)
            or equivalence['linked_task_response']['sha256'] != digest(linked_task)
            or equivalence.get('native_sample_check', [{}])[0].get('component_count_minus_one') != 2
            or not equivalence.get('independent_equivalence_review')):
        raise ValueError('The original/linked task versions lack their explicit independent equivalence binding.')
    runtime = {name: retained(output, record) for name, record in source['runtime_files'].items()}
    if digest(runtime[CONFIG_SHA + '.config.js']) != CONFIG_SHA:
        raise ValueError('The original publisher runtime configuration changed.')
    math_body = retained(output, source['native_lowered'])
    math_proof = json_record(output, source['native_math_proof'])
    if (math_proof.get('status') != 'passed' or math_proof.get('native_parser_errors') != []
            or math_proof.get('publisher_KaTeX_version') != '0.12.0'
            or math_proof.get('publisher_configuration_sha256') != CONFIG_SHA
            or math_proof.get('native_lowered_HTML_sha256') != digest(math_body)):
        raise ValueError('The linked solution does not retain the exact publisher MathML and original TeX.')
    envelope = BeautifulSoup('<article class="atcoder-linked-original-editorials"></article>', 'html5lib')
    native, rendered = copy.deepcopy(envelope.article), copy.deepcopy(envelope.article)
    bodies, authors, contexts = [], [], []
    for index, part in enumerate(source['parts']):
        body = retained(output, part['snapshot'])
        capture = json_record(output, part['response'])
        if (capture.get('status') != 200 or capture.get('requested_url', capture.get('url')) != part['url']
                or capture.get('retrieved_url') != part['url'] or capture.get('sha256') != digest(body)
                or capture.get('bytes') != len(body)):
            raise ValueError('An original or linked article response changed its native URL or bytes.')
        soup = BeautifulSoup(body, 'html5lib')
        headings = [h for h in soup.select('#main-container h2') if h.select_one('a[href*="/tasks/"]')]
        if len(headings) != 1 or digest(str(headings[0])) != part['heading_HTML_sha256']:
            raise ValueError('An original source task/author heading is missing or ambiguous.')
        heading = headings[0]
        articles = [n for n in heading.parent.find_all('div', recursive=False) if n.get('class') != ['clearfix']]
        author = heading.select_one('a.username[href]')
        task_anchor = heading.select_one('a[href*="/tasks/"]')
        if (len(articles) != 1 or digest(str(articles[0])) != part['article_HTML_sha256']
                or urljoin(part['url'], task_anchor['href']) != part['task_url']
                or task_anchor.get_text(' ', strip=True) != part['native_task_heading']
                or not author or author.get_text(' ', strip=True) != part['native_author']
                or urljoin(part['url'], author['href']) != part['native_author_url']):
            raise ValueError('A complete native article, task heading or author attribution differs.')
        content = articles[0]
        configs = [str(n.string) for n in soup.select('script') if n.string and 'katexOptions' in n.string]
        if len(configs) != 1 or digest(configs[0]) != CONFIG_SHA:
            raise ValueError('The native source declares a different publisher math configuration.')
        if index == 0:
            links = {urljoin(part['url'], a['href']) for a in content.select('a[href]')}
            if (part['task_url'] != source['judge_url'] or part['url'] != source['url']
                    or links != {source['parts'][1]['url'], task['url']}):
                raise ValueError('The original task does not explicitly link this exact complete editorial and task.')
        elif (part['task_url'] != task['url']
                or math_proof['linked_editorial_response']['sha256'] != digest(body)
                or math_proof['original_article_HTML_sha256'] != digest(str(content))):
            raise ValueError('The complete linked solution belongs to a different task or source version.')
        actual_badges = [{'attributes': dict(image.attrs), 'url': urljoin(part['url'], image['src'])}
                         for image in heading.select('img')]
        if actual_badges != [{k: record[k] for k in ('attributes', 'url')} for record in part['excluded_header_images']]:
            raise ValueError('An outside-article original author badge is unreviewed.')
        for record in part['excluded_header_images']:
            image_bytes = retained(output, record['resource'])
            capture_image = record['capture']
            with Image.open(BytesIO(image_bytes)) as image:
                if (image.mode != capture_image['native_mode'] or image.format != capture_image['format']
                        or list(image.size) != [capture_image['width'], capture_image['height']]
                        or digest(image.convert('RGBA').tobytes()) != capture_image['RGBA_sample_sha256']):
                    raise ValueError('An original author badge changed pixels, dimensions or alpha samples.')
        header = copy.deepcopy(heading)
        for node in header.select('img,a.btn[href]'):
            node.decompose()
        lowered = BeautifulSoup(math_body, 'html5lib').body.find(recursive=False) if index else copy.deepcopy(content)
        if index:
            if [p.get_text() for p in content.select('pre')] != [p.get_text() for p in lowered.select('pre')]:
                raise ValueError('The original linked code/comments/whitespace changed during native lowering.')
            for math, formula in zip(lowered.select('math'), math_proof['formulas'], strict=True):
                reference = BeautifulSoup(formula['original_native_MathML'], 'html5lib').select_one('math')
                if (signature(math) != signature(reference) or math.annotation.get_text() != formula['tex']
                        or digest(formula['original_native_MathML']) != formula['native_MathML_sha256']
                        or digest(formula['original_native_KaTeX_HTML']) != formula['native_KaTeX_HTML_sha256']):
                    raise ValueError('The linked native semantic MathML nodes/attributes or original TeX changed.')
        for target, article in ((native, content), (rendered, lowered)):
            new_header, new_content = copy.deepcopy(header), copy.deepcopy(article)
            for section in (new_header, new_content):
                for anchor in section.select('a[href]'):
                    anchor['href'] = urljoin(part['url'], anchor['href'])
            target.append(new_header)
            target.append(new_content)
        bodies.append(body)
        authors.append({'url': part['url'], 'task_url': part['task_url'],
                        'author': part['native_author'], 'author_url': part['native_author_url']})
        contexts.append({'role': part['role'], 'url': part['url'],
                         'excluded_header_images_retained': copy.deepcopy(part['excluded_header_images'])})
    for part in (native, rendered):
        text = part.get_text()
        part.smooth()
        if text != part.get_text() or part.select('img,svg,script,style,ol,details,msqrt,munder,munderover,mover,mroot,picture,canvas,iframe,object,embed,video,audio,form'):
            raise ValueError('A source body resource, text node or implicit operator needs a separate profile.')
    markdown, lowered_html = literal_markdown([native]), literal_markdown([rendered])
    parsed = BeautifulSoup(lowered_html, 'html5lib').select_one('.qoj-native-source')
    audit = copy.deepcopy(parsed)
    for annotation in audit.select('annotation,annotation-xml'):
        annotation.decompose()
    visible = audit.get_text()
    dom_sha = digest(json.dumps([signature(native)], ensure_ascii=False))
    if (digest(markdown) != profile['markdown_sha256'] or digest(lowered_html) != profile['lowered_HTML_sha256']
            or digest(visible) != profile['visible_text_sha256'] or dom_sha != profile['native_DOM_sha256']
            or len(math_proof['formulas']) != profile['native_formulas']):
        raise ValueError('The complete original/linked source prose, math, code or source order differs.')
    binding = {'version': 1, 'archive_format': FORMAT, 'catalog_problem_id': problem['id'],
        'contest_id': source['contest_id'], 'canonical_judge_url': source['judge_url'],
        'native_DOM_sha256': dom_sha, 'source_sha256': digest(bodies[0]),
        'native_formulas': [{'tex': f['tex'], 'display': f['display'], 'MathML_sha256': f['native_MathML_sha256']}
                            for f in math_proof['formulas']],
        'retained_source': copy.deepcopy(source), 'separately_attributed_original_parts': authors,
        'original_and_linked_tasks_remain_distinct_versions': True,
        'source_kind_not_inferred_from_hosting': True}
    detail = {'url': source['url'], 'language': 'ja', 'material_id': None, 'archive_id': None,
        'source_sha256': digest(bodies[0]), 'method': 'html', 'scope': 'problem',
        'contest_id': source['contest_id'], 'editorial_kind': None, 'judge_url': source['judge_url'],
        'source_family': FAMILY, 'publication_binding': binding,
        'locator': {'selector': 'original Fiber pointer h2/article followed by explicitly linked complete native h2/article',
                    'original_task_url': source['judge_url'], 'linked_task_url': task['url']},
        'source_context': contexts,
        'source_parts': [{'url': p['url'], 'sha256': digest(body), 'path': p['snapshot']['path']}
                         for p, body in zip(source['parts'], bodies, strict=True)]}
    return {'body': bodies[0], 'linked_original_body': bodies[1], 'markdown': markdown,
        'lowered_html': lowered_html, 'native_parts': [parsed], 'visible_text': visible,
        'assets': [], 'asset_bytes': {}, 'attachment_bytes': {}, 'binding': binding, 'source': detail,
        'code_projection': audit, 'code_grid': json_record(output, source['code_grid']),
        'link_geometry': json_record(output, source['link_geometry'])}


def verify_pdf(document, selection):
    proof = verify_links(document, selection, selection['link_geometry'])
    proof.update(verify_code(document, selection, selection['code_grid']))
    return proof


def validate_review(output, source, problem, memberships, contests):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if not prefix.with_suffix('.json').is_file():
        return None
    selection = selected(output, source, problem, memberships, contests)
    review = json.loads(prefix.with_suffix('.json').read_text())
    profile = PROFILES[problem['id']]
    if (review.get('binding') != source or review.get('source_family') != FAMILY
            or review.get('converter_version') != 1 or review.get('render_version') != 1
            or review.get('renderer_CSS_sha256') != digest(CSS) or review.get('kind') is not None
            or review.get('assets') != [] or review.get('issues') != []
            or review.get('visual_review') != profile['rendering_witness']):
        raise ValueError('The separately attributed linked source receipt or native witness changed.')
    parts = {ext: prefix.with_suffix('.' + ext).read_bytes() for ext in ('html', 'linked.html', 'md', 'pdf')}
    if (any(digest(body) != review.get(ext + '_sha256') for ext, body in parts.items())
            or parts['html'] != selection['body'] or parts['linked.html'] != selection['linked_original_body']
            or parts['md'].decode() != selection['markdown'] or digest(parts['pdf']) != profile['PDF_sha256']):
        raise ValueError('An original raw source part, complete linked Markdown or exact retained PDF changed.')
    from corpus.sources.repository_corpus_editorials import pandoc
    expected = BeautifulSoup(selection['markdown'], 'html5lib').select_one('.qoj-native-source')
    actual = BeautifulSoup(pandoc(selection['markdown'], 'html'), 'html5lib').select_one('.qoj-native-source')
    if not actual or signature(actual) != signature(expected):
        raise ValueError('GFM changed original source order, Japanese comments, TeX or literal whitespace.')
    with fitz.open(stream=parts['pdf']) as document:
        verify_pdf(document, selection)
    return {'source': selection['source'], 'markdown': selection['markdown'], 'pdf': parts['pdf'], 'review': review}


def import_editorial(output, source, problem, memberships, contests, *, retained_renderings):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if prefix.with_suffix('.json').exists() or (output / 'inputs/html' / problem['id'] / 'editorial.json').exists():
        raise ValueError('An editorial receipt already exists; reconcile before importing another source.')
    if retained_renderings is None:
        raise ValueError('Use the already successful reviewed linked rendering; do not print it again.')
    selection = selected(output, source, problem, memberships, contests)
    profile = PROFILES[problem['id']]
    report_body = (retained_renderings / 'report.json').read_bytes()
    row = json.loads(report_body)
    pdf = (retained_renderings / 'editorial.pdf').read_bytes()
    visual = json_record(output, source['visual_review'])
    if (row.get('status') != 'passed' or row.get('source_sha256') != digest(selection['body'])
            or row.get('linked_source_sha256') != digest(selection['linked_original_body'])
            or row.get('PDF_sha256') != digest(pdf) or digest(pdf) != profile['PDF_sha256']
            or row.get('witness') != profile['rendering_witness']
            or (retained_renderings / 'editorial.md').read_text() != selection['markdown']
            or (retained_renderings / 'editorial.lowered.html').read_text() != selection['lowered_html']
            or visual.get('status') != 'passed' or visual.get('PDF_sha256') != digest(pdf)
            or visual.get('actual_PDF_visually_reviewed') is not True):
        raise ValueError('The exact reviewed original/linked sources, MathML or existing PDF differ.')
    with fitz.open(stream=pdf) as document:
        proof = verify_pdf(document, selection)
    parts = {'html': selection['body'], 'linked.html': selection['linked_original_body'],
             'md': selection['markdown'].encode(), 'pdf': pdf}
    review = {'binding': copy.deepcopy(source), 'source_family': FAMILY, 'converter_version': 1,
        'render_version': 1, 'renderer_CSS_sha256': digest(CSS), 'kind': None,
        'assets': [], 'issues': [], 'visual_review': row['witness'], 'native_PDF_proof': proof,
        'adopted_identical_rendering': {'report_sha256': digest(report_body), 'PDF_sha256': digest(pdf),
            'identical_previously_rendered_original_and_linked_source_DOM': True},
        **{ext + '_sha256': digest(body) for ext, body in parts.items()}}
    for extension, body in parts.items():
        write_file(prefix.with_suffix('.' + extension), body)
    write_file(prefix.with_suffix('.json'), (json.dumps(review, ensure_ascii=False, indent=4) + '\n').encode())
    validate_review(output, source, problem, memberships, contests)
    return {'status': 'checked', 'adopted_identical_previously_completed_rendering': True,
            'PDF_sha256': digest(pdf), **proof}
