"""Convert saved official USACO pages to checked Markdown and rendered PDFs."""

import argparse
import base64
from collections import Counter
import hashlib
import html
from html.entities import html5 as HTML5_ENTITIES
import json
import mimetypes
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup, NavigableString
import fitz
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import (  # noqa: E402
    DEFAULT_OUTPUT, json_text, read_json, write_file,
)
from catalog.usaco_official import normalize, official_url  # noqa: E402
from corpus.sources.usaco_corpus_sources import archive_binding  # noqa: E402

HTML = 'html+tex_math_dollars-native_divs-native_spans'
MARKDOWN = 'gfm-tex_math_gfm'
MAX_SOURCE_SIZE = 16 * 1024 * 1024
RENDER_VERSION = 9
SOURCE_MARKUP_VERSION = 1
TEX_GRAPHICS = re.compile(r'\\(?:hline|cline|boxed|fbox|cancel|xcancel|bcancel|enclose)\b|\\begin\{array\}\{[^}]*\|')


HTML5_NAMES = {name.rstrip(';') for name in HTML5_ENTITIES}
BARE_NAMES = tuple(name for name in HTML5_ENTITIES if not name.endswith(';'))


def source_markup(body):
    """Return page markup that Beautiful Soup reads as a browser would.

    Beautiful Soup can guess windows-1252 for a UTF-8 page that has only a few
    non-ASCII characters. It also expands every known entity name without a
    semicolon, so C++ such as &order[i] loses its text; browsers do this only
    for the legacy names in the HTML standard.
    """
    def escape(match):
        name = match[2].decode('ascii') if match[2] else ''
        if name not in HTML5_NAMES or name.startswith(BARE_NAMES):
            return match[0]
        return b'&amp;' + match[2]

    markup = re.sub(rb'(?is)<(script|style)\b.*?</\1\s*>|&([A-Za-z][A-Za-z0-9]*)(?![A-Za-z0-9;])', escape, body)
    try:
        return markup.decode('utf-8-sig')
    except UnicodeDecodeError:
        return markup


def misread_source(body):
    """Check a page imported before source_markup for text that it changes."""
    markup = source_markup(body)
    if body.isascii() and markup == body.decode('ascii'):
        return False
    return BeautifulSoup(body, 'html.parser').get_text() != BeautifulSoup(markup, 'html.parser').get_text()


def legacy_mathjax_text(body):
    """MathJax 2 treats text-mode content literally, including underscores."""
    for script in BeautifulSoup(body, 'html.parser').select('script[src]'):
        url = urlsplit(script['src'])
        if (url.hostname == 'cdn.mathjax.org'
                and re.fullmatch(r'/mathjax/(?:latest|2(?:\.\d+)*)/MathJax\.js', url.path)):
            return True
        if (url.hostname == 'cdnjs.cloudflare.com'
                and re.fullmatch(r'/ajax/libs/mathjax/2(?:\.\d+)*/MathJax\.js', url.path)):
            return True
    return False


def organizer_url(url):
    if not isinstance(url, str):
        return False
    parsed = urlsplit(url)
    return (parsed.scheme == 'https' and parsed.netloc in ('usaco.org', 'www.usaco.org'))


def figure_download_url(url):
    parsed = urlsplit(url)
    if parsed.scheme == 'https' and parsed.netloc == 'latex.codecogs.com' and parsed.path == '/gif.latex':
        return url
    if parsed.scheme not in ('http', 'https') or parsed.netloc not in ('usaco.org', 'www.usaco.org'):
        raise ValueError(f'Unexpected image source {url}.')
    return parsed._replace(scheme='https', netloc='usaco.org').geturl()


