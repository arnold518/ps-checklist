"""Import complete Codeforces task HTML for the published Global problem UUIDs."""

import argparse
from collections import Counter
import hashlib
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
from uuid import UUID

from bs4 import BeautifulSoup, NavigableString
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import corpus  # noqa: E402, F401  (makes the website code importable)
from crawler.contracts import FetchContext, FetchError, utc_now  # noqa: E402
from crawler.markup import pre_text  # noqa: E402
from crawler.transport import SourceTransport  # noqa: E402
from corpus.export_problem_corpus import (  # noqa: E402
    DEFAULT_OUTPUT, catalog_records, json_text, read_json, write_file,
)
from corpus.sources.import_usaco_corpus_html import (  # noqa: E402
    MAX_SOURCE_SIZE, RENDER_VERSION, checked_markdown, render_pdf, same_html_review, statement_fragment,
)

TASK_PATH = re.compile(r'/(contest|gym)/([1-9][0-9]*)/problem/([A-Za-z0-9]+)')
MATH = re.compile(r'(?<!\$)(\${6}|\${3})(?!\$)(.*?)(?<!\$)\1(?!\$)', re.S)
DOLLAR_MATH = re.compile(r'(?<![\\$])(\${6}|\${3}|\${2}|\$)(?!\$)(.*?)(?<![\\$])\1(?!\$)', re.S)
MATH_ENVIRONMENT = re.compile(
    r'\\begin\{(equation\*?|align\*?|alignat\*?|gather\*?|multline\*?|flalign\*?|eqnarray\*?|displaymath|math)\}'
    r'.*?\\end\{\1\}', re.S)
CONVERTER_VERSION = 6
TEX_TOKEN = re.compile(r'\\.|[{}]|(?<!\$)(?:\${6}|\${3})(?!\$)')
LITERAL_HASH = re.compile(r'(?<!\\)\\(texttt|mathtt)\{#\}')
FONT_TAGS = {'tex-font-style-bf': 'strong', 'tex-font-style-it': 'em',
             'tex-font-style-sl': 'em', 'tex-font-style-underline': 'u',
             'tex-font-style-striked': 's'}


def codeforces_math_spans(text):
    opening, depth, nested = None, 0, []
    spans = []
    for token in TEX_TOKEN.finditer(text):
        value = token[0]
        if opening is None:
            if value.startswith('$$$'):
                opening, depth, nested = token, 0, []
            continue
        if value == '{':
            depth += 1
        elif value == '}':
            depth -= 1
            if depth < 0:
                raise ValueError('Unbalanced braces in published Codeforces math require review.')
        elif value.startswith('$$$'):
            if depth == 0 and value == opening[0]:
                spans.append((opening, token, nested))
                opening = None
            else:
                nested.append(token)
    if opening is not None:
        raise ValueError('Unclosed published Codeforces math requires review.')
    return spans


def convert_codeforces_math(text):
    pieces, position = [], 0
    for opening, closing, nested in codeforces_math_spans(text):
        parts, inner_position = [], opening.end()
        for token in nested:
            parts.extend([text[inner_position:token.start()], '$' if len(token[0]) == 3 else '$$'])
            inner_position = token.end()
        parts.append(text[inner_position:closing.start()])
        delimiter = '$' if len(opening[0]) == 3 else '$$'
        # CF's older text-font macros accept a literal hash. Portable TeX needs
        # it escaped; keep macro parameters such as #1 and all source code intact.
        content = LITERAL_HASH.sub(lambda match: '\\' + match[1] + r'{\#}', ''.join(parts).strip())
        pieces.extend([text[position:opening.start()], delimiter + content + delimiter])
        position = closing.end()
    return ''.join([*pieces, text[position:]])


def source_nested_math_revision_needed(block):
    return any(nested for node in block.find_all(string=True)
               if not node.find_parent(['pre', 'code', 'script', 'style'])
               for _, _, nested in codeforces_math_spans(str(node)))


