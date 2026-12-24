"""Preserve complete image-bearing Markdown linked from a pinned BOI index."""
import base64
from collections import Counter
import copy
import io
import json
from pathlib import Path
import re

from bs4 import BeautifulSoup
import fitz
from PIL import Image

from corpus.sources.boi_corpus_markdown import (
    FONT_FILES, ast, digest, document_html as text_document_html, math_texts,
    nodes, normalized, validate_fonts,
)
from corpus.sources.import_usaco_corpus_html import MARKDOWN, pandoc
from corpus.sources.published_corpus_pdfs import LINKED_MARKDOWN_FORMAT, git_blob

FORMAT = LINKED_MARKDOWN_FORMAT
RENDER_VERSION = 1


def publication_directory(output, source):
    if (not re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', source['repository_url'])
            or not re.fullmatch('[0-9a-f]{40}', source['revision'])
            or not re.fullmatch(r'https://hackmd\.io/[A-Za-z0-9_-]{22}', source['source_url'])):
        raise ValueError('Linked Markdown needs a pinned repository index and a safe note URL.')
    return output / 'inputs/published-pdfs/repositories' / digest(source['repository_url'].encode())[:16] / source['revision']


def publication(output, source, problem, memberships, contests, original, page):
    if (source.get('binding_format') != FORMAT or source.get('role') != 'editorial'
            or source.get('kind') != 'community' or source.get('language') != 'en'
            or source.get('source_range') != 'complete-document'
            or digest(original) != source['source_sha256'] or digest(page) != source['publication_sha256']):
        raise ValueError('Linked Markdown needs its complete original bytes and community classification.')
    directory = publication_directory(output, source)
    cid = source['contest_id']
    contest = contests.get(cid) if contests else None
    if (not contest or cid not in {m['contest_id'] for m in memberships}
            or problem['id'] != source['problem_id'] or problem['title'] != source['catalog_title']
            or contest['title'] != f'Baltic Olympiad in Informatics {source["year"]} Day {source["day"]}'):
        raise ValueError('Linked Markdown belongs to a different problem or contest.')
    lineup = [p['problemId'] for p in contest['problems']]
    if lineup != source['catalog_lineup'] or len(lineup) != 3:
        raise ValueError('Linked Markdown lost its complete published lineup.')
    index = lineup.index(problem['id'])
    if contest['problems'][index]['index'] != source['index']:
        raise ValueError('Linked Markdown has the wrong published task index.')
    booklet = f'https://boi.cses.fi/files/boi{source["year"]}_day{source["day"]}.pdf'
    if source['statement_url'] != booklet or not any(m['role'] == 'statement' and m['url'] == booklet for m in contest.get('materials', [])):
        raise ValueError('Linked Markdown lost its catalogued BOI publication.')
    parts = {name: (directory / name).read_bytes() for name in ('readme.md', 'commit.json', 'tree.json')}
    fingerprints = {'readme.md': 'readme_sha256', 'commit.json': 'commit_sha256', 'tree.json': 'tree_sha256'}
    if any(digest(body) != source[fingerprints[name]] for name, body in parts.items()):
        raise ValueError('Linked Markdown index snapshot bytes changed.')
    commit, tree = json.loads(parts['commit.json']), json.loads(parts['tree.json'])
    entries = {entry['path']: entry for entry in tree['tree']}
    if (commit.get('sha') != source['revision'] or tree.get('truncated') is not False
            or tree.get('sha') != commit['commit']['tree']['sha'] or len(entries) != len(tree['tree'])
            or source.get('readme_file') not in ('readme.md', 'README.md')
            or git_blob(parts['readme.md']) != source['readme_git_blob_sha1']
            or entries.get(source['readme_file'], {}).get('sha') != source['readme_git_blob_sha1']
            or entries[source['readme_file']].get('type') != 'blob'):
        raise ValueError('Linked Markdown index revision/tree/blob is inconsistent.')
    parsed_index = BeautifulSoup(pandoc(parts['readme.md'].decode(), 'gfm', 'html'), 'lxml')
    rows = [row for row in parsed_index.select('tr') if row.find('td') and row.find('td').get_text(strip=True) == str(source['year'])]
    column = 1 + (source['day'] - 1) * 3 + index
    if len(rows) != 1 or len(rows[0].find_all('td', recursive=False)) <= column:
        raise ValueError('Linked Markdown has no unique index year/task cell.')
    cell = rows[0].find_all('td', recursive=False)[column]
    links = cell.select('a[href]')
    if (len(links) != 1 or links[0]['href'] != source['source_url']
            or links[0].get_text(' ', strip=True) != source['index_title'] or not cell.get_text().strip().endswith('*')):
        raise ValueError('The pinned BOI index links a different article or publication kind.')
    text = original.decode('utf-8-sig')
    native = BeautifulSoup(page, 'lxml').select('#doc')
    if len(native) != 1 or native[0].get_text() != text or not text.startswith('# ' + source['source_title'] + '\n'):
        raise ValueError('The publication note differs from its native Markdown export.')
    content = source.get('content_review', {})
    if (set(content) != {'status', 'context', 'statement_url', 'statement_sha256', 'native_anchors', 'differences', 'notes'}
            or content['status'] != 'applicable' or content['context'] != 'solution-notes'
            or not content['notes'].strip() or not isinstance(content['differences'], list)
            or not isinstance(content['native_anchors'], list) or len(content['native_anchors']) < 2
            or not source.get('review_notes', '').strip()):
        raise ValueError('Linked Markdown needs a complete final-statement content review.')
    materials = [m for m in contest.get('problemMaterials', []) if m.get('problemId') == problem['id']
                 and m['role'] == 'statement' and m['url'] == content['statement_url']]
    archives = json.loads((output / 'inputs/archive-index.json').read_text())
    if len(materials) != 1 or archives.get(materials[0].get('archiveId'), {}).get('sha256') != content['statement_sha256']:
        raise ValueError('Linked Markdown final statement bytes changed.')
    lines = text.splitlines()
    for anchor in content['native_anchors']:
        first, last = anchor['first_line'], anchor['last_line']
        if (type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(lines)
                or not anchor['text'].strip() or '\n'.join(lines[first - 1:last]) != anchor['text']):
            raise ValueError('Linked Markdown source-line evidence changed.')
    if source['judge_url'] not in [node['c'][2][0] for node in nodes(ast(text), 'Link')] or source['judge_url'] != problem['link'].get('ojuz'):
        raise ValueError('The article does not explicitly identify its final catalog problem.')


