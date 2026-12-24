"""Preserve complete native discussion posts, including explicit partial-source issues."""

import copy
from io import BytesIO
import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, NavigableString
import fitz
from PIL import Image

from corpus.sources.classic_bzoj_corpus_statements import digest, input_path, signature
from corpus.export_problem_corpus import write_file
from corpus.sources.native_inline_links import verify as verify_links
from corpus.sources.native_math_frames import BOX_CSS, verify as verify_frames
from corpus.sources.native_unicode_code import verify as verify_code
from corpus.sources.qoj_corpus_statements import CONFIG_SHA256, CSS, literal_markdown, retrieved_url
from corpus.sources.qoj_discussion_profiles import PROFILES, RUNTIME_FILES

FORMAT = 'qoj-discussion-editorial-html-v1'
FAMILY = 'qoj-native-discussion-editorial-html'
RENDERER_CSS = CSS + BOX_CSS


def binding_sha(source):
    return digest(json.dumps(source, ensure_ascii=False, sort_keys=True))


def retained(output, record):
    body = input_path(output, record['path']).read_bytes()
    if digest(body) != record['sha256']:
        raise ValueError('A retained native discussion source, resource or review changed.')
    return body


def json_record(output, record):
    return json.loads(retained(output, record))


def paint_text(node):
    if isinstance(node, Comment):
        return ''
    if isinstance(node, NavigableString):
        return str(node)
    if node.name in ('annotation', 'annotation-xml', 'script', 'style'):
        return ''
    if node.name == 'msqrt':
        return '√' + ''.join(paint_text(c) for c in node.children)
    if node.name == 'mover':
        parts = node.find_all(recursive=False)
        if len(parts) != 2 or parts[1].name != 'mo' or parts[1].get_text(strip=True) != '¯':
            raise ValueError('A different native overscript needs its own paint-order profile.')
        return paint_text(parts[1]) + paint_text(parts[0])
    if node.name == 'munderover':
        parts = node.find_all(recursive=False)
        if len(parts) != 3:
            raise ValueError('Unexpected native under/over operator structure.')
        display = node.find_parent('math').get('display') == 'block'
        for ancestor in node.parents:
            if ancestor.has_attr('displaystyle'):
                display = ancestor['displaystyle'] == 'true'
                break
        # This is an audit projection only. Native semantic MathML is retained.
        return ''.join(paint_text(parts[i]) for i in ([2, 0, 1] if display else [0, 1, 2]))
    prefix = ''
    if node.name == 'li' and node.parent.name == 'ol':
        if node.attrs or node.parent.attrs:
            raise ValueError('Ordered list attributes need a separate native marker profile.')
        prefix = str(node.parent.find_all('li', recursive=False).index(node) + 1) + '.'
    return prefix + ''.join(paint_text(c) for c in node.children)


