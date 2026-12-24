"""Bind complete native AtCoder editorials, publisher MathML and retained originals."""

from collections import Counter
import copy
from io import BytesIO
import json
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, NavigableString
import fitz
from PIL import Image

from corpus.sources.atcoder_editorial_profiles import PROFILES
from corpus.sources.classic_bzoj_corpus_statements import digest, input_path, signature
from corpus.export_problem_corpus import write_file
from corpus.sources.native_inline_links import verify as verify_links
from corpus.sources.qoj_corpus_statements import CSS, literal_markdown

FORMAT = 'atcoder-native-editorial-html-v1'
FAMILY = 'atcoder-native-editorial-html'
CONFIG_SHA = 'ba3cb721a618ae85eb10d89256050e2cbe47f717c5bcde7428721588e1caf0ec'


def retained(output, record):
    body = input_path(output, record['path']).read_bytes()
    if digest(body) != record['sha256']:
        raise ValueError('A retained native AtCoder source, resource or review changed.')
    return body


def json_record(output, record):
    return json.loads(retained(output, record))


def visible_projection(root, profile):
    radicals, sums = [], []

    def text(node):
        if isinstance(node, Comment):
            return ''
        if isinstance(node, NavigableString):
            return str(node)
        if node.name in ('annotation', 'annotation-xml', 'script', 'style'):
            return ''
        if node.name == 'msqrt':
            key = digest(json.dumps(signature(node), ensure_ascii=False))
            if key not in profile['native_sqrt_nodes']:
                raise ValueError('An implicit radical needs its exact native MathML source profile.')
            radicals.append(key)
            return '√' + ''.join(text(c) for c in node.children)
        if node.name == 'munderover':
            key = digest(json.dumps(signature(node), ensure_ascii=False))
            parts = node.find_all(recursive=False)
            if key not in profile['native_munderover_nodes'] or len(parts) != 3:
                raise ValueError('A display summation needs its exact native MathML source profile.')
            sums.append(key)
            # Audit paint order only; the semantic base/under/over tree stays intact.
            return text(parts[2]) + text(parts[0]) + text(parts[1])
        prefix = ''
        if node.name == 'li' and node.parent.name == 'ol':
            if node.attrs or node.parent.attrs:
                raise ValueError('Native list attributes require a separate marker profile.')
            prefix = str(node.parent.find_all('li', recursive=False).index(node) + 1) + '.'
        return prefix + ''.join(text(c) for c in node.children)

    result = text(root)
    if (Counter(radicals) != Counter(profile['native_sqrt_nodes'])
            or Counter(sums) != Counter(profile['native_munderover_nodes'])):
        raise ValueError('A reviewed native radical or summation is missing.')
    return result