def image_parts(source, original, directory):
    document = ast(original.decode('utf-8-sig'))
    if nodes(document, 'RawBlock') or nodes(document, 'RawInline'):
        raise ValueError('Linked Markdown raw HTML needs a separate content/asset review.')
    images, registered = nodes(document, 'Image'), source.get('images', [])
    if len(images) != len(registered):
        raise ValueError('Every linked Markdown image needs its own source binding.')
    result = []
    lines = original.decode('utf-8-sig').splitlines()
    for ordinal, (image, record) in enumerate(zip(images, registered), 1):
        url, title = image['c'][2]
        alt = ''.join(n['c'] for n in image['c'][1] if n['t'] == 'Str')
        if (not re.fullmatch(r'https://hackmd\.io/_uploads/[A-Za-z0-9_-]+\.png', url)
                or title or record['url'] != url or not re.fullmatch('[0-9a-f]{64}', record['sha256'])
                or record['file'] != 'assets/' + record['sha256'] + '.png'):
            raise ValueError('Linked Markdown has an invalid native image binding.')
        body = (directory / record['file']).read_bytes()
        if digest(body) != record['sha256']:
            raise ValueError('Linked Markdown native image bytes changed.')
        with Image.open(io.BytesIO(body)) as native:
            native.load()
            if native.format != 'PNG' or native.size != (record['width'], record['height']) or native.convert('RGBA').getchannel('A').getextrema() != (255, 255):
                raise ValueError('Native image dimensions/format/alpha require a separate review.')
        matches = [i + 1 for i, line in enumerate(lines) if '](' + url + ')' in line]
        if matches != [record['source_line']]:
            raise ValueError('An image source-line location is ambiguous or changed.')
        asset = {'kind': 'image', 'path': '../assets/' + record['sha256'] + '.png',
                 'sha256': record['sha256'], 'source_url': url, 'source_sha256': record['sha256'],
                 'source_page_url': source['source_url'], 'source_page_sha256': source['source_sha256'],
                 'locator': {'ordinal': ordinal, 'source_line': record['source_line']}, 'alt': alt}
        result.append((asset, body))
    return document, result