def selected(output, source, problem, memberships, contests):
    profile = PROFILES.get(problem['id'])
    if (not profile or binding_sha(source) != profile['binding_sha256']
            or source.get('binding_format') != FORMAT or source.get('problem_id') != problem['id']
            or source.get('role') != 'editorial' or source.get('kind') is not None
            or source.get('language') not in ('zh', 'ja', 'en')
            or source.get('catalog_title') != problem['title']
            or source['judge_url'] != problem['link'].get('qoj')
            or source['contest_id'] not in {m['contest_id'] for m in memberships}
            or source['contest_id'] not in contests
            or problem['id'] not in {p['problemId'] for p in contests[source['contest_id']]['problems']}):
        raise ValueError('The native discussion requires its exact reviewed task, contest, role and source version.')
    match = re.fullmatch(r'https://qoj\.ac/problem/(\d+)/discussion/(\d+)', source['url'])
    if not match or source['judge_url'] != 'https://qoj.ac/problem/' + match[1]:
        raise ValueError('The discussion and original task identities differ.')
    body, response = retained(output, source['snapshot']), json_record(output, source['response'])
    if (response.get('status') != 200 or response.get('problem_id') != problem['id']
            or response.get('canonical_url') != source['url'] or response.get('sha256') != digest(body)
            or response.get('bytes') != len(body)):
        raise ValueError('The retained native response is not the exact successful discussion capture.')
    retrieved_url(source['url'], response['retrieved_url'])
    soup = BeautifulSoup(body, 'html5lib')
    headings = [h for h in soup.select('h1') if h.get_text(' ', strip=True).startswith('Discussion #')]
    articles = soup.select('article.uoj-article')
    expected = source['native']
    if (len(headings) != 1 or len(articles) != 1
            or not headings[0].get_text(' ', strip=True).startswith('Discussion #' + match[2] + ' for Problem #' + match[1] + '.')
            or headings[0].get_text(' ', strip=True) != expected['problem_heading']):
        raise ValueError('The native problem/discussion heading or full original article range changed.')
    heading, article = headings[0], articles[0]
    metadata = heading.parent.find_next_sibling('div', class_='row')
    title = article.find_parent(class_='card').find(class_='card-header', recursive=False)
    if (metadata is None or title is None
            or metadata.get_text(' ', strip=True) != expected['metadata_text']
            or not expected['metadata_text'].startswith('Type: Editorial Status: ')
            or title.get_text(' ', strip=True) != expected['editorial_title']
            or digest(str(metadata)) != expected['metadata_HTML_sha256']
            or digest(str(title)) != expected['title_HTML_sha256']
            or digest(str(article)) != expected['article_HTML_sha256']):
        raise ValueError('The native source type, author/timestamps, title or original article changed.')
    configs = [str(n.string) for n in soup.select('script') if n.string and 'MathJax.Hub.Config' in n.string]
    if len(configs) != 1 or digest(configs[0]) != CONFIG_SHA256:
        raise ValueError('The original publisher math configuration changed.')
    runtime_urls = [urljoin(source['url'], n['src']) for n in soup.select('script[src]') if 'mathjax' in n['src'].lower()]
    if runtime_urls != ['https://qoj.ac/js/mathjax/MathJax.js?config=TeX-AMS_SVG']:
        raise ValueError('The native discussion declares a different math runtime.')
    runtime = {name: retained(output, record) for name, record in RUNTIME_FILES.items()}
    if not runtime or runtime.get('publisher-config.js', b'').decode() != configs[0]:
        raise ValueError('The exact native parser/configuration/license files are incomplete.')
    review = json_record(output, source['source_role_review'])
    issues = source['issues']
    if (review.get('problem_id') != problem['id'] or review.get('source_sha256') != digest(body)
            or review.get('native_article_HTML_sha256') != digest(str(article))
            or review.get('source_role') not in ('algorithm-description-present', 'partial-score-method', 'editorial-supplement', 'implementation-only')
            or review.get('issues') != issues or not isinstance(issues, list)
            or any(not isinstance(i, str) or not i.strip() for i in issues)
            or review.get('source_role') in ('partial-score-method', 'editorial-supplement', 'implementation-only') and not issues
            or not review.get('full_native_narrative_read') and not issues):
        raise ValueError('Source completeness issues or native article review cannot be dropped.')
    outer = soup.new_tag('article', attrs={'class': 'qoj-native-discussion-source'})
    for node in (heading.parent, metadata, title, article):
        outer.append(copy.deepcopy(node))
    if (outer.select('script,style,iframe,object,embed,canvas,video,audio,form,svg,picture,[srcset]')
            or any(k.lower().startswith('on') for n in outer.find_all(True) for k in n.attrs)
            or any('url(' in n.get('style', '').lower() for n in outer.find_all(True))):
        raise ValueError('A native active/vector/media/style resource requires a separate preservation profile.')
    adaptations = []
    for anchor in outer.select('a[href]'):
        before = anchor['href']
        anchor['href'] = urljoin(source['url'], before)
        if not anchor['href'].startswith(('https://', 'http://')):
            raise ValueError('A native source link has an unsupported scheme.')
        if before != anchor['href']:
            adaptations.append({'literal_href': before, 'canonical_href': anchor['href']})
    assets, asset_bytes = [], {}
    for image, record in zip(outer.select('img'), source['images'], strict=True):
        url = urljoin(source['url'], image['src'])
        raw, capture = retained(output, record['snapshot']), json_record(output, record['response'])
        if (url != record['url'] or dict(image.attrs) != record['attributes']
                or capture.get('status') != 200 or capture.get('canonical_url') != url
                or capture.get('sha256') != digest(raw) or capture.get('bytes') != len(raw)):
            raise ValueError('An original figure URL, attributes or capture changed.')
        asset = copy.deepcopy(record['asset'])
        with Image.open(BytesIO(raw)) as native:
            if (getattr(native, 'n_frames', 1) != 1 or native.convert('RGBA').getchannel('A').getextrema() != (255, 255)
                    or asset['sha256'] != digest(raw) or native.format != asset['native_format']
                    or native.mode != asset['native_mode']
                    or [native.width, native.height] != [asset['native_width'], asset['native_height']]
                    or digest(native.convert('RGB').tobytes()) != asset['native_RGB_sha256']
                    or digest(native.convert('RGBA').tobytes()) != asset['native_RGBA_sha256']):
                raise ValueError('An original figure changed dimensions, mode, RGB or alpha samples.')
        adaptations.append({'literal_image_src': image['src'], 'canonical_image_url': url, 'local_path': asset['path']})
        image['src'] = asset['path']
        assets.append(asset)
        asset_bytes[asset['path']] = raw
    text = outer.get_text()
    outer.smooth()
    if text != outer.get_text():
        raise ValueError('Joining adjacent native source text nodes changed the article.')
    markdown = literal_markdown([outer])
    lowered_html = retained(output, source['native_lowered']).decode()
    proof = json_record(output, source['native_math_proof'])
    parsed = BeautifulSoup(lowered_html, 'html5lib').select_one('.qoj-native-source')
    if (not parsed or markdown != retained(output, source['native_markdown']).decode()
            or digest(markdown) != proof['source_Markdown_sha256']
            or digest(lowered_html) != proof['lowered_HTML_sha256'] or proof['source_sha256'] != digest(body)
            or proof['native_MathJax_version'] != '2.7.9'
            or proof['exact_publisher_SVG_configuration_sha256'] != digest(runtime['config/TeX-AMS_SVG.js'])
            or any(v != 1 for v in proof.get('native_operator_tables', {}).values())
            or [p.get_text() for p in parsed.select('pre')] != [p.get_text() for p in outer.select('pre')]):
        raise ValueError('Original source prose, publisher math or literal code changed during lowering.')
    for math, formula in zip(parsed.select('math'), proof['formulas'], strict=True):
        original = BeautifulSoup(formula['mathml'], 'html5lib').select_one('math')
        if signature(math) != signature(original) or digest(formula['mathml']) != formula['native_MathML_sha256']:
            raise ValueError('An original publisher MathML node, attribute or source formula changed.')
    projection = copy.deepcopy(parsed)
    for math in projection.select('math'):
        math.replace_with(NavigableString(paint_text(math)))
    for li in projection.select('ol > li'):
        li.insert(0, NavigableString(str(li.parent.find_all('li', recursive=False).index(li) + 1) + '.'))
    for annotation in projection.select('annotation,annotation-xml'):
        annotation.decompose()
    visible = paint_text(parsed)
    if projection.get_text() != visible:
        raise ValueError('The audit-only native text and code projections disagree.')
    dom_sha = digest(json.dumps([signature(outer)], ensure_ascii=False))
    if (digest(markdown) != profile['Markdown_sha256'] or digest(lowered_html) != profile['lowered_HTML_sha256']
            or digest(visible) != profile['visible_text_sha256'] or dom_sha != profile['native_DOM_sha256']):
        raise ValueError('The reviewed native source projection changed.')
    geometry = {name: json_record(output, record) for name, record in source['preprint_geometry'].items()}
    if (set(geometry) != {'links', 'code', 'boxes'}
            or any(p.get('source_only_before_first_PDF_print') is not True for p in geometry.values())
            or len({p['width_css_px'] for p in geometry.values()}) != 1):
        raise ValueError('Original native geometry must remain bound to its preprint source witnesses.')
    links = json_record(output, source['print_link_geometry']) if source.get('print_link_geometry') else geometry['links']
    if source.get('print_link_geometry') and (links.get('source_only_before_first_PDF_print') is not False
            or links.get('layout_context') != 'source-reflow-at-print-content-width'):
        raise ValueError('A supplementary print-context proof cannot replace its preprint chronology.')
    binding = {'version': 1, 'archive_format': FORMAT, 'catalog_problem_id': problem['id'],
        'contest_id': source['contest_id'], 'canonical_judge_url': source['judge_url'],
        'native_problem_id': match[1], 'native_discussion_id': match[2], 'source_sha256': digest(body),
        'native_DOM_sha256': dom_sha, 'native_formulas': copy.deepcopy(proof['formulas']),
        'retained_source': copy.deepcopy(source), 'original_source_role_review': review,
        'native_URL_adaptations': adaptations, 'source_kind_not_inferred_from_hosting': True}
    detail = {'url': source['url'], 'language': source['language'], 'material_id': None, 'archive_id': None,
        'source_sha256': digest(body), 'method': 'html', 'scope': 'problem', 'contest_id': source['contest_id'],
        'editorial_kind': None, 'judge_url': source['judge_url'], 'source_family': FAMILY,
        'publication_binding': binding, 'locator': {'selector': 'complete native problem header, author/timestamp row, card title and article.uoj-article'},
        'source_parts': [{'url': source['url'], 'path': source['snapshot']['path'], 'sha256': digest(body)}]}
    return {'body': body, 'markdown': markdown, 'lowered_html': lowered_html, 'native_parts': [parsed],
        'visible_text': visible, 'code_projection': projection, 'assets': assets, 'asset_bytes': asset_bytes,
        'attachment_bytes': {}, 'binding': binding, 'source': detail, 'issues': copy.deepcopy(issues),
        'link_geometry': links, 'code_grid': geometry['code'], 'box_frames': geometry['boxes'],
        'completed_rendering': json_record(output, source['completed_rendering'])}