def source_literal_math_revision_needed(block):
    return any(LITERAL_HASH.search(str(node)[opening.end():closing.start()])
               for node in block.find_all(string=True)
               if not node.find_parent(['pre', 'code', 'script', 'style'])
               for opening, closing, _ in codeforces_math_spans(str(node)))


def source_math_revision_needed(block):
    for node in block.find_all(string=True):
        if node.find_parent(['pre', 'code', 'script', 'style']):
            continue
        text = str(node)
        if any(match[2] != match[2].strip() for match in MATH.finditer(text)):
            return True
        if '\\begin{' in text:
            protected = [match.span() for match in DOLLAR_MATH.finditer(text)]
            if any(not any(first <= match.start() < last for first, last in protected)
                   for match in MATH_ENVIRONMENT.finditer(text)):
                return True
    return False


def sha256(body):
    return hashlib.sha256(body).hexdigest()


def known_gap(output, task):
    path = output / 'inputs/cf-source-gaps' / (task['id'] + '.json')
    return path.is_file() and read_json(path)['url'] == task['link']['cf']


def source_fragment(body, url, index):
    soup = BeautifulSoup(body.decode('utf-8') if isinstance(body, bytes) else body, 'lxml')
    statements = soup.select('.problem-statement')
    if len(statements) != 1:
        raise ValueError(f'Expected one complete problem statement: {url}.')
    block = statements[0]
    title = block.select_one('.header .title')
    if not title or not title.get_text(' ', strip=True).startswith(index + '. '):
        raise ValueError(f'The source heading does not match task {index}: {url}.')
    if block.select('iframe, object, embed'):
        return None, None
    if not block.select_one('.input-specification, .output-specification, .sample-tests'):
        # Some gym pages contain only a title and a link to a statement packet.
        if len(block.get_text(' ', strip=True)) < 300:
            return None, None
    title_text = title.get_text(' ', strip=True)
    normalize_content(block, soup, url)
    title.name = 'h2'
    for label in block.select('.header .property-title'):
        label.name = 'strong'
        label.insert_after(soup.new_tag('br'))
        label.parent.name = 'p'
    return block, title_text