def markdown(source, original, directory):
    if digest(original) != source['source_sha256']:
        raise ValueError('Linked Markdown native source bytes changed.')
    document, images = image_parts(source, original, directory)
    for link in nodes(document, 'Link'):
        if not re.match(r'https?://', link['c'][2][0]):
            raise ValueError('Linked Markdown has an unsupported link target.')
    body = original.decode('utf-8-sig')
    expected = copy.deepcopy(document)
    for node, (asset, _) in zip(nodes(expected, 'Image'), images):
        target = node['c'][2][0]
        if body.count('](' + target + ')') != 1:
            raise ValueError('Literal image-like code needs a separate source-location review.')
        body = body.replace('](' + target + ')', '](' + asset['path'] + ')')
        node['c'][2][0] = asset['path']
    if ast(body) != expected:
        raise ValueError('Linked Markdown conversion changed source nodes or whitespace.')
    return body, images


def document_html(body, font, language, images):
    fragment = BeautifulSoup(pandoc(body, MARKDOWN, 'html', '--mathml', '--preserve-tabs'), 'lxml')
    if fragment.select('merror, script, iframe, object, embed, svg, video, audio'):
        raise ValueError('Linked Markdown contains unsupported math or media.')
    if [tex for tex, _ in math_texts(fragment)] != [n['c'][1] for n in nodes(ast(body), 'Math')]:
        raise ValueError('Linked Markdown lost its editable formula annotations.')
    found = fragment.select('img')
    if len(found) != len(images):
        raise ValueError('Linked Markdown HTML changed its image placements.')
    for node, (asset, content) in zip(found, images):
        if node['src'] != asset['path'] or node.get('alt') != asset['alt']:
            raise ValueError('Linked Markdown HTML image provenance changed.')
        node['data-source-path'] = asset['path']
        node['src'] = 'data:image/png;base64,' + base64.b64encode(content).decode()
    for backlink in fragment.select('a.footnote-back'):
        if backlink.get_text() not in ('↩', '↩︎'):
            raise ValueError('Unexpected generated footnote return marker.')
        backlink.string = '↩'
    document = BeautifulSoup(text_document_html('', font, language), 'lxml')
    document.style.string += 'img{display:block;max-width:100%;height:auto}ul{list-style-type:"• "}section.footnotes{font-size:10pt}a.footnote-back{text-decoration:none}'
    article = document.select_one('#corpus-source')
    for node in list(fragment.body.contents): article.append(node.extract())
    return str(document)


def source_projection(body, mathematics):
    notes = []
    def walk(value):
        if isinstance(value, list): return ''.join(walk(v) for v in value)
        if not isinstance(value, dict): return ''
        kind, content = value.get('t'), value.get('c')
        if kind == 'Note': notes.append(content); return ''
        if kind == 'Image': return ''
        if kind == 'Str': return content
        if kind in ('Space', 'SoftBreak', 'LineBreak'): return ' '
        if kind in ('Code', 'CodeBlock'): return content[1]
        if kind == 'Math': return mathematics[content[1]]
        return ''.join(walk(v) for v in value.values())
    result = walk(ast(body)['blocks'])
    for note in notes: result += walk(note)
    return result


def math_marker(index):
    return '\ue000' + str(index) + '\ue001'