def selected(output, source, problem, memberships, contests):
    profile = copy.deepcopy(PROFILES.get(problem['id']))
    if (not profile or source != profile['source'] or source.get('binding_format') != FORMAT
            or source['role'] != 'editorial' or source['language'] != 'ja'
            or source['judge_url'] != problem['link'].get('atcoder')
            or source['contest_id'] not in {m['contest_id'] for m in memberships}
            or source['contest_id'] not in contests
            or problem['id'] not in {m['problemId'] for m in contests[source['contest_id']]['problems']}):
        raise ValueError('The native editorial needs its exact reviewed task, contest, role and source version.')
    body = retained(output, source['snapshot'])
    response = json_record(output, source['response'])
    if (response.get('problem_id') != problem['id'] or response.get('status') != 200
            or response.get('requested_url') != source['url'] or response.get('retrieved_url') != source['url']
            or response.get('task_url') != source['judge_url'] or response.get('sha256') != digest(body)
            or response.get('bytes') != len(body)):
        raise ValueError('The original AtCoder response does not bind this exact catalog task and page.')
    soup = BeautifulSoup(body, 'html5lib')
    headings = [h for h in soup.select('#main-container h2') if h.select_one('a[href*="/tasks/"]')]
    if len(headings) != 1 or digest(str(headings[0])) != profile['heading_HTML_sha256']:
        raise ValueError('The native task/editorial heading changed or is ambiguous.')
    heading = headings[0]
    task, author = heading.select_one('a[href*="/tasks/"]'), heading.select_one('a.username[href]')
    if (not author or urljoin(source['url'], task['href']) != source['judge_url']
            or task.get_text(' ', strip=True) != profile['task_heading']
            or author.get_text(' ', strip=True) != profile['author']
            or urljoin(source['url'], author['href']) != profile['author_url']):
        raise ValueError('The original task or author attribution differs.')
    articles = [n for n in heading.parent.find_all('div', recursive=False) if n.get('class') != ['clearfix']]
    if len(articles) != 1 or str(articles[0]).encode() != retained(output, source['article']):
        raise ValueError('The complete native editorial article range differs.')
    content = articles[0]
    if content.select('img,svg,picture,canvas,iframe,object,embed,video,audio,script,style,form'):
        raise ValueError('A native content image, vector or active resource needs its own asset-aware profile.')
    role = json_record(output, source['content_review'])
    if (role.get('problem_id') != problem['id'] or role.get('source_role') != 'algorithm-editorial'
            or not role.get('reviewed_entire_original_article') or role.get('source_sha256') != digest(body)
            or role.get('native_article_text_sha256') != digest(content.get_text())):
        raise ValueError('Input clarifications or linked-only pages are not complete native editorials.')
    common = source['common']
    runtime = {name: retained(output, r) for name, r in common['files'].items()}
    if digest(runtime[CONFIG_SHA + '.config.js']) != CONFIG_SHA:
        raise ValueError('The original publisher math configuration changed.')
    visual = json_record(output, common['visual_review'])
    if visual.get('status') != 'passed' or visual.get('actual_PDFs_visually_reviewed') != 53:
        raise ValueError('The completed native PDF visual review differs.')
    print_body = retained(output, common['print_template'])
    print_response = json_record(output, common['print_response'])
    if print_response.get('sha256') != digest(print_body) or print_response.get('native_PDF') is not False:
        raise ValueError('The original publisher HTML print behavior was not retained.')
    actual_badges = [{'literal_src': image.get('src'),
        'resolved_url': urljoin(source['url'], image.get('src', '')), 'attributes': dict(image.attrs)}
        for image in heading.select('img')]
    if actual_badges != [{k: r[k] for k in ('literal_src', 'resolved_url', 'attributes')}
                         for r in source['excluded_header_images']]:
        raise ValueError('An original outside-article author image is unreviewed.')
    for record in source['excluded_header_images']:
        raw = retained(output, record['resource'])
        capture = record['capture']
        with Image.open(BytesIO(raw)) as image:
            if (image.format != capture['format'] or image.mode != capture['native_mode']
                    or list(image.size) != [capture['width'], capture['height']]
                    or digest(image.convert('RGBA').tobytes()) != capture['RGBA_sample_sha256']):
                raise ValueError('An original author badge changed dimensions, mode or alpha/RGBA samples.')
    header = copy.deepcopy(heading)
    for node in header.select('img,a.btn[href]'):
        node.decompose()
    lowered_body = retained(output, source['native_lowered'])
    lowered = BeautifulSoup(lowered_body, 'html5lib').body.find(recursive=False)
    proof = json_record(output, source['native_math_proof'])
    projection = json_record(output, source['text_projection'])
    if (proof.get('problem_id') != problem['id'] or proof.get('source_sha256') != digest(body)
            or proof.get('publisher_KaTeX_version') != '0.12.0'
            or proof.get('publisher_configuration_sha256') != CONFIG_SHA
            or proof.get('native_parser_errors') != []
            or proof.get('lowered_HTML_sha256') != digest(lowered_body)
            or projection.get('original_source_sha256') != digest(body)
            or projection.get('native_lowered_HTML_sha256') != digest(lowered_body)
            or [len(n.find_all('li', recursive=False)) for n in lowered.select('ol')] != projection['native_OL_shapes']
            or [n.summary.get_text() if n.summary else None for n in lowered.select('details')] != projection['native_details_summary_texts']):
        raise ValueError('The exact publisher MathML, original TeX or native structure binding changed.')
    for math, formula in zip(lowered.select('math'), proof['formulas'], strict=True):
        original = BeautifulSoup(formula['original_native_MathML'], 'html5lib').select_one('math')
        if (signature(math) != signature(original) or not math.annotation
                or math.annotation.get_text() != formula['tex']
                or digest(formula['original_native_MathML']) != formula['native_MathML_sha256']
                or digest(formula['original_native_KaTeX_HTML']) != formula['native_KaTeX_HTML_sha256']):
            raise ValueError('An original native MathML node, attribute or TeX annotation changed.')
    if [p.get_text() for p in content.select('pre')] != [p.get_text() for p in lowered.select('pre')]:
        raise ValueError('Native lowering changed code whitespace or text.')
    for details in lowered.select('details'):
        details['open'] = ''
    article = soup.new_tag('article', attrs={'class': 'atcoder-native-editorial'})
    article.append(copy.deepcopy(header))
    article.append(copy.deepcopy(content))
    rendered = soup.new_tag('article', attrs={'class': 'atcoder-native-editorial'})
    rendered.append(copy.deepcopy(header))
    rendered.append(copy.deepcopy(lowered))
    for part in (article, rendered):
        for link in part.select('a[href]'):
            link['href'] = urljoin(source['url'], link['href'])
        before = part.get_text()
        part.smooth()
        if before != part.get_text():
            raise ValueError('Native literal text changed while joining adjacent text nodes.')
    markdown, lowered_html = literal_markdown([article]), literal_markdown([rendered])
    parsed = BeautifulSoup(lowered_html, 'html5lib').select_one('.qoj-native-source')
    visible = visible_projection(parsed, projection)
    dom_sha = digest(json.dumps([signature(article)], ensure_ascii=False))
    if (digest(markdown) != profile['markdown_sha256'] or digest(lowered_html) != profile['lowered_HTML_sha256']
            or digest(visible) != profile['visible_text_sha256'] or dom_sha != profile['native_DOM_sha256']
            or len(proof['formulas']) != profile['native_formulas']):
        raise ValueError('Native prose, code, formula, source attributes or source selection changed.')
    code = copy.deepcopy(parsed)
    for annotation in code.select('annotation,annotation-xml'):
        annotation.decompose()
    if article.select('pre') and code.select('msqrt,munderover,ol'):
        raise ValueError('Code grid positions need a separate source paint-order profile.')
    binding = {'version': 1, 'archive_format': FORMAT, 'catalog_problem_id': problem['id'],
        'contest_id': source['contest_id'], 'canonical_judge_url': source['judge_url'],
        'native_DOM_sha256': dom_sha, 'source_sha256': digest(body),
        'native_formulas': [{'tex': f['tex'], 'display': f['display'], 'MathML_sha256': f['native_MathML_sha256']}
                            for f in proof['formulas']],
        'retained_source': copy.deepcopy(source), 'original_language': 'ja',
        'publisher_runtime_version': '0.12.0', 'publisher_configuration_sha256': CONFIG_SHA,
        'native_author_credit': profile['author'], 'native_author_url': profile['author_url'],
        'source_kind_not_inferred_from_hosting': True}
    detail = {'url': source['url'], 'language': 'ja', 'material_id': None, 'archive_id': None,
        'source_sha256': digest(body), 'method': 'html', 'scope': 'problem',
        'contest_id': source['contest_id'], 'editorial_kind': source['kind'], 'judge_url': source['judge_url'],
        'source_family': FAMILY, 'publication_binding': binding,
        'locator': {'task_url': source['judge_url'], 'author_url': profile['author_url'],
                    'selector': 'native task h2 and complete direct article div, excluding posted/update UI'},
        'native_author_credit': profile['author'], 'source_context': {
            'excluded_header_images_retained': copy.deepcopy(source['excluded_header_images']),
            'original_proof_disclosures_expanded_only_for_print': len(content.select('details'))}}
    return {'body': body, 'markdown': markdown, 'lowered_html': lowered_html, 'native_parts': [parsed],
        'visible_text': visible, 'assets': [], 'asset_bytes': {}, 'attachment_bytes': {},
        'binding': binding, 'source': detail, 'link_geometry': json_record(output, source['link_geometry']),
        'code_grid_projection_markdown': literal_markdown(code.find_all(recursive=False))}


