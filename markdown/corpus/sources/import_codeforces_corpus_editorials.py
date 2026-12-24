"""Import task-bound Codeforces editorials, including dynamically loaded tutorials."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import corpus  # noqa: E402, F401  (makes the website code importable)
from crawler.contracts import FetchContext, FetchError  # noqa: E402
from corpus.sources.codeforces_corpus_editorials import (  # noqa: E402
    ENDPOINT, digest, linked_editorial, select_task, validate_review,
)
from corpus.export_problem_corpus import (  # noqa: E402
    DEFAULT_OUTPUT, catalog_records, json_text, material_sources, read_json, write_file,
)
from corpus.sources.import_codeforces_corpus_html import (  # noqa: E402
    Sources, normalize_content, source_literal_math_revision_needed, source_math_revision_needed, source_nested_math_revision_needed,
)
from corpus.sources.import_usaco_corpus_html import (  # noqa: E402
    RENDER_VERSION, checked_markdown, render_pdf, same_html_review, statement_fragment,
)

CONVERTER_VERSION = 5


class EditorialSources(Sources):
    def __init__(self, output):
        super().__init__(output)
        self.tutorial_tokens = {}

    def tutorial(self, code, blog):
        prefix = self.directory / (digest(ENDPOINT + '\n' + code) + '.tutorial')
        path = prefix.with_suffix('.data')
        receipt = prefix.with_suffix('.json')
        request = {'url': ENDPOINT, 'method': 'POST', 'parameters': {'problemCode': code}}
        if path.is_file() and receipt.is_file():
            saved = read_json(receipt)
            payload = path.read_bytes()
            if any(saved.get(key) != value for key, value in request.items()) or saved['sha256'] != digest(payload):
                raise ValueError('The cached tutorial differs from its source receipt.')
            return payload, saved
        # The public endpoint uses the same session and CSRF fields as its blog.
        # Tokens remain in memory and are never included in a source receipt.
        if blog not in self.tutorial_tokens:
            context = FetchContext(timeout=40)
            self.transport._pace(blog, context)
            page = self.transport._get_cf_browser(blog, context)
            if urlsplit(page.url).path != urlsplit(blog).path:
                raise ValueError('The tutorial session did not load the requested blog.')
            token = BeautifulSoup(page.text, 'lxml').select_one('meta[name="X-Csrf-Token"]')
            if token is None:
                raise ValueError('The tutorial source omitted its public session token.')
            self.tutorial_tokens[blog] = token['content']
        token = self.tutorial_tokens[blog]
        context = FetchContext(timeout=40)
        self.transport._pace(ENDPOINT, context)
        response = self.transport._cf_session.post(
            ENDPOINT, data={'problemCode': code, 'csrf_token': token},
            headers={'X-Csrf-Token': token, 'X-Requested-With': 'XMLHttpRequest',
                     'Accept': 'application/json', 'Accept-Language': 'en', 'Referer': blog},
            allow_redirects=False, stream=True, timeout=30,
        )
        try:
            if 300 <= response.status_code < 400:
                raise ValueError('The tutorial source redirected instead of returning its explanation.')
            page = self.transport._public_page(response, ENDPOINT, context)
            payload = page.text.encode('utf-8')
            result = json.loads(payload)
            if result.get('success') != 'true' or result.get('public') != 'true':
                raise ValueError('The tutorial source did not return a successful public explanation.')
        finally:
            response.close()
        saved = {**request, 'fetched_at': page.fetched_at, 'representation': 'decoded_utf8',
                 'sha256': digest(payload)}
        write_file(path, payload, keep=True)
        write_file(receipt, json_text(saved).encode())
        return payload, saved


def import_editorial(output, sources, browser, problem, source, mathjax):
    target = output / 'inputs/html' / problem['id'] / 'editorial'
    identity = {'contest_id': source['contest_id'], 'url': source['url'], 'judge': 'cf',
                'judge_url': problem['link']['cf'], 'converter_version': CONVERTER_VERSION}
    if source.get('judge_binding'):
        identity['judge_binding'] = source['judge_binding']
    previous = target.with_suffix('.json')
    if previous.is_file():
        saved = read_json(previous)
        if saved.get('judge') != 'cf':
            return 'other_native_source'
        if saved.get('converter_version') in (1, 2, 3, 4):
            _, old_block = validate_review(output, target, saved, problem)
            if (not source_literal_math_revision_needed(old_block)
                    and (saved['converter_version'] in (1, 2) and not source_math_revision_needed(old_block)
                         or saved['converter_version'] == 3 and not source_nested_math_revision_needed(old_block)
                         or saved['converter_version'] == 4)):
                identity['converter_version'] = saved['converter_version']
        def preformatted():
            source_soup, source_block = validate_review(output, target, saved, problem)
            normalize_content(source_block, source_soup, source['url'])
            return source_block.select('pre')
        if same_html_review(target, saved, identity, preformatted=preformatted):
            validate_review(output, target, saved, problem)
            return 'cached'
    fetch_url = source['url'] + ('&' if '?' in source['url'] else '?') + 'locale=en'
    body, fetched_at = sources.page(fetch_url)
    _, selected, locator = select_task(body, source['url'], problem['link']['cf'], problem['title'])
    community = (locator['selector'] == '.ttypography' and (
        re.search(r'\bunofficial\b', selected.select_one('h2').get_text(' ', strip=True), re.I)
        or re.search(r"\bdidn['’]t find an editorial\b", selected.get_text(' ', strip=True), re.I)))
    receipt = {**identity, 'converter_version': CONVERTER_VERSION,
               'fetched_at': fetched_at, 'fetch_url': fetch_url, 'language': 'en',
               'locator': locator, 'render_version': RENDER_VERSION,
               'kind': 'community' if community else None}
    inputs = {'html': body}
    if locator['selector'] == '.problemTutorial':
        payload, observed = sources.tutorial(locator['problem_code'], fetch_url)
        payload_path = target.with_suffix('.tutorial.json')
        inputs['tutorial'] = payload
        receipt['source_parts'] = [{**observed, 'path': payload_path.relative_to(output).as_posix()}]
    soup, block = validate_review(output, target, receipt, problem, inputs)
    normalize_content(block, soup, source['url'])
    # Spoilers become visible sections in the standalone document.
    for heading in block.select('.spoiler-title'):
        heading.name = 'h3'
    for content in block.select('.spoiler-content'):
        content.attrs.pop('style', None)
    fragment, assets = statement_fragment(block, source['url'], sources.image, output)
    markdown = checked_markdown(fragment, source['url'])
    issues, renderer_info = [], {}
    pdf = render_pdf(browser, problem['title'], markdown, assets, 'en', mathjax=mathjax,
                     source_issues=issues, renderer_info=renderer_info, include_title=False)
    parts = {'html': body, 'md': markdown.encode(), 'pdf': pdf}
    receipt.update({key + '_sha256': digest(value) for key, value in parts.items()})
    receipt['assets'] = sorted((entry for asset in assets.values() for entry in asset['locations']),
                              key=lambda item: item['locator']['ordinal'])
    if issues:
        receipt['issues'] = issues
    if mathjax and renderer_info.get('engine') == 'mathjax':
        receipt['math_renderer'] = {'path': str(mathjax), 'sha256': digest(mathjax.read_bytes())}
    if 'tutorial' in inputs:
        write_file(target.with_suffix('.tutorial.json'), inputs['tutorial'])
    for extension, data in parts.items():
        write_file(target.with_suffix('.' + extension), data)
    write_file(previous, json_text(receipt).encode())
    return 'partial' if issues else 'checked'


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--blog', type=int, action='append', required=True,
                        help='Catalog editorial blog ID to review. Repeatable.')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--mathjax', type=Path)
    parser.add_argument('--discover', action='store_true',
                        help='Also use editorial links verified in cached published problem pages.')
    parser.add_argument('--report', type=Path, help='Write this run report to a separate JSON file.')
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive.')
    output = args.output.resolve()
    contests, problems, memberships = catalog_records(read_json(output / 'inputs/catalog.json'), set())
    direct, shared = material_sources(contests)
    wanted = {f'https://codeforces.com/blog/entry/{number}' for number in args.blog}
    candidates = []
    for pid, problem in problems.items():
        if not problem['link'].get('cf'):
            continue
        sources = [*direct[pid, 'editorial']]
        for member in memberships[pid]:
            sources.extend(shared[member['contest_id'], None, 'editorial'])
            if member['group_id'] is not None:
                sources.extend(shared[member['contest_id'], member['group_id'], 'editorial'])
        matches = [source for source in sources if source['url'].rstrip('/') in wanted]
        if matches:
            candidates.append((problem, matches[0]))
        elif args.discover:
            for url in sorted(wanted):
                binding = linked_editorial(output, problem, url)
                if binding:
                    candidates.append((problem, {'url': url, 'scope': 'problem', 'language': 'en',
                                                'contest_id': memberships[pid][0]['contest_id'],
                                                'judge_binding': binding}))
                    break
    counts, failures, gaps = Counter(), [], []
    report = args.report or output / 'inputs/cf-editorial-import-report.json'
    sources = EditorialSources(output)
    try:
        with sync_playwright() as runtime, runtime.chromium.launch() as browser:
            for problem, source in candidates[:args.limit]:
                stop = False
                try:
                    status = import_editorial(output, sources, browser, problem, source, args.mathjax)
                except (FetchError, ValueError, OSError, requests.RequestException) as error:
                    failure = {'problem_id': problem['id'], 'url': source['url'],
                               'code': getattr(error, 'code', None), 'error': str(error)}
                    if ('not an identified single-problem editorial' in str(error)
                            or 'does not contain exactly one tutorial for this task' in str(error)):
                        gaps.append(failure)
                        status = 'uncovered_task'
                    else:
                        failures.append(failure)
                        status = 'failed'
                    stop = getattr(error, 'code', None) in ('RATE_LIMITED', 'UPSTREAM_BLOCKED')
                counts[status] += 1
                write_file(report, json_text({'counts': counts, 'failures': failures,
                                             'uncovered_tasks': gaps,
                                             'stopped_on_access_error': stop}).encode())
                print(problem['title'], status, flush=True)
                if stop:
                    break
    finally:
        sources.close()
    if failures:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