class SourceCache:
    def __init__(self, directory, download):
        self.directory = directory
        self.download = download
        self.session = requests.Session() if download else None
        self.next_request = 0

    def close(self):
        if self.session:
            self.session.close()

    def read(self, url, basename, *, figure=False):
        if not official_url(url) and not (figure and url == figure_download_url(url)):
            raise ValueError(f'Expected an official USACO URL: {url}.')
        if self.download:
            key = hashlib.sha256(url.encode()).hexdigest()
            path = self.directory / key
        else:
            path = self.directory / basename
        if path.is_file() or not self.download:
            return path.read_bytes()
        time.sleep(max(0, self.next_request - time.monotonic()))
        try:
            with self.session.get(url, stream=True, timeout=(8, 20)) as response:
                response.raise_for_status()
                if not organizer_url(response.url) and not (
                    figure and urlsplit(response.url).netloc == urlsplit(url).netloc
                ):
                    raise ValueError(f'Unexpected download destination for {url}.')
                body = bytearray()
                for chunk in response.iter_content(64 * 1024):
                    body.extend(chunk)
                    if len(body) > MAX_SOURCE_SIZE:
                        raise ValueError(f'Official source exceeds the download limit: {url}.')
        finally:
            self.next_request = time.monotonic() + 0.25
        if not body:
            raise ValueError(f'Empty download from {url}.')
        write_file(path, body, keep=True)
        return bytes(body)


def pandoc(content, source, target, *options):
    run = subprocess.run(
        ['pandoc', '--from', source, '--to', target, '--wrap=none', '--preserve-tabs', *options],
        input=content, text=True, capture_output=True, check=True,
    )
    if run.stderr:
        raise ValueError(f'Pandoc reported a conversion problem: {run.stderr.strip()}')
    return run.stdout


def comparable(value, *, from_html):
    if isinstance(value, list):
        return [comparable(item, from_html=from_html) for item in value]
    if not isinstance(value, dict):
        return value
    kind = value['t']
    if kind == 'SoftBreak':
        return {'t': 'Space'}
    if kind == 'Header':
        level, _, text = value['c']
        value = {'t': kind, 'c': [level, ['', [], []], text]}
    if kind == 'Image':
        (name, classes, attributes), alt, target = value['c']
        value = {'t': kind, 'c': [[name, classes, sorted(attributes)], alt, target]}
    if kind == 'CodeBlock':
        _, text = value['c']
        value = {'t': kind, 'c': [['', [], []], text]}
    if kind == 'OrderedList':
        (start, style, delimiter), items = value['c']
        if style['t'] == 'DefaultStyle':
            style = {'t': 'Decimal'}
        if delimiter['t'] == 'DefaultDelim':
            delimiter = {'t': 'Period'}
        value = {'t': kind, 'c': [[start, style, delimiter], items]}
    if kind == 'RawBlock' and value['c'][0] == 'html':
        blocks = json.loads(pandoc(value['c'][1], HTML, 'json'))['blocks']
        if len(blocks) == 1 and blocks[0]['t'] != 'RawBlock':
            return comparable(blocks[0], from_html=True)
    if kind == 'Plain':
        value = {**value, 't': 'Para'}
    return {key: comparable(item, from_html=from_html) for key, item in value.items()}


def source_fragment(body, url, title, role, inputs, output, division=None):
    body = source_markup(body)
    html_page = BeautifulSoup(body, 'html.parser')
    source_heading = ''
    if role == 'statement':
        node = html_page.select_one('#probtext-text')
        headings = [item.get_text(' ', strip=True) for item in html_page.select('h2')]
        source_titles = [re.sub(r'^Problem \d+\.\s*', '', item) for item in headings
                         if re.match(r'^Problem \d+\.\s*', item)]
        qualified_title = {normalize(title)}
        if division and any(division.casefold() in item.casefold() for item in headings):
            qualified_title.add(normalize(re.sub(rf'\s*\({re.escape(division)}\)$', '', title, flags=re.I)))
        if not any(normalize(item) in qualified_title for item in source_titles):
            query = parse_qs(urlsplit(url).query)
            declared = set(re.findall(
                r'index\.php\?page=viewproblem2&cpid=(\d+)&lang=',
                '\n'.join(script.get_text() for script in html_page.find_all('script')),
            ))
            if len(source_titles) != 1 or query.get('page') != ['viewproblem2'] or set(query.get('cpid', [])) != declared or len(declared) != 1:
                raise ValueError(f'The saved statement does not show the expected title or task ID for {url}.')
            source_heading = f'<h3>{html.escape(source_titles[0])}</h3>'
    else:
        node = html_page.body
        if node is None and html_page.html and html_page.title and html_page.title.get_text(strip=True) == 'Contest Results':
            node = BeautifulSoup(body, 'lxml').body
    if not node or not node.get_text(strip=True):
        raise ValueError(f'No source content in {url}.')
    for frame in node.select('iframe[src]'):
        media_url = urljoin(url, frame['src'])
        if urlsplit(media_url).hostname not in ('www.youtube.com', 'www.youtube-nocookie.com', 'youtube.com'):
            raise ValueError(f'Unsupported embedded media in {url}.')
        link = html_page.new_tag('a', href=media_url)
        link.string = frame.get('title') or 'Video'
        paragraph = html_page.new_tag('p')
        paragraph.append(link)
        frame.replace_with(paragraph)

    def read_image(original):
        name = Path(urlsplit(original).path).name
        if not name:
            raise ValueError(f'Unexpected image source in {url}.')
        destination = figure_download_url(original)
        data = inputs.read(destination, name, figure=True)
        extension = Path(name).suffix.lower()
        if urlsplit(destination).netloc == 'latex.codecogs.com':
            extension = '.gif'
        return data, extension, Path(name).stem.replace('_', ' ')

    fragment, assets = statement_fragment(node, url, read_image, output)
    return source_heading + fragment, assets