def verify_pdf(document, selection):
    from corpus.sources.archived_usaco_editorials import verify_code_grid

    proof = verify_links(document, selection, selection['link_geometry'])
    proof.update(verify_code_grid(document, {**selection, 'markdown': selection['code_grid_projection_markdown']}))
    return proof


def validate_review(output, source, problem, memberships, contests):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if not prefix.with_suffix('.json').is_file():
        return None
    review = json.loads(prefix.with_suffix('.json').read_text())
    selection = selected(output, source, problem, memberships, contests)
    if (review.get('binding') != source or review.get('source_family') != FAMILY
            or review.get('converter_version') != 1 or review.get('render_version') != 1
            or review.get('renderer_CSS_sha256') != digest(CSS) or review.get('kind') != source['kind']
            or review.get('assets') != [] or review.get('issues') != []
            or review.get('visual_review') != PROFILES[problem['id']]['rendering_witness']):
        raise ValueError('The reviewed AtCoder editorial receipt or native rendering witness changed.')
    parts = {ext: prefix.with_suffix('.' + ext).read_bytes() for ext in ('html', 'md', 'pdf')}
    if any(digest(body) != review.get(ext + '_sha256') for ext, body in parts.items()):
        raise ValueError('Reviewed AtCoder source, Markdown or PDF bytes changed.')
    if (parts['html'] != selection['body'] or parts['md'].decode() != selection['markdown']
            or digest(parts['pdf']) != PROFILES[problem['id']]['PDF_sha256']):
        raise ValueError('The complete original AtCoder editorial or its retained PDF changed.')
    from corpus.sources.repository_corpus_editorials import pandoc
    actual = BeautifulSoup(pandoc(selection['markdown'], 'html'), 'html5lib').select_one('.qoj-native-source')
    expected = BeautifulSoup(selection['markdown'], 'html5lib').select_one('.qoj-native-source')
    if not actual or signature(actual) != signature(expected):
        raise ValueError('GFM parsing changed the native AtCoder HTML, TeX, attributes or code whitespace.')
    with fitz.open(stream=parts['pdf']) as document:
        verify_pdf(document, selection)
    return {'source': selection['source'], 'markdown': selection['markdown'], 'pdf': parts['pdf'], 'review': review}


