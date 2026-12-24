"""Verify source-faithful historical USACO pages in the classic BZOJ archive."""

from collections import Counter
import copy
from functools import lru_cache
import hashlib
from io import BytesIO
import json
from pathlib import Path
import posixpath
import re
import subprocess
import unicodedata

from bs4 import BeautifulSoup, Comment, NavigableString
import fitz
from PIL import Image

from corpus.sources.tjsct_corpus_statements import edition, normalized

FAMILY = 'usaco-classic-bzoj'
REPOSITORY = 'https://github.com/Ruanxingzhi/bzojch'
SELECTOR = '.content-header > .container, section.content-inner .card-inner'
HEADINGS = ['题目描述', '输入格式', '输出格式', '样例输入', '样例输出', '提示', '题目来源']
MONTHS = {'oct': 'October', 'nov': 'November', 'dec': 'December', 'jan': 'January',
          'feb': 'February', 'mar': 'March', 'open': 'US Open',
          'china': 'Special Chinese', 'hol': ('Special Holiday', 'Holiday Bonus')}
CSS = '''
html, body { margin: 0; padding: 0; }
body { font: 11pt/1.4 serif; color: #111; background: white; }
* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
pre { font: 10pt/1.35 monospace; white-space: pre; tab-size: 8; }
.classic-native-ascii { display: block; white-space: pre; font-family: monospace; font-variant-ligatures: none; tab-size: 8; }
'''
RENDER_VERSION = 1


def digest(body):
    return hashlib.sha256(body if isinstance(body, bytes) else body.encode()).hexdigest()


def git_blob(body):
    return hashlib.sha1(b'blob ' + str(len(body)).encode() + b'\0' + body).hexdigest()