def statement_fragment(node, url, read_image, output):
    for element in node.select('script, style'):
        element.decompose()
    for pre in node.find_all('pre'):
        first = pre.contents[0] if pre.contents else None
        if isinstance(first, NavigableString):
            visible_text = str(first).replace('\r\n', '\n').removeprefix('\n')
            if visible_text != first:
                first.replace_with(visible_text)
    for element in node.select('.math'):
        math = element.get_text().strip()
        for delimiter in ('$$', '$'):
            if math.startswith(delimiter) and math.endswith(delimiter):
                tex = math[len(delimiter):-len(delimiter)].strip()
                element.replace_with(delimiter + tex + delimiter)
                break
    assets = {}
    for ordinal, image in enumerate(node.select('img'), start=1):
        original = urljoin(url, image['src'])
        data, extension, fallback = read_image(original)
        with fitz.open(stream=data) as document:
            if document.is_pdf or document.page_count != 1:
                raise ValueError(f'Unexpected image format for {original}.')
        digest = hashlib.sha256(data).hexdigest()
        asset = digest + extension
        write_file(output / 'assets' / asset, data, keep=True)
        image['src'] = f'../assets/{asset}'
        image['alt'] = image.get('alt') or fallback or f'그림 {ordinal}'
        image.attrs.pop('width', None)
        image.attrs.pop('height', None)
        asset_record = assets.setdefault(image['src'], {'data': data, 'locations': []})
        asset_record['locations'].append({
            'kind': 'image', 'path': image['src'], 'sha256': digest, 'source_url': original,
            'locator': {'ordinal': ordinal}, 'alt': image['alt'],
        })
    for link in node.select('a[href]'):
        link['href'] = urljoin(url, link['href'])
    return node.decode_contents(), assets


class CodeBlockLocationError(ValueError):
    """A source code block needs HTML to retain its table or list location."""


def checked_markdown(fragment, url):
    document = json.loads(pandoc(fragment, HTML, 'json'))
    expected = comparable(document['blocks'], from_html=True)
    try:
        markdown = markdown_with_code(document)
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
    except CodeBlockLocationError:
        actual = None
    if not expected:
        raise ValueError(f'The source has no statement blocks in {url}.')
    if expected == actual:
        return markdown
    blocks = []
    for block in document['blocks']:
        one = {**document, 'blocks': [block]}
        expected_block = comparable([block], from_html=True)
        try:
            converted = markdown_with_code(one)
            actual_block = comparable(json.loads(pandoc(converted, MARKDOWN, 'json'))['blocks'], from_html=False)
        except CodeBlockLocationError:
            actual_block = None
        if expected_block != actual_block:
            html_document = transform_math(one)
            converted = html_block(html_document)
            actual_block = comparable(json.loads(pandoc(converted, HTML, 'json'))['blocks'], from_html=True)
            if expected_block != actual_block:
                raise ValueError(f'HTML fallback changed a source block in {url}.')
        blocks.append(converted.strip('\n'))
    markdown = '\n\n'.join(blocks) + '\n'
    actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
    if expected != actual:
        # Explicit block containers keep adjacent lists and bare HTML text distinct.
        blocks = [html_block(transform_math({**document, 'blocks': [block]})) for block in document['blocks']]
        markdown = '\n'.join(blocks)
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
        if expected != actual:
            raise ValueError(f'Markdown changed the source blocks in {url}.')
    return markdown