def verify_pdf(document, selection):
    proof = verify_links(document, selection, selection['link_geometry'], renderer_css=RENDERER_CSS)
    proof.update(verify_frames(document, selection, selection['box_frames'], RENDERER_CSS))
    if selection['code_grid']['blocks']:
        proof.update(verify_code(document, selection, selection['code_grid'], renderer_css=RENDERER_CSS))
    return proof


def validate_review(output, source, problem, memberships, contests):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if not prefix.with_suffix('.json').is_file():
        return None
    selection = selected(output, source, problem, memberships, contests)
    review = json.loads(prefix.with_suffix('.json').read_text())
    if (review.get('binding') != source or review.get('source_family') != FAMILY
            or review.get('converter_version') != 1 or review.get('render_version') != 1
            or review.get('renderer_CSS_sha256') != digest(RENDERER_CSS) or review.get('kind') is not None
            or review.get('assets') != selection['assets'] or review.get('issues') != source['issues']
            or review.get('visual_review') != selection['completed_rendering']['witness']):
        raise ValueError('The native discussion receipt changed its attribution, assets or completeness issues.')
    parts = {ext: prefix.with_suffix('.' + ext).read_bytes() for ext in ('html', 'md', 'pdf')}
    completed = selection['completed_rendering']
    if (any(digest(body) != review.get(ext + '_sha256') for ext, body in parts.items())
            or parts['html'] != selection['body'] or parts['md'].decode() != selection['markdown']
            or digest(parts['pdf']) != completed['PDF_sha256']):
        raise ValueError('The original source, exact Markdown or retained native PDF changed.')
    from corpus.sources.repository_corpus_editorials import pandoc
    expected = BeautifulSoup(selection['markdown'], 'html5lib').select_one('.qoj-native-source')
    actual = BeautifulSoup(pandoc(selection['markdown'], 'html'), 'html5lib').select_one('.qoj-native-source')
    if not actual or signature(actual) != signature(expected):
        raise ValueError('GFM changed original native text, formulas, attributes or code whitespace.')
    for asset in selection['assets']:
        target = (output / 'problems' / asset['path']).resolve()
        if not target.is_relative_to((output / 'assets').resolve()) or digest(target.read_bytes()) != asset['sha256']:
            raise ValueError('A locally retained native figure was lost or replaced.')
    with fitz.open(stream=parts['pdf']) as document:
        if review.get('native_PDF_proof') != verify_pdf(document, selection):
            raise ValueError('The saved native PDF evidence differs from the independently checked proof.')
    return {'source': selection['source'], 'markdown': selection['markdown'], 'pdf': parts['pdf'], 'review': review}