def input_path(output, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError('A classic source needs a relative retained input path.')
    path = (output / relative).resolve()
    if not path.is_relative_to((output / 'inputs').resolve()):
        raise ValueError('A classic source must remain within corpus inputs.')
    return path


@lru_cache(maxsize=16)
def parsed_snapshot(commit_body, tree_body, index_body):
    commit, tree = json.loads(commit_body), json.loads(tree_body)
    root_sha = commit['commit']['tree']['sha']
    if tree.get('truncated') or tree['sha'] not in (root_sha, commit['sha']):
        raise ValueError('The repository snapshot needs its complete matching Git tree.')
    entries = {entry['path']: entry for entry in tree['tree']}
    if len(entries) != len(tree['tree']) or entries.get('list.html', {}).get('sha') != git_blob(index_body):
        raise ValueError('The classic problem index differs from its repository Git blob.')
    # GitHub may echo the requested commit SHA in a recursive tree response.
    # Rebuild every native Git tree object instead of trusting that API label.
    children = {}
    for entry in tree['tree']:
        children.setdefault(posixpath.dirname(entry['path']), []).append(entry)
    for directory, expected in [('', root_sha), *[(p, e['sha']) for p, e in entries.items() if e['type'] == 'tree']]:
        members = sorted(children.get(directory, []), key=lambda e:
                         (posixpath.basename(e['path']) + ('/' if e['type'] == 'tree' else '')).encode())
        raw = b''.join(e['mode'].lstrip('0').encode() + b' ' + posixpath.basename(e['path']).encode()
                       + b'\0' + bytes.fromhex(e['sha']) for e in members)
        if hashlib.sha1(b'tree ' + str(len(raw)).encode() + b'\0' + raw).hexdigest() != expected:
            raise ValueError('The recursive snapshot does not reconstruct the committed Git tree objects.')
    soup = BeautifulSoup(index_body, 'html5lib')
    index = {}
    for row in soup.select('tr'):
        cells = row.select('td')
        if len(cells) >= 2 and (link := cells[0].select_one('a[href]')):
            index.setdefault(link['href'], []).append(cells[1].get_text(' ', strip=True))
    return commit, entries, index


def snapshot(output, spec):
    repo = spec['repository']
    revision = repo.get('revision', '')
    if repo.get('url') != REPOSITORY or not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('The classic adapter requires an explicitly pinned archive repository.')
    directory = input_path(output, repo['snapshot_path'])
    blobs = []
    for name in ('commit.json', 'tree.json', 'list.html'):
        body = (directory / name).read_bytes()
        if digest(body) != repo.get(name + '_sha256'):
            raise ValueError('The retained repository snapshot metadata changed.')
        blobs.append(body)
    commit, entries, index = parsed_snapshot(*blobs)
    if commit['sha'] != revision or commit.get('html_url') != REPOSITORY + '/commit/' + revision:
        raise ValueError('The repository commit identity differs from its binding.')
    member = spec.get('file', '')
    if not re.fullmatch(r'p/[1-9]\d*\.html', member):
        raise ValueError('The classic statement needs a safe native problem-file path.')
    body = (directory / member).read_bytes()
    if entries.get(member, {}).get('type') != 'blob' or entries[member]['sha'] != git_blob(body):
        raise ValueError('The retained native statement differs from its Git blob.')
    url = 'https://raw.githubusercontent.com/Ruanxingzhi/bzojch/' + revision + '/' + member
    return directory, entries, index, body, url, commit['commit']['tree']['sha']


def signature(node):
    """Preserve DOM text, whitespace, native attributes, and element order."""
    if isinstance(node, Comment):
        return None
    if isinstance(node, NavigableString):
        return str(node)
    attributes = {k: ' '.join(v) if isinstance(v, list) else v for k, v in node.attrs.items()}
    return [node.name, sorted(attributes.items()),
            [value for child in node.children if (value := signature(child)) is not None]]


def title_without_translation(title):
    value = unicodedata.normalize('NFKC', title)
    value = re.sub(r'\s*\([^()]*[\u3400-\u9fff][^()]*\)\s*$', '', value)
    return re.split(r'[\u3400-\u9fff]', value, maxsplit=1)[0].strip()


def classic_edition(contest):
    try:
        return edition(contest)
    except ValueError:
        match = re.fullmatch(r'USACO (20\d\d) (Special Chinese|Special Holiday|Holiday Bonus) Contest \((Gold)\)',
                             contest['title'])
        if (not match or contest.get('contestLabel') != match[2]
                or contest['category'][-1] != 'Gold Division'
                or 'USA Computing Olympiad (USACO)' not in contest['category']):
            raise ValueError('The historical catalog edition needs a supported explicit title, label and division.')
        allowed_years = {int(match[1])}
        if match[2] == 'Special Chinese':
            allowed_years.add(int(match[1]) + 1)
        if int(contest['year']) not in allowed_years:
            raise ValueError('The special contest calendar and catalog season years disagree.')
        return match[1], match[2], 'gold'


def native_parts(body, member, index, problem, contest, contests, problems, raster_review=None):
    soup = BeautifulSoup(body, 'html5lib')
    headers = soup.select('.content-header > .container')
    cards = soup.select('section.content-inner .card-inner')
    if len(headers) != 1 or len(cards) != 1 or not headers[0].select_one('h1.content-heading'):
        raise ValueError('The native archive needs one problem header and one statement card.')
    header, card = headers[0], cards[0]
    native_title = header.select_one('h1.content-heading').get_text(' ', strip=True)
    identity = re.fullmatch(r'(\d+)[:：](.*)', soup.title.get_text(' ', strip=True) if soup.title else '')
    if (not identity or identity[1] + '.html' != Path(member).name
            or identity[2].strip() != native_title or index.get(member) != [native_title]):
        raise ValueError('The file, document title, visible title and native index disagree.')
    declared = re.fullmatch(r'\[usaco(20\d\d)\s+([A-Za-z]+)\](.+)', native_title, re.I)
    year, label, division = classic_edition(contest)
    labels = MONTHS.get(declared[2].lower()) if declared else None
    labels = labels if isinstance(labels, tuple) else (labels,)
    if not declared or declared[1] != year or label not in labels:
        raise ValueError('The classic source belongs to a different calendar year or contest month.')
    if normalized(title_without_translation(declared[3])) != normalized(problem['title']):
        raise ValueError('The classic source title does not identify the catalog problem.')
    if not any(row['problemId'] == problem['id'] for row in contest['problems']):
        raise ValueError('The classic source has no matching catalog membership.')
    headings = card.select('h3')
    if [h.get_text(' ', strip=True) for h in headings] != HEADINGS:
        raise ValueError('The classic statement has missing, reordered or additional native sections.')
    sections, section_images = [], {}
    for heading in headings:
        nodes = []
        for node in heading.next_siblings:
            if getattr(node, 'name', None) == 'h3':
                break
            nodes.append(node)
        text = ''.join(node.get_text() if hasattr(node, 'get_text') else str(node) for node in nodes).strip()
        sections.append({'heading': heading.get_text(), 'text': text,
                         'native_HTML_sha256': digest(''.join(str(n) for n in nodes))})
        section_images[heading.get_text()] = [image['src'] for node in nodes
            for image in ([node] if getattr(node, 'name', None) == 'img' else node.select('img') if hasattr(node, 'select') else [])]
    missing = [s['heading'] for s in sections[:5] if not s['text'] or
               re.fullmatch(r'没有写明(?:题目描述|输入|输出|样例输入|样例输出)', s['text'])]
    covered_images = []
    if missing:
        required = {'source_sha256', 'sections', 'native_image_sha256', 'review_note'}
        if (not isinstance(raster_review, dict)
                or set(raster_review) not in (required, required | {'source_section_coverage'})
                or raster_review.get('source_sha256') != digest(body) or raster_review.get('sections') != missing
                or not isinstance(raster_review.get('review_note'), str) or not raster_review['review_note'].strip()
                or not raster_review.get('native_image_sha256')):
            raise ValueError('The classic source lacks complete description, input, output or samples.')
        for heading in missing:
            references = section_images[heading]
            if not references:
                coverage = raster_review.get('source_section_coverage', {}).get(heading, {})
                sections_by_name = {s['heading']: s for s in sections}
                native = sections_by_name.get(coverage.get('native_heading'))
                if (not native or not coverage.get('native_label') or coverage['native_label'] not in native['text']
                        or coverage.get('native_section_HTML_sha256') != native['native_HTML_sha256']):
                    raise ValueError('The raster review does not identify a complete native source section.')
                references = section_images[native['heading']]
            if not references:
                raise ValueError('The classic source lacks complete description, input, output or samples.')
            covered_images.extend(references)
    elif raster_review:
        raise ValueError('A raster text review does not identify any missing native text sections.')
    source_label = sections[-1]['text']
    published_division = source_label.lower() if source_label.lower() in ('bronze', 'silver', 'gold') else None
    if published_division and published_division != division:
        raise ValueError('The classic source explicitly names a different contest division.')
    if not published_division:
        for other in contests.values():
            try:
                other_edition = classic_edition(other)
            except ValueError:
                continue
            if other_edition[:2] == (year, label) and other_edition[2] != division:
                if any(normalized(problems[p['problemId']]['title']) == normalized(problem['title'])
                       and p['problemId'] != problem['id'] for p in other['problems']):
                    raise ValueError('This native source needs division evidence for distinct same-title tasks.')
    for part in (header, card):
        if part.select('script, style, svg, canvas, iframe, object, embed, video, audio, form'):
            raise ValueError('The classic source contains media or active content needing separate review.')
        if any(name.lower().startswith('on') for node in part.find_all(True) for name in node.attrs):
            raise ValueError('The classic source has non-statement event attributes needing review.')
    detail = {'native_title': native_title, 'native_problem_id': identity[1],
        'calendar_year': year, 'contest_label': label, 'catalog_division': division,
        'published_division': published_division, 'source_label': source_label}
    if missing:
        detail.update(raster_text_sections=missing,
                      raster_text_figure_references=sorted(set(covered_images)))
    return header, card, sections, detail


def image_record(body, member, relative, ordinal, node, revision):
    with Image.open(BytesIO(body)) as image:
        image.load()
        if getattr(image, 'n_frames', 1) != 1:
            raise ValueError('Animated source figures require an explicit animation review.')
        rgba = image.convert('RGBA')
        if rgba.getchannel('A').getextrema() != (255, 255):
            raise ValueError('A nonopaque HTML figure needs an alpha-aware derived-PDF review.')
        extension = {'GIF': '.gif', 'PNG': '.png', 'JPEG': '.jpg'}.get(image.format)
        if not extension:
            raise ValueError('The native figure format needs a separate rendering profile.')
        pixels = image.convert('RGB').tobytes()
        width, height = image.size
        metadata = {'native_format': image.format, 'native_width': width, 'native_height': height,
                    'native_RGB_sha256': digest(pixels), 'native_RGBA_sha256': digest(rgba.tobytes())}
    fingerprint = digest(body)
    return {'kind': 'image', 'path': '../assets/' + fingerprint + extension, 'sha256': fingerprint,
        'source_url': 'https://raw.githubusercontent.com/Ruanxingzhi/bzojch/' + revision + '/' + relative,
        'locator': {'ordinal': ordinal, 'statement_file': member, 'repository_file': relative,
                    'literal_src': node['src'], 'git_blob_sha1': git_blob(body)},
        'alt': node.get('alt', ''), **metadata}


def preserve_literal_regions(parts, reviews):
    before = ''.join(part.get_text() for part in parts)
    for review in reviews:
        text = review.get('text', '')
        if (set(review) != {'text', 'sha256', 'review_note'} or digest(text) != review.get('sha256')
                or not isinstance(review.get('review_note'), str) or not review['review_note'].strip()
                or len([line for line in text.splitlines() if line.strip()]) < 2
                or not re.fullmatch(r'[\x09\x0a\x20-\x7e]+', text)):
            raise ValueError('A literal ASCII region needs its exact original text, hash and layout review.')
        nodes = [node for part in parts for node in part.find_all(string=True)
                 if not isinstance(node, Comment) and not node.find_parent(['pre', 'code']) and text in str(node)]
        if len(nodes) != 1 or str(nodes[0]).count(text) != 1:
            raise ValueError('A literal ASCII region does not identify one original source-text range.')
        prefix, suffix = str(nodes[0]).split(text, 1)
        span = BeautifulSoup('', 'html.parser').new_tag('span', attrs={'class': 'classic-native-ascii'})
        span.string = text
        nodes[0].replace_with(*([NavigableString(prefix)] if prefix else []), span,
                              *([NavigableString(suffix)] if suffix else []))
    if ''.join(part.get_text() for part in parts) != before:
        raise ValueError('Literal layout preservation changed original source characters.')


def statement(output, spec, problem, contest, contests, problems):
    directory, entries, index, body, url, root_sha = snapshot(output, spec)
    note = spec.get('review_note', '')
    if not isinstance(note, str) or not note.strip():
        raise ValueError('A classic statement needs an explicit source identity review note.')
    header, card, sections, identity = native_parts(body, spec['file'], index, problem, contest, contests, problems,
                                                   spec.get('raster_text_review'))
    parts = [copy.deepcopy(header), copy.deepcopy(card)]
    if spec.get('literal_layout_reviews'):
        preserve_literal_regions(parts, spec['literal_layout_reviews'])
    assets, contents = [], {}
    revision = spec['repository']['revision']
    for ordinal, node in enumerate((n for part in parts for n in part.select('img')), 1):
        literal = node['src']
        if not re.fullmatch(r'\.\./file/[1-9]\d*_\d+\.jpg', literal):
            raise ValueError('The classic statement references a figure outside its pinned archive.')
        relative = posixpath.normpath(posixpath.join(posixpath.dirname(spec['file']), literal))
        data = (directory / relative).read_bytes()
        if entries.get(relative, {}).get('type') != 'blob' or entries[relative]['sha'] != git_blob(data):
            raise ValueError('The retained native figure differs from its repository Git blob.')
        asset = image_record(data, spec['file'], relative, ordinal, node, revision)
        node['src'] = asset['path']
        assets.append(asset)
        contents[asset['path']] = data
    if identity.get('raster_text_sections'):
        fingerprints = sorted({a['sha256'] for a in assets
                               if a['locator']['literal_src'] in identity['raster_text_figure_references']})
        if fingerprints != spec['raster_text_review']['native_image_sha256']:
            raise ValueError('The raster text completeness review identifies different source figures.')
    # HTML5 removes one initial LF in pre/listing. Duplicate that LF during
    # serialization so reparsing preserves the already parsed native text.
    expected_parts = [signature(part) for part in parts]
    serialized = []
    for part in parts:
        for pre in part.select('pre, listing, textarea'):
            if pre.contents and isinstance(pre.contents[0], NavigableString) and pre.contents[0].startswith('\n'):
                pre.contents[0].replace_with('\n' + str(pre.contents[0]))
        serialized.append(str(part))
    fragment = '<div class="classic-bzoj-source">' + ''.join(serialized) + '</div>'
    markdown = fragment.replace('\n', '&#10;') + '\n'
    parsed = BeautifulSoup(markdown, 'html5lib').select_one('.classic-bzoj-source')
    if [signature(p) for p in parsed.find_all(recursive=False)] != expected_parts:
        raise ValueError('Native HTML serialization changed its DOM or sample whitespace.')
    visible = header.get_text() + card.get_text()
    language = 'zh' if len(re.findall(r'[\u3400-\u9fff]', visible)) > len(re.findall(r'[A-Za-z]', visible)) else 'en'
    if spec.get('language_review'):
        language_review = spec['language_review']
        if (set(language_review) != {'language', 'review_note'} or language_review['language'] not in ('en', 'zh')
                or not isinstance(language_review['review_note'], str) or not language_review['review_note'].strip()):
            raise ValueError('A primary source-language override needs an explicit review.')
        language = language_review['language']
    document_language = header.find_parent('html').get('lang', '')
    binding = {'version': 1, 'repository': spec['repository'], 'file': spec['file'],
        'source_url': url, 'source_sha256': digest(body), 'git_blob_sha1': git_blob(body),
        'verified_Git_root_tree_sha1': root_sha,
        'catalog_problem_id': problem['id'], 'contest_id': contest['id'], **identity,
        'header_HTML_sha256': digest(str(header)), 'card_HTML_sha256': digest(str(card)),
        'native_sections': sections, 'native_DOM_sha256': digest(json.dumps(expected_parts, ensure_ascii=False)),
        'language': language, 'native_document_language': document_language,
        'source_representation': 'native HTML in Markdown with unchanged styles, samples and source image bytes',
        'review_note': note, 'mirror_hosting_does_not_establish_original_authorship': True}
    if spec.get('raster_text_review'):
        binding['raster_text_review'] = spec['raster_text_review']
    if spec.get('language_review'):
        binding['language_review'] = spec['language_review']
    if spec.get('literal_layout_reviews'):
        binding['literal_layout_reviews'] = spec['literal_layout_reviews']
        binding['source_representation'] = 'native HTML in Markdown with retained text/styles/images and explicitly reviewed literal ASCII layout spans'
    return {'body': body, 'url': url, 'markdown': markdown, 'assets': assets, 'asset_bytes': contents,
            'binding': binding, 'visible_text': visible, 'native_parts': [header, card]}


def visible(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text)
                   if not c.isspace() and unicodedata.category(c) != 'Cf')