def normalize_content(block, soup, url):
    """Keep the visible CF text, styles, code, and math in a selected block."""
    if '\ufffd' in block.get_text():
        raise ValueError(f'The decoded source contains replacement characters: {url}.')
    for control in block.select('.input-output-copier, script, style'):
        control.decompose()
    for anchor in list(block.select('a')):
        if not anchor.attrs:
            # An attribute-free source anchor has no link or navigation target.
            # Keep its literal contents; Pandoc cannot round-trip its empty Span.
            # Real links and named anchors retain all their source attributes.
            anchor.unwrap()
    for image in block.select('img[align="middle"]'):
        # Pandoc renames legacy align attributes to data-align. Use the CSS
        # equivalent so inline formula images retain their original baseline.
        image.attrs.pop('align')
        image['style'] = image.get('style', '').rstrip(';') + ';vertical-align:middle;'
    for span in list(block.select('span[class]')):
        if span.find_parent(['pre', 'code']):
            continue
        classes = span.get('class', [])
        if 'tex-font-style-tt' in classes:
            # A source font span can contain both literal query syntax and math,
            # or a nested figure. Only its literal text becomes inline code.
            for node in list(span.find_all(string=True)):
                if node.find_parent(['pre', 'code']):
                    continue
                text, position, pieces = str(node), 0, []
                for match in MATH.finditer(text):
                    plain = text[position:match.start()]
                    if plain:
                        if plain.strip():
                            literal = soup.new_tag('code')
                            literal.string = plain
                            pieces.append(literal)
                        else:
                            pieces.append(NavigableString(plain))
                    pieces.append(NavigableString(match[0]))
                    position = match.end()
                plain = text[position:]
                if plain:
                    if plain.strip():
                        literal = soup.new_tag('code')
                        literal.string = plain
                        pieces.append(literal)
                    else:
                        pieces.append(NavigableString(plain))
                node.replace_with(*pieces)
        if 'tex-font-style-sc' in classes:
            # Codeforces' stylesheet defines this class as text-transform:
            # uppercase, rather than typographic small capitals.
            if '$$$' in span.get_text():
                raise ValueError(f'Math inside uppercase source text requires review: {url}.')
            for node in list(span.find_all(string=True)):
                node.replace_with(str(node).upper())
        for css, tag in FONT_TAGS.items():
            if css in classes:
                span.wrap(soup.new_tag(tag))
    # Browser preformatted text ignores an initial text-node newline. The
    # highlighted sample format instead uses one div per visible line.
    for pre in block.select('pre'):
        text = pre_text(pre)
        if not pre.select('.test-example-line'):
            first = pre.contents[0] if pre.contents else None
            if isinstance(first, NavigableString) and str(first).startswith(('\n', '\r\n')):
                text = text.removeprefix('\n')
        pre.clear()
        code = soup.new_tag('code')
        code.string = text
        pre.append(code)
    for node in list(block.find_all(string=True)):
        if node.find_parent(['pre', 'code', 'script', 'style']):
            continue
        text = str(node)
        if '\\begin{' in text:
            protected = [match.span() for match in DOLLAR_MATH.finditer(text)]
            pieces, position = [], 0
            for match in MATH_ENVIRONMENT.finditer(text):
                if any(first <= match.start() < last for first, last in protected):
                    continue
                delimiter = '$' if match[1] == 'math' else '$$'
                pieces.extend([text[position:match.start()], delimiter + match[0] + delimiter])
                position = match.end()
            if pieces:
                text = ''.join([*pieces, text[position:]])
        converted = convert_codeforces_math(text)
        if converted != str(node):
            node.replace_with(converted)
    for heading in block.select('.section-title'):
        heading.name = 'h3'
    for heading in block.select('.sample-test .title'):
        heading.name = 'h4'