def html_projections(rendered, *, mark_math=False):
    article = BeautifulSoup(rendered, 'lxml').select_one('#corpus-source')
    for node in article.select('annotation, img'): node.decompose()
    if mark_math:
        for index, node in enumerate(article.select('math')): node.replace_with(math_marker(index))
    glyphs = copy.deepcopy(article)
    for listing in glyphs.select('ul, ol'):
        number = int(listing.get('start', 1))
        for item in listing.find_all('li', recursive=False):
            item.insert(0, '• ' if listing.name == 'ul' else str(number) + '. ')
            number += 1
    for node in article.select('a.footnote-ref, a.footnote-back'): node.decompose()
    return article.get_text(), glyphs.get_text()


def check_math_geometry(page, rendered, metrics):
    """Compare each PDF math token at its browser position, independent of paint order."""
    formulas = BeautifulSoup(rendered, 'lxml').select('math')
    if len(formulas) != len(metrics): raise ValueError('PDF mathematics lost its browser geometry proof.')
    glyphs = [char for block in page.get_text('rawdict')['blocks'] for line in block.get('lines', [])
              for span in line['spans'] for char in span['chars'] if normalized(char['c'])]
    margin = 15 * 72 / 25.4
    def rectangle(record):
        return fitz.Rect(record['left'] * .75 + margin, record['top'] * .75 + margin,
                         record['right'] * .75 + margin, record['bottom'] * .75 + margin)
    owners = {}
    token_count = 0
    for index, (formula, metric) in enumerate(zip(formulas, metrics)):
        annotation = formula.select_one('annotation')
        if annotation is None or annotation.get_text() != metric['tex']:
            raise ValueError('PDF formula geometry identifies different source TeX.')
        leaves = formula.select('mi, mn, mo, mtext')
        tokens = metric['tokens']
        if [(node.name, node.get_text()) for node in leaves] != [(node['tag'], node['text']) for node in tokens]:
            raise ValueError('PDF formula token geometry differs from source MathML.')
        # Ink-box ascenders can put a glyph center just above the CSS math
        # box. Keep horizontal bounds exact to exclude neighboring prose.
        bounds = rectangle(metric) + (0, -1.5, 0, 1.5)
        positions = [n for n, glyph in enumerate(glyphs) if bounds.contains(fitz.Rect(glyph['bbox']).tl + (fitz.Rect(glyph['bbox']).br - fitz.Rect(glyph['bbox']).tl) * .5)]
        if not positions or positions != list(range(positions[0], positions[-1] + 1)):
            raise ValueError('PDF formula glyphs overlap prose or another source formula.')
        available = set(positions)
        for token in tokens:
            # Browser element boxes and PDF ink boxes use different ascender
            # metrics. A 1.5-point margin applies only to token-box matching;
            # token identities, counts, formula bounds and all prose stay exact.
            box = rectangle(token) + (-1.5, -1.5, 1.5, 1.5)
            expected = Counter(normalized(token['text']))
            selected = []
            for n in sorted(available):
                glyph = glyphs[n]
                native_box = fitz.Rect(glyph['bbox'])
                center = (native_box.tl + native_box.br) * .5
                characters = Counter(normalized(glyph['c']))
                # PDF text reports a font ascender/descender box, whereas
                # MathML reports a tight ink box (a minus can be 1 px tall).
                # Match horizontal centers and vertical interval overlap.
                at_position = box.x0 <= center.x <= box.x1 and native_box.y0 <= box.y1 and box.y0 <= native_box.y1
                if at_position and not (characters - expected):
                    expected.subtract(characters)
                    expected += Counter()
                    selected.append(n)
            if expected:
                raise ValueError('PDF mathematical token characters or script positions changed: '
                                 + repr({'tex': metric['tex'], 'token': token['text'], 'missing': dict(expected)}))
            available.difference_update(selected)
            token_count += 1
        if available: raise ValueError('PDF formula contains unexpected mathematical glyphs.')
        for n in positions:
            if n in owners: raise ValueError('PDF mathematical source regions overlap.')
            owners[n] = index
    emitted = set()
    projection = []
    for n, glyph in enumerate(glyphs):
        owner = owners.get(n)
        if owner is None: projection.append(glyph['c'])
        elif owner not in emitted:
            projection.append(math_marker(owner))
            emitted.add(owner)
    _, expected = html_projections(rendered, mark_math=True)
    if normalized(''.join(projection)) != normalized(expected):
        raise ValueError('PDF prose or punctuation outside the verified formulas changed.')
    return {'math_regions_checked': len(formulas), 'math_leaf_tokens_checked': token_count,
            'all_pdf_math_token_characters_and_script_positions_match': True,
            'all_pdf_prose_and_punctuation_outside_math_exact': True}