def verify_pdf(document, selected):
    if len(document) != 1 or not document.is_pdf or document.needs_pass:
        raise ValueError('A classic statement requires one bounded uninterrupted PDF page.')
    page = document[0]
    if visible(page.get_text()) != visible(selected['visible_text']):
        raise ValueError('The derived PDF changed native visible text or its reading order.')
    bounds = page.rect + (-.1, -.1, .1, .1)
    for block in page.get_text('dict')['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                if not bounds.contains(fitz.Rect(span['bbox'])):
                    raise ValueError('The derived native statement clips a text span.')
    actual = page.get_image_info(xrefs=True)
    expected = selected['assets']
    if Counter((a['native_width'], a['native_height']) for a in expected) != Counter((a['width'], a['height']) for a in actual):
        raise ValueError('The derived PDF changed native figure dimensions or placement counts.')
    source_pixels = Counter((a['native_width'], a['native_height'], a['native_RGB_sha256']) for a in expected)
    pdf_pixels = Counter()
    for item in actual:
        if not item['xref'] or not bounds.contains(fitz.Rect(item['bbox'])):
            raise ValueError('The derived PDF clips or cannot identify a native figure.')
        pixmap = fitz.Pixmap(document, item['xref'])
        if pixmap.alpha:
            raise ValueError('An unexpected image alpha channel needs separate review.')
        if pixmap.colorspace != fitz.csRGB:
            pixmap = fitz.Pixmap(fitz.csRGB, pixmap)
        pdf_pixels[(pixmap.width, pixmap.height, digest(pixmap.samples))] += 1
    if source_pixels != pdf_pixels:
        raise ValueError('The derived PDF changed original figure RGB samples.')
    source_links = Counter(a['href'] for part in selected['native_parts'] for a in part.select('a[href]'))
    if source_links != Counter(link['uri'] for link in page.get_links() if link.get('uri')):
        raise ValueError('The derived PDF changed a native source or credit link.')
    return {'source_visible_characters_checked': len(visible(selected['visible_text'])),
            'native_figure_placements_pixel_checked': len(actual), 'uninterrupted_PDF_pages': 1}


def validate_review(output, prefix, review, problem, contests, problems):
    binding = review.get('source_binding', {})
    if (review.get('source_family') != FAMILY or review.get('method') != 'html'
            or review.get('judge') != 'qoj' or review.get('judge_url') != problem['link'].get('qoj')
            or review.get('contest_id') not in contests or review.get('render_version') != RENDER_VERSION
            or review.get('renderer_CSS_sha256') != digest(CSS)):
        raise ValueError('The classic statement has no valid catalog or rendering binding.')
    spec = {key: binding[key] for key in ('repository', 'file', 'review_note')}
    if binding.get('raster_text_review'):
        spec['raster_text_review'] = binding['raster_text_review']
    if binding.get('language_review'):
        spec['language_review'] = binding['language_review']
    if binding.get('literal_layout_reviews'):
        spec['literal_layout_reviews'] = binding['literal_layout_reviews']
    selected = statement(output, spec, problem, contests[review['contest_id']], contests, problems)
    locator = {'selector': SELECTOR, 'native_problem_id': binding['native_problem_id'],
               'revision': binding['repository']['revision'], 'file': binding['file']}
    if (binding != selected['binding'] or review.get('url') != selected['url']
            or review.get('locator') != locator or review.get('language') != binding['language']
            or review.get('assets') != selected['assets']):
        raise ValueError('The classic native source, identity, styles or image binding changed.')
    if binding.get('raster_text_sections') and not review.get('issues'):
        raise ValueError('Native raster text still needs an editable Markdown transcription review.')
    for extension in ('html', 'md', 'pdf'):
        data = prefix.with_suffix('.' + extension).read_bytes()
        if digest(data) != review.get(extension + '_sha256'):
            raise ValueError('The reviewed classic statement bytes changed.')
    if prefix.with_suffix('.html').read_bytes() != selected['body'] or prefix.with_suffix('.md').read_text() != selected['markdown']:
        raise ValueError('The reviewed Markdown no longer preserves its native source DOM.')
    converted = subprocess.run(['pandoc', '--from', 'gfm-tex_math_gfm', '--to', 'html', '--preserve-tabs'],
                               input=selected['markdown'], text=True, capture_output=True, check=True)
    native = BeautifulSoup(selected['markdown'], 'html5lib').select_one('.classic-bzoj-source')
    parsed = BeautifulSoup(converted.stdout, 'html5lib').select_one('.classic-bzoj-source')
    if converted.stderr or not parsed or signature(native) != signature(parsed):
        raise ValueError('Markdown parsing changed native styles, samples or figure placement.')
    for asset in selected['assets']:
        path = (output / 'problems' / asset['path']).resolve()
        if not path.is_relative_to((output / 'assets').resolve()) or digest(path.read_bytes()) != asset['sha256']:
            raise ValueError('The original native figure bytes changed or are unavailable.')
    if (not isinstance(review.get('issues'), list) or not isinstance(review.get('visual_review'), dict)
            or review['visual_review'].get('source_DOM_sha256') != binding['native_DOM_sha256']
            or not review['visual_review'].get('source_and_Markdown_DOM_and_preformatted_geometry_match')):
        raise ValueError('The classic source needs its explicit browser DOM and sample-geometry review.')
    with fitz.open(prefix.with_suffix('.pdf')) as document:
        return verify_pdf(document, selected)