class Sources:
    def __init__(self, output):
        self.directory = output / 'inputs/cf-source-cache'
        self.transport = SourceTransport()
        self.session = requests.Session()
        self.next_image = 0

    def page(self, url):
        path = self.directory / (sha256(url.encode()) + '.html')
        receipt = path.with_suffix('.json')
        if path.is_file() and receipt.is_file():
            saved = read_json(receipt)
            body = path.read_bytes()
            if saved['url'] != url or saved['sha256'] != sha256(body):
                raise ValueError(f'The cached Codeforces page differs from its receipt: {url}.')
            return body, saved['fetched_at']
        page = self.transport.get(url, FetchContext(timeout=40))
        requested = TASK_PATH.fullmatch(urlsplit(url).path)
        attachment_page = (requested and urlsplit(page.url).path.rstrip('/')
                           == f'/{requested[1]}/{requested[2]}/attachments')
        if urlsplit(page.url).path != urlsplit(url).path and not attachment_page:
            raise ValueError(f'Codeforces redirected to an unverified resource: {url} -> {page.url}.')
        body = page.text.encode('utf-8')
        write_file(path, body, keep=True)
        write_file(receipt, json_text({'url': url, 'fetched_at': page.fetched_at,
                                      'resolved_url': page.url,
                                      'representation': 'decoded_utf8', 'sha256': sha256(body)}).encode())
        return body, page.fetched_at

    def image(self, url):
        parsed = urlsplit(url)
        if parsed.scheme == 'http':
            url = 'https:' + url[5:]
            parsed = urlsplit(url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError(f'Unsupported Codeforces figure URL: {url}.')
        path = self.directory / (sha256(url.encode()) + '.image')
        if path.is_file():
            body = path.read_bytes()
        else:
            time.sleep(max(0, self.next_image - time.monotonic()))
            try:
                with self.session.get(url, stream=True, timeout=(8, 20)) as response:
                    response.raise_for_status()
                    if urlsplit(response.url).scheme != 'https':
                        raise ValueError(f'A figure redirected outside HTTPS: {url}.')
                    body = bytearray()
                    for chunk in response.iter_content(64 * 1024):
                        body.extend(chunk)
                        if len(body) > MAX_SOURCE_SIZE:
                            raise ValueError(f'A Codeforces figure exceeds the download limit: {url}.')
                body = bytes(body)
            finally:
                self.next_image = time.monotonic() + .35
            write_file(path, body, keep=True)
        signatures = ((b'\x89PNG\r\n\x1a\n', '.png'), (b'\xff\xd8\xff', '.jpg'),
                      (b'GIF87a', '.gif'), (b'GIF89a', '.gif'))
        extension = next((suffix for header, suffix in signatures if body.startswith(header)), None)
        if not extension:
            raise ValueError(f'Unsupported Codeforces figure format: {url}.')
        return body, extension, None

    def close(self):
        self.session.close()
        if self.transport._cf_session is not None:
            self.transport._cf_session.close()


def import_task(output, sources, browser, task, membership, mathjax):
    pid, judge_url = task['id'], task['link']['cf']
    parsed = urlsplit(judge_url)
    identity = TASK_PATH.fullmatch(parsed.path)
    if parsed.scheme != 'https' or parsed.netloc != 'codeforces.com' or not identity:
        raise ValueError(f'Unsupported catalog Codeforces identity: {judge_url}.')
    target = output / 'inputs/judge-statements' / pid / 'statement'
    previous = target.with_suffix('.json')
    if previous.is_file():
        saved = read_json(previous)
        if saved.get('judge') != 'cf':
            return 'other_native_source'
        version = CONVERTER_VERSION
        if saved.get('converter_version') in (3, 4, 5):
            old_page = BeautifulSoup(target.with_suffix('.html').read_bytes(), 'lxml')
            old_block = old_page.select_one('.problem-statement')
            if old_block is not None and not source_literal_math_revision_needed(old_block):
                if saved['converter_version'] == 3 and not source_math_revision_needed(old_block):
                    version = 3
                elif saved['converter_version'] == 4 and not source_nested_math_revision_needed(old_block):
                    version = 4
                elif saved['converter_version'] == 5:
                    version = 5
        if same_html_review(target, saved, {'judge': 'cf', 'judge_url': judge_url,
                                             'converter_version': version},
                            preformatted=lambda: source_fragment(target.with_suffix('.html').read_bytes(),
                                                                 judge_url, identity[3])[0].select('pre')):
            return 'cached'
    url = judge_url + '?locale=en'
    body, fetched_at = sources.page(url)
    cached = sources.directory / (sha256(url.encode()) + '.json')
    resolved = read_json(cached).get('resolved_url', url)
    if urlsplit(resolved).path.rstrip('/') == f'/{identity[1]}/{identity[2]}/attachments':
        return 'contest_attachments'
    block, title = source_fragment(body, url, identity[3])
    if block is None:
        return 'document_statement'
    # Keep the actual source limits, I/O filenames, heading, figures, and notes.
    fragment, assets = statement_fragment(block, url, sources.image, output)
    markdown = checked_markdown(fragment, url)
    issues, renderer_info = [], {}
    pdf = render_pdf(browser, title, markdown, assets, 'en', mathjax=mathjax,
                     source_issues=issues, renderer_info=renderer_info, include_title=False)
    parts = {'html': body, 'md': markdown.encode(), 'pdf': pdf}
    receipt = {'judge': 'cf', 'judge_url': judge_url, 'url': url, 'fetched_at': fetched_at,
               'contest_id': membership['contest_id'], 'language': 'en', 'method': 'html',
               'render_version': RENDER_VERSION, 'converter_version': CONVERTER_VERSION,
               'source_encoding': 'decoded_utf8',
               'locator': {'selector': '.problem-statement', 'index': identity[3]},
               'assets': sorted((entry for asset in assets.values() for entry in asset['locations']),
                                key=lambda item: item['locator']['ordinal']),
               **{extension + '_sha256': sha256(data) for extension, data in parts.items()}}
    if issues:
        receipt['issues'] = issues
    if mathjax and renderer_info.get('engine') == 'mathjax':
        receipt['math_renderer'] = {'path': str(mathjax), 'sha256': sha256(mathjax.read_bytes())}
    for extension, data in parts.items():
        write_file(target.with_suffix('.' + extension), data)
    write_file(previous, json_text(receipt).encode())
    return 'partial' if issues else 'checked'


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--limit', type=int, help='Maximum candidate problems in this run.')
    parser.add_argument('--problem', action='append', type=UUID, default=[],
                        help='Review these problem UUIDs, including ready records. Repeatable.')
    parser.add_argument('--report', type=Path, help='Write this run report to a separate JSON file.')
    parser.add_argument('--mathjax', type=Path)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive.')
    output = args.output.resolve()
    _, tasks, memberships = catalog_records(read_json(output / 'inputs/catalog.json'), set())
    manifest = read_json(output / 'manifest.json')
    requested = {str(identifier) for identifier in args.problem}
    selected = [task for task in tasks.values() if task['link'].get('cf')
                and (task['id'] in requested if requested else
                     manifest['problems'][task['id']]['materials']['statement']['markdown_status'] != 'ready'
                     and not known_gap(output, task))]
    if requested - {task['id'] for task in selected}:
        parser.error('Every requested problem must have a published Global Codeforces binding.')
    report = args.report or output / 'inputs/cf-import-report.json'
    counts, failures, gaps = Counter(), [], []
    sources = Sources(output)
    try:
        with sync_playwright() as runtime, runtime.chromium.launch() as browser:
            for task in selected[:args.limit]:
                stop = False
                failure = None
                try:
                    status = import_task(output, sources, browser, task, memberships[task['id']][0], args.mathjax)
                except (FetchError, ValueError, OSError, requests.RequestException) as error:
                    failure = {'problem_id': task['id'], 'url': task['link']['cf'],
                               'code': getattr(error, 'code', None), 'error': str(error)}
                    if (failure['code'] == 'UPSTREAM_PARSE_ERROR'
                            and str(error) == 'Expected HTML or JSON; file delivery is separate.'):
                        status = 'file_delivery'
                    elif str(error).startswith('Codeforces redirected to an unverified resource:'):
                        status = 'redirect_review'
                    else:
                        failures.append(failure)
                        status = 'failed'
                    stop = getattr(error, 'code', None) in ('RATE_LIMITED', 'UPSTREAM_BLOCKED')
                counts[status] += 1
                gap_path = output / 'inputs/cf-source-gaps' / (task['id'] + '.json')
                if status in ('document_statement', 'contest_attachments', 'file_delivery', 'redirect_review'):
                    cached = sources.directory / (sha256((task['link']['cf'] + '?locale=en').encode()) + '.html')
                    gap = {'problem_id': task['id'], 'url': task['link']['cf'], 'kind': status,
                           'recorded_at': utc_now()}
                    if cached.is_file():
                        observation = read_json(cached.with_suffix('.json'))
                        gap.update(source_sha256=sha256(cached.read_bytes()),
                                   resolved_url=observation.get('resolved_url', observation['url']))
                    if failure:
                        gap['observation'] = failure
                    write_file(gap_path, json_text(gap).encode())
                    gaps.append(gap)
                elif status in ('checked', 'partial', 'cached'):
                    gap_path.unlink(missing_ok=True)
                write_file(report,
                           json_text({'counts': counts, 'failures': failures, 'source_gaps': gaps,
                                      'stopped_on_access_error': stop}).encode())
                print(task['title'], status, flush=True)
                if stop:
                    break
    finally:
        sources.close()
    print({'processed': sum(counts.values()), 'counts': dict(counts)}, flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