def repair_named_destinations(pdf, anchors):
    """Correct Chromium tall-page destinations without changing page content."""
    with fitz.open(stream=pdf) as document:
        if len(document) != 1: raise ValueError('Named destinations require one complete source page.')
        names = document.resolve_names()
        if not names: return pdf
        kind, value = document.xref_get_key(document.pdf_catalog(), 'Dests')
        if kind != 'xref': raise ValueError('Generated PDF named destinations need an explicit dictionary.')
        entries = []
        margin = 15 * 72 / 25.4
        for name, original in names.items():
            if (not re.fullmatch('[A-Za-z0-9_.-]+', name) or name not in anchors
                    or original.get('page') != 0 or original.get('zoom') != 0):
                raise ValueError('Generated named destination has no unique browser anchor.')
            target = anchors[name]
            x, y = target['left'] * .75 + margin, target['top'] * .75 + margin
            if not document[0].rect.contains(fitz.Point(x, y)):
                raise ValueError('A generated navigation anchor lies outside the complete PDF.')
            entries.append(f'/{name} [{document[0].xref} 0 R /XYZ {x:.7f} {document[0].rect.height-y:.7f} 0]')
        document.update_object(int(value.split()[0]), '<<' + ' '.join(entries) + '>>')
        return document.tobytes(no_new_id=True)


def check_pdf(pdf, rendered, images, metrics, anchors, chromium_pdf):
    soup = BeautifulSoup(rendered, 'lxml')
    expected_links = [n['href'] for n in soup.select('#corpus-source a[href]') if re.match(r'https?://', n['href'])]
    with fitz.open(stream=pdf) as document:
        if not document.is_pdf or len(document) != 1 or document.needs_pass:
            raise ValueError('Linked Markdown must retain one complete unsplit derived page.')
        page = document[0]
        geometry = check_math_geometry(page, rendered, metrics)
        links = [link['uri'] for link in page.get_links() if link['kind'] == fitz.LINK_URI]
        if links != expected_links:
            raise ValueError('Linked Markdown PDF external link targets changed.')
        internal = [link for link in page.get_links() if link['kind'] != fitz.LINK_URI]
        if len(internal) != len(soup.select('a.footnote-ref, a.footnote-back')):
            raise ValueError('Linked Markdown PDF footnote navigation is incomplete.')
        expected_internal = [node['href'][1:] for node in soup.select('a.footnote-ref, a.footnote-back')]
        if [link.get('nameddest') for link in internal] != expected_internal:
            raise ValueError('Linked Markdown footnote reference/backlink targets changed.')
        names = document.resolve_names()
        margin = 15 * 72 / 25.4
        for name, target in names.items():
            if name not in anchors or target.get('page') != 0 or target.get('zoom') != 0:
                raise ValueError('Linked Markdown PDF has an unreviewed named destination.')
            expected = (anchors[name]['left'] * .75 + margin, anchors[name]['top'] * .75 + margin)
            # resolve_names returns native PDF coordinates (bottom-left),
            # unlike most PyMuPDF geometry. Convert before checking CSS points.
            actual_target = fitz.Point(*target['to']) * page.transformation_matrix
            if any(abs(a-b) > .02 for a, b in zip(actual_target, expected)):
                raise ValueError('Linked Markdown PDF named destination geometry changed.')
        with fitz.open(stream=chromium_pdf) as original:
            if len(original) != 1 or original[0].rect != page.rect or set(original.resolve_names()) != set(names):
                raise ValueError('PDF navigation repair changed original pages or anchor identities.')
            if original[0].get_pixmap(matrix=fitz.Matrix(.8, .8)).samples != page.get_pixmap(matrix=fitz.Matrix(.8, .8)).samples:
                raise ValueError('PDF navigation repair changed rendered page pixels.')
        expected_pixels = Counter()
        for _, content in images:
            native = Image.open(io.BytesIO(content)).convert('RGB')
            expected_pixels[(native.width, native.height, digest(native.tobytes()))] += 1
        actual_pixels = Counter()
        for image in page.get_images(full=True):
            native = Image.open(io.BytesIO(document.extract_image(image[0])['image'])).convert('RGB')
            actual_pixels[(native.width, native.height, digest(native.tobytes()))] += 1
        if actual_pixels != expected_pixels:
            raise ValueError('Linked Markdown PDF does not retain every original image sample.')
    return {'complete_pdf_pages': 1, 'external_pdf_links_checked': len(links),
            'internal_footnote_links_checked': len(internal), 'native_image_pixel_arrays_checked': sum(actual_pixels.values()),
            'named_destination_targets_checked': len(names), 'all_named_destination_targets_match_browser': True,
            'navigation_repair_preserves_every_page_pixel_at_scale_0_8': True,
            'all_pdf_glyphs_links_and_native_image_pixels_match': True, **geometry}