def protect_image_paragraphs(document):
    def contains_image(value):
        if isinstance(value, list):
            return any(contains_image(item) for item in value)
        return isinstance(value, dict) and (value.get('t') == 'Image'
                                            or any(contains_image(item) for item in value.values()))

    def protect(value):
        if isinstance(value, list):
            return [protect(item) for item in value]
        if not isinstance(value, dict):
            return value
        converted = {key: protect(item) for key, item in value.items()}
        if converted.get('t') in ('Para', 'Plain') and contains_image(converted['c']):
            # Tight-list HTML otherwise folds an image paragraph into the text
            # before it. A block container retains that source boundary.
            paragraph = {**converted, 't': 'Para'}
            return {'t': 'Div', 'c': [['', ['corpus-paragraph'], []], [paragraph]]}
        return converted

    return protect(document)


def html_block(document):
    body = pandoc(json.dumps(html_code_newlines(protect_image_paragraphs(document))),
                  'json', html_format(document)).replace('\n', '&#10;')
    return f'<div>\n{body}\n</div>\n'


def html_format(document):
    # The HTML5 writer changes these live layout attributes into inert data-*
    # attributes. HTML4 retains both the original attributes and genuine data-*.
    legacy = {'cellpadding', 'cellspacing', 'valign', 'border', 'rules', 'frame', 'align', 'bgcolor'}

    def has_legacy(value):
        if isinstance(value, list):
            if len(value) == 2 and isinstance(value[0], str) and value[0] in legacy and isinstance(value[1], str):
                return True
            return any(has_legacy(item) for item in value)
        return isinstance(value, dict) and any(has_legacy(item) for item in value.values())

    return 'html4' if has_legacy(document) else 'html'