def import_editorial(output, source, problem, memberships, contests, *, retained_renderings):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if prefix.with_suffix('.json').exists() or (output / 'inputs/html' / problem['id'] / 'editorial.json').exists():
        raise ValueError('An editorial receipt already exists; reconcile before importing another source.')
    if retained_renderings is None:
        raise ValueError('Native AtCoder imports require their completed reviewed renderings; do not reprint them.')
    selection = selected(output, source, problem, memberships, contests)
    report_body = (retained_renderings / 'report.json').read_bytes()
    report = json.loads(report_body)
    candidates = [r for r in report['completed'] if r['problem_id'] == problem['id']]
    if report.get('status') != 'passed' or len(candidates) != 1:
        raise ValueError('The completed native rendering has no unique successful witness.')
    row = candidates[0]
    pdf = (retained_renderings / (problem['id'] + '.pdf')).read_bytes()
    if (row['source_sha256'] != digest(selection['body']) or row['PDF_sha256'] != digest(pdf)
            or digest(pdf) != PROFILES[problem['id']]['PDF_sha256']
            or (retained_renderings / (problem['id'] + '.md')).read_text() != selection['markdown']
            or (retained_renderings / (problem['id'] + '.lowered.html')).read_text() != selection['lowered_html']
            or row['witness'] != PROFILES[problem['id']]['rendering_witness']):
        raise ValueError('The previously reviewed native source, MathML, Markdown or retained PDF differs.')
    with fitz.open(stream=pdf) as document:
        proof = verify_pdf(document, selection)
    parts = {'html': selection['body'], 'md': selection['markdown'].encode(), 'pdf': pdf}
    review = {'binding': copy.deepcopy(source), 'source_family': FAMILY, 'converter_version': 1,
        'render_version': 1, 'renderer_CSS_sha256': digest(CSS), 'kind': source['kind'],
        'assets': [], 'issues': [], 'visual_review': row['witness'], 'native_PDF_proof': proof,
        'adopted_identical_rendering': {'report_sha256': digest(report_body), 'PDF_sha256': digest(pdf),
            'identical_previously_rendered_source_DOM_and_Markdown': True},
        **{ext + '_sha256': digest(body) for ext, body in parts.items()}}
    for extension, body in parts.items():
        write_file(prefix.with_suffix('.' + extension), body)
    write_file(prefix.with_suffix('.json'), (json.dumps(review, ensure_ascii=False, indent=4) + '\n').encode())
    validate_review(output, source, problem, memberships, contests)
    return {'status': 'checked', 'adopted_identical_previously_completed_rendering': True,
            'PDF_sha256': digest(pdf), **proof}