def render(browser, body, font, language, images):
    rendered = document_html(body, font, language, images)
    soup = BeautifulSoup(rendered, 'lxml')
    expected = source_projection(body, dict(math_texts(soup)))
    actual, _ = html_projections(rendered)
    if normalized(actual) != normalized(expected):
        raise ValueError('Linked Markdown HTML lost prose, formula text, code or footnotes.')
    page = browser.new_page(viewport={'width': 680, 'height': 1000}, offline=True, java_script_enabled=False)
    try:
        page.set_content(rendered)
        page.evaluate('document.fonts.load("11pt CorpusRepositoryMath")')
        page.evaluate('document.fonts.ready')
        if not page.evaluate('Array.from(document.fonts).some(f=>f.family==="CorpusRepositoryMath" && f.status==="loaded")'):
            raise ValueError('Linked Markdown mathematical font did not load.')
        if page.locator('pre code').all_text_contents() != [n['c'][1] for n in nodes(ast(body), 'CodeBlock')]:
            raise ValueError('Linked Markdown code spacing changed in the browser.')
        if not page.locator('img').evaluate_all('(xs)=>xs.every(x=>x.complete && x.naturalWidth>0 && x.naturalHeight>0)'):
            raise ValueError('Linked Markdown contains an unloaded image.')
        if not page.locator('pre, img, math').evaluate_all('(xs)=>xs.every(x=>x.getBoundingClientRect().left>=-.1 && x.getBoundingClientRect().right<=680.1 && x.scrollWidth<=x.clientWidth+1 && x.getBoundingClientRect().height>0)'):
            raise ValueError('Linked Markdown code, image or math is invisible or overflows.')
        metrics = page.locator('math').evaluate_all('''xs=>{let box=x=>{let r=x.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}};return xs.map(x=>({tex:x.querySelector('annotation').textContent,...box(x),tokens:Array.from(x.querySelectorAll('mi,mn,mo,mtext'),n=>({tag:n.tagName.toLowerCase(),text:n.textContent,...box(n)}))}))}''')
        anchors = page.locator('#corpus-source [id]').evaluate_all('''xs=>Object.fromEntries(xs.map(x=>{let r=x.getBoundingClientRect();return [x.id,{left:r.left,top:r.top}]}))''')
        height = page.evaluate('document.documentElement.scrollHeight')
        millimeters = (height + 2) * 25.4 / 96 + 30
        if millimeters > 4000: raise ValueError('Linked Markdown exceeds the bounded complete-page height.')
        chromium_pdf = page.pdf(width='210mm', height=f'{millimeters}mm', margin={s: '15mm' for s in ('top', 'right', 'bottom', 'left')})
    finally:
        page.close()
    pdf = repair_named_destinations(chromium_pdf, anchors)
    return pdf, rendered, {'render_version': RENDER_VERSION, 'source_math': math_texts(soup), 'math_metrics': metrics,
                          'named_destination_geometry': anchors,
                          'source_code_blocks': [n['c'][1] for n in nodes(ast(body), 'CodeBlock')],
                          'source_footnotes': len(nodes(ast(body), 'Note')), 'source_image_placements': len(images),
                          'source_projection': expected, 'math_font_loaded': True,
                          **check_pdf(pdf, rendered, images, metrics, anchors, chromium_pdf)}, chromium_pdf