def html_code_newlines(value):
    """Restore the terminal newline omitted by Pandoc's code-block model."""
    if isinstance(value, list):
        return [html_code_newlines(item) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get('t') == 'CodeBlock':
        attributes, text = value['c']
        return {**value, 'c': [attributes, text + '\n']}
    return {key: html_code_newlines(item) for key, item in value.items()}


def transform_math(value):
    if isinstance(value, list):
        return [transform_math(item) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get('t') == 'Math':
        kind, text = value['c']
        delimiter = '$$' if kind['t'] == 'DisplayMath' else '$'
        return {'t': 'RawInline', 'c': ['html', delimiter + html.escape(text, quote=False) + delimiter]}
    return {key: transform_math(item) for key, item in value.items()}


def markdown_with_code(document):
    blocks = {}

    def replace(value):
        if isinstance(value, list):
            return [replace(item) for item in value]
        if not isinstance(value, dict):
            return value
        if value.get('t') == 'CodeBlock':
            _, text = value['c']
            marker = f'CorpusCode{len(blocks)}{hashlib.sha256(text.encode()).hexdigest()}'
            blocks[marker] = text
            return {'t': 'Para', 'c': [{'t': 'Str', 'c': marker}]}
        return {key: replace(item) for key, item in value.items()}

    markdown = pandoc(json.dumps(replace(document)), 'json', MARKDOWN)
    for marker, text in blocks.items():
        if markdown.count(marker) != 1:
            raise ValueError('The converted Markdown lost a code block location.')
        fence = '`' * max(3, 1 + max((len(run) for run in re.findall(r'`+', text)), default=0))
        # Pandoc preserves the containing list's indentation around the marker.
        pattern = re.compile(r'^([ \t>]*?)' + marker + r'$', re.M)
        match = pattern.search(markdown)
        if not match:
            raise CodeBlockLocationError('Code block location is outside a standalone Markdown line.')
        prefix = match[1]
        lines = [fence, *text.split('\n'), fence]
        replacement = '\n'.join(prefix + line for line in lines)
        markdown = markdown[:match.start()] + replacement + markdown[match.end():]
    return markdown


def render_pdf(browser, title, markdown, assets, language='en', mathjax=None, source_issues=None,
               renderer_info=None, include_title=True, preserve_preformatted=False, allow_wide_preformatted=False,
               legacy_text=False):
    use_mathjax = False
    document = json.loads(pandoc(markdown, MARKDOWN, 'json'))
    document = expand_html_blocks(document)
    render_source = json.dumps(html_code_newlines(protect_image_paragraphs(document)))
    def needs_svg(value):
        if isinstance(value, list):
            return any(needs_svg(item) for item in value)
        if not isinstance(value, dict):
            return False
        if value.get('t') == 'Math':
            return bool(TEX_GRAPHICS.search(value['c'][1]))
        return any(needs_svg(item) for item in value.values())

    if needs_svg(document):
        if mathjax is None:
            raise ValueError('MathJax is required to retain TeX table rules and box outlines.')
        rendered = pandoc(render_source, 'json', html_format(document), '--mathjax')
        use_mathjax = True
    else:
        try:
            rendered = pandoc(render_source, 'json', html_format(document), '--mathml')
        except ValueError as error:
            if mathjax is None or 'Could not convert TeX math' not in str(error):
                raise
            rendered = pandoc(render_source, 'json', html_format(document), '--mathjax')
            use_mathjax = True
    fragment = BeautifulSoup(rendered, 'html.parser')
    if renderer_info is not None:
        renderer_info['engine'] = 'mathjax' if use_mathjax else 'mathml'
    for node in fragment.select('img'):
        content = assets[node['src']]['data']
        mime, _ = mimetypes.guess_type(node['src'])
        if not mime or not mime.startswith('image/'):
            raise ValueError(f'Unknown image format for {node["src"]}.')
        node['src'] = f'data:{mime};base64,' + base64.b64encode(content).decode('ascii')
    page = browser.new_page(java_script_enabled=use_mathjax, offline=True)
    try:
        if preserve_preformatted:
            # A4 minus the actual 15 mm print margins on both sides, rounded
            # down. This also checks tabs and wide glyphs at their rendered size.
            page.set_viewport_size({'width': 680, 'height': 1000})
        heading = f'<h1>{html.escape(title)}</h1>' if include_title else ''
        page.set_content(f'''<!doctype html><html lang="{html.escape(language)}"><meta charset="utf-8">
            <style>
            body {{ font: 11pt/1.4 serif; color: #111; }}
            pre {{ font: 8pt/{'14px' if preserve_preformatted else '1.35'} monospace; white-space: {'pre' if preserve_preformatted else 'pre-wrap'}; }}
            img {{ max-width: 100%; max-height: 250mm !important; break-inside: avoid; }}
            mjx-container {{ max-width: 100%; break-inside: avoid; }}
            mjx-container > svg {{ max-width: 100%; height: auto; }}
            </style>
            {heading}{fragment}''')
        printable_width = 680
        if preserve_preformatted and page.locator('pre').evaluate_all(
                '(items) => items.some(item => item.scrollWidth > item.clientWidth)'):
            if not allow_wide_preformatted:
                raise ValueError(f'Preformatted source exceeds the printable page width for {title}.')
            printable_width = page.evaluate('document.documentElement.scrollWidth') + 2
            if printable_width * 25.4 / 96 + 30 > 4000:
                raise ValueError(f'Preformatted source exceeds the bounded PDF page width for {title}.')
            page.set_viewport_size({'width': printable_width, 'height': 1000})
        if use_mathjax:
            page.evaluate(r'''legacy => { window.MathJax = {
                startup: {typeset: false},
                svg: {fontCache: "none"},
                tex: {
                    packages: {"[-]": ["noerrors", "noundefined", ...(legacy ? ["textmacros"] : [])]},
                    macros: {gdef: "\\def", raisebox: ["\\raise#1\\hbox{#2}", 2], lt: "<", gt: ">"}
                },
                options: {enableMenu: false}
            }; }''', legacy_text)
            if renderer_info is not None:
                renderer_info['text_mode'] = 'legacy-literal' if legacy_text else 'textmacros'
            page.add_script_tag(path=str(mathjax))
            page.evaluate('async () => { await MathJax.startup.promise; await MathJax.typesetPromise(); }')
            errors = page.locator('[data-mjx-error]').evaluate_all('(items) => items.map(item => item.getAttribute("data-mjx-error"))')
            if errors:
                if source_issues is None:
                    raise ValueError(f'MathJax could not render the published formulas for {title}: {errors}.')
                source_issues.append('The PDF renderer could not typeset some published TeX. Those expressions are retained as literal TeX. '
                                     + ' '.join(sorted(set(errors))))
                page.evaluate('''() => {
                    for (const item of MathJax.startup.document.math) {
                        if (!item.typesetRoot?.querySelector('[data-mjx-error]')) continue;
                        const original = document.createElement(item.display ? 'pre' : 'code');
                        original.textContent = item.math;
                        item.typesetRoot.replaceWith(original);
                    }
                }''')
                if page.locator('[data-mjx-error]').count():
                    raise ValueError(f'Failed to preserve the published TeX for {title}.')
        dimensions = page.locator('img').evaluate_all('(images) => images.map(img => [img.naturalWidth, img.naturalHeight])')
        if any(not width or not height for width, height in dimensions):
            raise ValueError(f'Chromium could not load a figure for {title}.')
        paper = {'format': 'A4'}
        if preserve_preformatted:
            # The mirror's text has no page breaks. A single tall page keeps
            # ASCII figures and whitespace together without inventing pagination.
            height = page.evaluate('document.documentElement.scrollHeight')
            millimeters = (height + 2) * 25.4 / 96 + 30
            if millimeters > 4000:
                raise ValueError(f'Preformatted source exceeds the bounded PDF page height for {title}.')
            paper = {'width': '210mm' if printable_width == 680 else f'{printable_width * 25.4 / 96 + 30}mm',
                     'height': f'{millimeters}mm'}
        body = page.pdf(**paper, margin={side: '15mm' for side in ('top', 'right', 'bottom', 'left')})
    finally:
        page.close()
    with fitz.open(stream=body) as pdf:
        if not pdf.is_pdf or not pdf.page_count or not pdf[0].get_text().strip():
            raise ValueError(f'Chromium did not render a readable PDF for {title}.')
        if preserve_preformatted and len(pdf) != 1:
            raise ValueError(f'The literal source was split across PDF pages for {title}.')
        if dimensions:
            expected = Counter(tuple(size) for size in dimensions)
            rendered = Counter((image['width'], image['height'])
                               for page in pdf for image in page.get_image_info())
            if expected - rendered:
                raise ValueError(f'The rendered PDF lost or resized a figure for {title}.')
            if any(not (page.rect + (-1, -1, 1, 1)).contains(fitz.Rect(item['bbox']))
                   for page in pdf for item in page.get_image_info()):
                raise ValueError(f'The rendered PDF splits a source figure across pages for {title}.')
    return body


def expand_html_blocks(value):
    if isinstance(value, list):
        expanded = []
        for item in value:
            if isinstance(item, dict) and item.get('t') == 'RawBlock' and item['c'][0] == 'html':
                blocks = json.loads(pandoc(item['c'][1], HTML, 'json'))['blocks']
                if any(block.get('t') == 'RawBlock' for block in blocks):
                    expanded.append(item)
                else:
                    expanded.extend(expand_html_blocks(blocks))
            else:
                expanded.append(expand_html_blocks(item))
        return expanded
    if isinstance(value, dict):
        return {key: expand_html_blocks(item) for key, item in value.items()}
    return value


def same_html_review(path, previous, receipt, *, preformatted=None):
    if any(previous.get(key) != value for key, value in receipt.items()):
        return False
    for extension in ('html', 'md', 'pdf'):
        part = path.with_suffix(f'.{extension}')
        if not part.is_file() or hashlib.sha256(part.read_bytes()).hexdigest() != previous.get(f'{extension}_sha256'):
            return False
    if (previous.get('render_version', 1) < 8 and not previous.get('math_renderer')
            and TEX_GRAPHICS.search(path.with_suffix('.md').read_text())):
        return False
    if previous.get('render_version', 1) < 7:
        blocks = preformatted() if preformatted else BeautifulSoup(path.with_suffix('.html').read_bytes(), 'lxml').select('pre')
        if any((previous.get('render_version', 1) < 6 and '\t' in pre.get_text())
               or pre.get_text().replace('\r\n', '\n').endswith('\n\n') for pre in blocks):
            return False
    if previous.get('render_version', 1) < 2:
        markdown = path.with_suffix('.md').read_text()
        if '$' in markdown and re.search(r'<(?:div|p|table|section)\b', markdown):
            return False
    if previous.get('math_renderer') and previous.get('render_version', 1) < 3:
        return False
    if (previous.get('math_renderer') and previous.get('render_version', 1) < 9
            and any("'_' allowed only in math mode" in issue for issue in previous.get('issues', []))
            and legacy_mathjax_text(path.with_suffix('.html').read_bytes())):
        return False
    if (previous.get('math_renderer') and previous.get('render_version', 1) < RENDER_VERSION
            and any(re.search(r'\\(?:lt|gt) is only supported in math mode', issue)
                    for issue in previous.get('issues', []))):
        return False
    if previous.get('assets') and previous.get('render_version', 1) < 5:
        with fitz.open(path.with_suffix('.pdf')) as document:
            if any(not (page.rect + (-1, -1, 1, 1)).contains(fitz.Rect(item['bbox']))
                   for page in document for item in page.get_image_info()):
                return False
    return True


def import_section(problem_id, contest_id, title, role, url, source_id, inputs, output, browser, division, mathjax,
                   organizer_binding=None):
    target = output / 'inputs/html' / problem_id / role
    previous = target.with_suffix('.json')
    if previous.is_file():
        saved = read_json(previous)
        identity = {'contest_id': contest_id, 'url': url}
        if organizer_binding:
            identity.update(organizer='usaco', organizer_binding=organizer_binding)
        if (same_html_review(target, saved, identity)
                and (saved.get('source_markup_version') or not misread_source(target.with_suffix('.html').read_bytes()))):
            for asset in saved['assets']:
                path = output / 'assets' / Path(asset['path']).name
                if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != asset['sha256']:
                    raise ValueError(f'Previously reviewed image needs to be restored: {path}.')
            return 'cached'
    body = inputs.read(url, f'{source_id}-{role}.html')
    fragment, assets = source_fragment(body, url, title, role, inputs, output, division)
    markdown = checked_markdown(fragment, url)
    issues = []
    renderer_info = {}
    parts = {'html': body, 'md': markdown.encode('utf-8'),
             'pdf': render_pdf(browser, title, markdown, assets, mathjax=mathjax, source_issues=issues,
                               renderer_info=renderer_info, legacy_text=legacy_mathjax_text(body))}
    receipt = {
        'contest_id': contest_id, 'url': url, 'language': 'en',
        'locator': {'anchor': 'probtext-text'} if role == 'statement' else None,
        'render_version': RENDER_VERSION, 'source_markup_version': SOURCE_MARKUP_VERSION,
        'assets': sorted((location for asset in assets.values() for location in asset['locations']),
                         key=lambda item: item['locator']['ordinal']),
        **{f'{extension}_sha256': hashlib.sha256(content).hexdigest() for extension, content in parts.items()},
    }
    media = [{'kind': 'video', 'url': urljoin(url, frame['src']),
              'locator': {'ordinal': index}, 'label': frame.get('title') or 'Video',
              'element_sha256': hashlib.sha256(str(frame).encode()).hexdigest()}
             for index, frame in enumerate(BeautifulSoup(body, 'html.parser').select('iframe[src]'), 1)]
    if media:
        receipt['media'] = media
    if mathjax and renderer_info.get('engine') == 'mathjax':
        receipt['math_renderer'] = {'path': str(mathjax), 'sha256': hashlib.sha256(mathjax.read_bytes()).hexdigest()}
        receipt['mathjax_text_mode'] = renderer_info['text_mode']
    if issues:
        receipt['issues'] = issues
    if organizer_binding:
        receipt.update(organizer='usaco', organizer_binding=organizer_binding)
    for extension, content in parts.items():
        write_file(target.with_suffix(f'.{extension}'), content)
    write_file(previous, json_text(receipt).encode('utf-8'))
    return 'partial' if issues else 'checked'


def import_contest(contest, titles, inputs, output, browser, failures, mathjax, organizer_binding=None):
    contest_id = contest['id']
    division = contest['category'][-1].removesuffix(' Division')
    role_urls = {
        (item['problemId'], item['role']): item['url']
        for item in contest.get('problemMaterials') or [] if official_url(item['url'])
    }
    counts = Counter()
    for problem in contest['problems']:
        problem_id = problem['problemId']
        statement = role_urls.get((problem_id, 'statement'), '')
        source_id = parse_qs(urlsplit(statement).query).get('cpid', [''])[0]
        if not re.fullmatch(r'\d+', source_id):
            continue
        for role in ('statement', 'editorial'):
            url = role_urls.get((problem_id, role))
            if not url:
                continue
            try:
                status = import_section(problem_id, contest_id, titles[problem_id], role, url, source_id,
                                        inputs, output, browser, division, mathjax, organizer_binding)
            except (OSError, ValueError, requests.RequestException, subprocess.CalledProcessError) as error:
                failures.append({'contest_id': contest_id, 'problem_id': problem_id,
                                 'role': role, 'url': url, 'error': str(error)})
                status = 'failed'
            counts[status] += 1
    return counts


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--contest', action='append')
    scope.add_argument('--all', action='store_true', help='Use all USACO contests with official task sources.')
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument('--source-dir', type=Path)
    sources.add_argument('--fetch', action='store_true', help='Cache downloads from the linked USACO URLs.')
    parser.add_argument('--limit', type=int, help='Process at most this many eligible contests.')
    parser.add_argument('--discover-archive', action='store_true',
                        help='Bind missing official task sources from the complete organizer archive lineup.')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--mathjax', type=Path, help='Optional local MathJax tex-svg-full bundle for TeX unsupported by Pandoc.')
    args = parser.parse_args()
    payload = read_json(args.catalog)
    if 'data' in payload:
        payload = payload['data']
    titles = {item['id']: item['title'] for item in payload['problems']}
    contests = [contest for contest in payload['contests']
                if 'USA Computing Olympiad (USACO)' in (contest.get('category') or [])
                and (args.all or contest['id'] in args.contest)
                and (any(official_url(item['url']) for item in contest.get('problemMaterials') or [])
                     or args.discover_archive and official_url(contest.get('link', {}).get('official')))]
    if not contests or (args.contest and set(args.contest) - {contest['id'] for contest in contests}):
        parser.error('The selection includes no eligible USACO contests or an unknown contest.')
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive.')
    inputs = SourceCache(args.source_dir or args.output / 'inputs/usaco-source-cache', args.fetch)
    report = args.output / 'inputs/usaco-import-report.json'
    failures = []
    totals = Counter()
    completed = []
    try:
        with sync_playwright() as runtime:
            with runtime.chromium.launch() as browser:
                for contest in contests[:args.limit]:
                    binding = None
                    if args.discover_archive:
                        url = contest['link']['official']
                        body = inputs.read(url, 'archive.html')
                        relative = Path('inputs/usaco-archive-cache') / (hashlib.sha256(url.encode()).hexdigest() + '.html')
                        saved = args.output / relative
                        write_file(saved, body, keep=True)
                        if saved.read_bytes() != body:
                            raise ValueError('The pinned USACO organizer archive changed.')
                        binding = archive_binding(contest, {p['id']: p for p in payload['problems']},
                                                  body, url, relative.as_posix())
                        # These derived materials are local import inputs. The saved
                        # published catalog remains unchanged.
                        contest = {**contest, 'problemMaterials': [
                            {'problemId': p['problem_id'], 'role': role, 'url': p[role + '_url']}
                            for p in binding['problems'] for role in ('statement', 'editorial')]}
                    counts = import_contest(contest, titles, inputs, args.output, browser, failures, args.mathjax, binding)
                    totals.update(counts)
                    completed.append(contest['id'])
                    write_file(report, json_text({'contests': completed, 'counts': totals,
                                                  'failures': failures}).encode())
                    print(f'{contest["title"]} {dict(counts)}', flush=True)
    finally:
        inputs.close()
    print(dict(totals), flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