def import_editorial(output, source, problem, memberships, contests):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if prefix.with_suffix('.json').exists() or (output / 'inputs/html' / problem['id'] / 'editorial.json').exists():
        raise ValueError('An editorial receipt already exists; reconcile before importing another source.')
    selection = selected(output, source, problem, memberships, contests)
    completed = selection['completed_rendering']
    pdf = retained(output, source['reviewed_PDF'])
    if (completed.get('status') != 'passed' or completed.get('PDF_sha256') != digest(pdf)
            or completed.get('Markdown_sha256') != digest(selection['markdown'])
            or completed.get('lowered_HTML_sha256') != digest(selection['lowered_html'])
            or completed.get('actual_PDF_layout_reviewed') is not True
            or completed.get('witness', {}).get('source_DOM_sha256') != selection['binding']['native_DOM_sha256']
            or completed.get('witness', {}).get('family_renderer_CSS_sha256') != digest(RENDERER_CSS)
            or completed.get('visual_scope') != 'full-native-document' and not source['issues']):
        raise ValueError('The exact native rendering lacks its explicit completed layout/completeness review.')
    with fitz.open(stream=pdf) as document:
        proof = verify_pdf(document, selection)
    parts = {'html': selection['body'], 'md': selection['markdown'].encode(), 'pdf': pdf}
    review = {'binding': copy.deepcopy(source), 'source_family': FAMILY, 'converter_version': 1,
        'render_version': 1, 'renderer_CSS_sha256': digest(RENDERER_CSS), 'kind': None,
        'assets': selection['assets'], 'issues': source['issues'], 'visual_review': completed['witness'],
        'native_PDF_proof': proof, 'adopted_identical_previously_completed_rendering': True,
        **{ext + '_sha256': digest(body) for ext, body in parts.items()}}
    for asset in selection['assets']:
        target = (output / 'problems' / asset['path']).resolve()
        if not target.is_relative_to((output / 'assets').resolve()):
            raise ValueError('An original figure escapes its corpus asset directory.')
        write_file(target, selection['asset_bytes'][asset['path']], keep=True)
    for extension, body in parts.items():
        write_file(prefix.with_suffix('.' + extension), body)
    write_file(prefix.with_suffix('.json'), (json.dumps(review, ensure_ascii=False, indent=4) + '\n').encode())
    validate_review(output, source, problem, memberships, contests)
    return {'status': 'partial' if source['issues'] else 'checked', 'PDF_sha256': digest(pdf),
        'adopted_identical_previously_completed_rendering': True, **proof}