def validate_review(output, source, problem, memberships, contests):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if not prefix.with_suffix('.json').is_file(): raise ValueError('Linked Markdown is missing its source receipt.')
    receipt_bytes = prefix.with_suffix('.json').read_bytes()
    review = json.loads(receipt_bytes)
    if review.get('binding') != source or review.get('render_version') != RENDER_VERSION or review.get('issues') != [] or review.get('kind') != 'community':
        raise ValueError('Linked Markdown receipt differs from its registered review.')
    parts = {ext: prefix.with_suffix('.' + ext).read_bytes() for ext in ('source.md', 'publication.html', 'md', 'html', 'pdf', 'chromium.pdf', 'render.json')}
    if any(digest(value) != review.get(ext + '_sha256') for ext, value in parts.items()):
        raise ValueError('Linked Markdown retained source or derived artifacts changed.')
    publication(output, source, problem, memberships, contests, parts['source.md'], parts['publication.html'])
    directory = prefix.parent
    body, images = markdown(source, parts['source.md'], directory)
    assets = [a for a, _ in images]
    if parts['md'].decode() != body or review.get('assets') != assets:
        raise ValueError('Linked Markdown content or image bindings changed.')
    for asset, data in images:
        active = output / 'assets' / Path(asset['path']).name
        if not active.is_file() or active.read_bytes() != data:
            raise ValueError('Linked Markdown active image differs from its retained native bytes.')
    fonts = {}
    if set(review.get('font_parts', {})) != set(FONT_FILES): raise ValueError('Linked Markdown lost its font provenance.')
    for name, record in review['font_parts'].items():
        relative = Path(record['path'])
        path = (output / relative).resolve()
        if relative.is_absolute() or not path.is_relative_to((output / 'inputs/repository-editorials/renderers').resolve()):
            raise ValueError('Linked Markdown font path escapes retained renderer inputs.')
        fonts[name] = path.read_bytes()
        if digest(fonts[name]) != record['sha256']: raise ValueError('Linked Markdown font bytes changed.')
    validate_fonts(fonts)
    rendered = document_html(body, fonts['font.otf'], source['language'], images)
    if parts['html'].decode() != rendered: raise ValueError('Linked Markdown derived HTML changed.')
    report = json.loads(parts['render.json'])
    soup = BeautifulSoup(rendered, 'lxml')
    pdf_proof = check_pdf(parts['pdf'], rendered, images, report.get('math_metrics', []), report.get('named_destination_geometry', {}), parts['chromium.pdf'])
    if (report.get('render_version') != RENDER_VERSION or report.get('source_math') != [list(v) for v in math_texts(soup)]
            or report.get('source_projection') != source_projection(body, dict(math_texts(soup)))
            or report.get('source_code_blocks') != [n['c'][1] for n in nodes(ast(body), 'CodeBlock')]
            or report.get('source_footnotes') != len(nodes(ast(body), 'Note')) or report.get('source_image_placements') != len(images)
            or not report.get('math_font_loaded') or any(report.get(k) != v for k, v in pdf_proof.items())):
        raise ValueError('Linked Markdown rendering proof differs from its native content.')
    content = source['content_review']
    source_parts = [{'url': source['source_url'] + '/download', 'path': str(prefix.with_suffix('.source.md').relative_to(output)), 'sha256': source['source_sha256']},
                    {'url': source['source_url'], 'path': str(prefix.with_suffix('.publication.html').relative_to(output)), 'sha256': source['publication_sha256']}]
    snapshot = publication_directory(output, source)
    for name in ('readme.md', 'commit.json', 'tree.json'):
        source_parts.append({'path': str((snapshot / name).relative_to(output)), 'sha256': digest((snapshot / name).read_bytes())})
    for (asset, _), record in zip(images, source['images']):
        source_parts.append({'url': asset['source_url'], 'path': str((directory / record['file']).relative_to(output)), 'sha256': asset['sha256'], 'kind': 'native-image'})
    detail = {'url': source['source_url'], 'language': source['language'], 'material_id': None, 'archive_id': None,
              'source_sha256': source['source_sha256'], 'method': 'markdown', 'scope': 'problem', 'contest_id': source['contest_id'],
              'locator': {'repository': source['repository_url'], 'revision': source['revision'], 'link_target': source['source_url'], 'layout': 'complete-linked-markdown'},
              'source_family': 'linked-markdown', 'editorial_kind': 'community', 'source_parts': source_parts,
              'publication_context': {'kind': content['context'], 'differences': content['differences'], 'statement_url': content['statement_url'], 'statement_sha256': content['statement_sha256']},
              'linked_markdown_review': {'path': str(prefix.with_suffix('.json').relative_to(output)), 'sha256': digest(receipt_bytes)}}
    return {'source': detail, 'markdown': body, 'pdf': parts['pdf'], 'assets': assets, 'review': review}


