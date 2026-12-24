"""Import native AtCoder statements for the published Global problem UUIDs."""

import argparse
from collections import Counter
import hashlib
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import fitz
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import (  # noqa: E402
    DEFAULT_OUTPUT, catalog_records, json_text, read_json, write_file,
)
from corpus.sources.import_usaco_corpus_html import (  # noqa: E402
    MAX_SOURCE_SIZE, RENDER_VERSION, checked_markdown, render_pdf, same_html_review, statement_fragment,
)


def digest(body):
    return hashlib.sha256(body).hexdigest()


def fetch(session, directory, url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f'Expected an HTTPS source or figure: {url}.')
    target = directory / digest(url.encode())
    if target.is_file():
        return target.read_bytes()
    with session.get(url, stream=True, timeout=(8, 20)) as response:
        response.raise_for_status()
        if urlsplit(response.url).hostname != parsed.hostname:
            raise ValueError(f'Unexpected source redirect for {url}.')
        body = bytearray()
        for chunk in response.iter_content(64 * 1024):
            body.extend(chunk)
            if len(body) > MAX_SOURCE_SIZE:
                raise ValueError(f'Source exceeds the download limit: {url}.')
    write_file(target, body, keep=True)
    time.sleep(.3)
    return bytes(body)


def import_task(output, session, browser, task, membership, mathjax):
    pid = task['id']
    url = task['link']['atcoder']
    source = urlsplit(url)
    if source.netloc != 'atcoder.jp' or not re.fullmatch('/contests/[a-zA-Z0-9_-]+/tasks/[a-zA-Z0-9_-]+', source.path):
        raise ValueError(f'The catalog AtCoder identity is unsupported: {url}.')
    prefix = output / 'inputs/judge-statements' / pid / 'statement'
    prior = prefix.with_suffix('.json')
    if prior.is_file():
        saved = read_json(prior)
        if same_html_review(prefix, saved, {'judge': 'atcoder', 'judge_url': url}):
            return 'cached'
    cache = output / 'inputs/atcoder-source-cache'
    body = fetch(session, cache, url)
    soup = BeautifulSoup(body, 'lxml')
    container = soup.select_one('#task-statement')
    if not container or not soup.title or not soup.select_one('#main-container h3'):
        raise ValueError(f'The page has no task identity or statement: {url}.')
    if not container.get_text(strip=True) and not container.select('img'):
        return 'empty_statement'
    language = next((code for code in ('en', 'ja') if container.select_one('.lang-' + code)), None)
    if language is None:
        if container.select('a[href]') and len(container.get_text(' ', strip=True)) < 180:
            return 'document_links'
        headings = {heading.get_text(strip=True) for heading in container.select('h3')}
        if {'C++ を使用する場合', '標準入出力を使用する場合'} <= headings:
            return 'interface_supplement'
        raise ValueError(f'The task has no declared statement language: {url}.')
    content = container.select_one('.lang-' + language)
    for element in content.select('var'):
        element.replace_with('$' + element.get_text() + '$')

    def image(url):
        image_body = fetch(session, cache, url)
        signatures = ((b'\x89PNG\r\n\x1a\n', '.png'), (b'\xff\xd8\xff', '.jpg'),
                      (b'GIF87a', '.gif'), (b'GIF89a', '.gif'))
        extension = next((suffix for header, suffix in signatures if image_body.startswith(header)), None)
        if not extension:
            raise ValueError(f'Unsupported AtCoder figure format: {url}.')
        return image_body, extension, None

    fragment, assets = statement_fragment(content, url, image, output)
    markdown = checked_markdown(fragment, url)
    issues = []
    renderer_info = {}
    pdf = render_pdf(browser, soup.select_one('#main-container h3').get_text(' ', strip=True),
                     markdown, assets, language, mathjax=mathjax, source_issues=issues, renderer_info=renderer_info)
    with fitz.open(stream=pdf) as document:
        if not any(page.get_text().strip() for page in document):
            raise ValueError(f'The rendered statement has no readable text: {url}.')
    parts = {'html': body, 'md': markdown.encode(), 'pdf': pdf}
    receipt = {'judge': 'atcoder', 'judge_url': url, 'url': url, 'contest_id': membership['contest_id'],
               'language': language, 'method': 'html', 'render_version': RENDER_VERSION,
               'locator': {'anchor': 'task-statement', 'selector': '.lang-' + language},
               'assets': sorted((entry for asset in assets.values() for entry in asset['locations']),
                                key=lambda item: item['locator']['ordinal']),
               **{extension + '_sha256': digest(data) for extension, data in parts.items()}}
    if issues:
        receipt['issues'] = issues
    if mathjax and renderer_info.get('engine') == 'mathjax':
        receipt['math_renderer'] = {'path': str(mathjax), 'sha256': digest(mathjax.read_bytes())}
    for extension, data in parts.items():
        write_file(prefix.with_suffix('.' + extension), data)
    write_file(prior, json_text(receipt).encode())
    return 'partial' if issues else 'checked'


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--mathjax', type=Path)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive.')
    output = args.output.resolve()
    _, tasks, memberships = catalog_records(read_json(output / 'inputs/catalog.json'), set())
    selected = [task for task in tasks.values() if task['link'].get('atcoder')]
    counts = Counter()
    failures = []
    source_gaps = []
    with requests.Session() as session, sync_playwright() as runtime, runtime.chromium.launch() as browser:
        for task in selected[:args.limit]:
            try:
                status = import_task(output, session, browser, task, memberships[task['id']][0], args.mathjax)
            except (ValueError, OSError, requests.RequestException) as error:
                failures.append({'problem_id': task['id'], 'url': task['link']['atcoder'], 'error': str(error)})
                status = 'failed'
            counts[status] += 1
            if status in ('empty_statement', 'document_links', 'interface_supplement'):
                url = task['link']['atcoder']
                path = output / 'inputs/atcoder-source-cache' / digest(url.encode())
                source_gaps.append({'problem_id': task['id'], 'url': url, 'kind': status,
                                    'source_sha256': digest(path.read_bytes())})
            write_file(output / 'inputs/atcoder-import-report.json',
                       json_text({'counts': counts, 'failures': failures, 'source_gaps': source_gaps}).encode())
            print(task['title'], status, flush=True)
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