def import_editorial(output, source_dir, source, problem, memberships, contests, browser, font_dir):
    from corpus.export_problem_corpus import json_text, write_file
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    if prefix.with_suffix('.json').exists():
        validate_review(output, source, problem, memberships, contests)
        return 'cached'
    directory = publication_directory(output, source)
    for name in ('readme.md', 'commit.json', 'tree.json'): write_file(directory / name, (source_dir / name).read_bytes(), keep=True)
    original, page = (source_dir / 'source.md').read_bytes(), (source_dir / 'publication.html').read_bytes()
    publication(output, source, problem, memberships, contests, original, page)
    body, images = markdown(source, original, source_dir)
    if font_dir is None: raise ValueError('Linked Markdown import requires reviewed font assets.')
    fonts = {name: (font_dir / original_name).read_bytes() for name, original_name in FONT_FILES.items()}
    validate_fonts(fonts)
    font_parts = {}
    for name, data in fonts.items():
        relative = Path('inputs/repository-editorials/renderers') / digest(fonts['font.otf']) / name
        write_file(output / relative, data, keep=True)
        font_parts[name] = {'path': str(relative), 'sha256': digest(data)}
    pdf, rendered, report, chromium_pdf = render(browser, body, fonts['font.otf'], source['language'], images)
    for (asset, data), record in zip(images, source['images']):
        write_file(prefix.parent / record['file'], data, keep=True)
        write_file(output / 'assets' / Path(asset['path']).name, data, keep=True)
    parts = {'source.md': original, 'publication.html': page, 'md': body.encode(), 'html': rendered.encode(), 'pdf': pdf,
             'chromium.pdf': chromium_pdf, 'render.json': json_text(report).encode()}
    review = {'binding': source, 'render_version': RENDER_VERSION, 'kind': 'community', 'assets': [a for a, _ in images],
              'font_parts': font_parts, 'issues': [], **{ext + '_sha256': digest(data) for ext, data in parts.items()}}
    for ext, data in parts.items(): write_file(prefix.with_suffix('.' + ext), data, keep=True)
    write_file(prefix.with_suffix('.json'), json_text(review).encode(), keep=True)
    validate_review(output, source, problem, memberships, contests)
    return 'checked'
