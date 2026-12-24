"""Recover source-faithful historical USACO statements from the TJ SCT mirror."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import time

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import DEFAULT_OUTPUT, catalog_records, json_text, read_json, write_file
from corpus.sources.import_usaco_corpus_html import RENDER_VERSION, render_pdf
from corpus.sources.tjsct_corpus_statements import BASE, INDEX, MONTHS, bind_source, digest, edition, literal_markdown, validate_review


class Sources:
    def __init__(self, output):
        self.output = output
        self.session = requests.Session()
        self.next_request = 0

    def close(self):
        self.session.close()

    def page(self, url):
        if not url.startswith(BASE + '/usaco') or '?' in url or '#' in url:
            raise ValueError('Expected a canonical TJ USACO source URL.')
        relative = Path('inputs/tjsct-source-cache') / (digest(url) + '.html')
        path = self.output / relative
        metadata = path.with_suffix('.json')
        if path.is_file() and metadata.is_file():
            saved = read_json(metadata)
            raw = path.read_bytes()
            if (saved['url'] != url or saved['resolved_url'] != url or saved['status'] != 200
                    or digest(raw) != saved['sha256']):
                raise ValueError('The TJ source cache differs from its download receipt.')
        else:
            time.sleep(max(0, self.next_request - time.monotonic()))
            try:
                with self.session.get(url, timeout=(6, 18), stream=True) as response:
                    response.raise_for_status()
                    if response.url != url:
                        raise ValueError('The TJ source redirected to an unverified resource.')
                    raw = bytearray()
                    for chunk in response.iter_content(64 * 1024):
                        raw.extend(chunk)
                        if len(raw) > 2 * 1024 * 1024:
                            raise ValueError('The TJ source exceeds the bounded page size.')
                    raw = bytes(raw)
            finally:
                self.next_request = time.monotonic() + .3
            saved = {'url': url, 'resolved_url': url, 'status': 200, 'sha256': digest(raw),
                     'fetched_at': datetime.now(timezone.utc).isoformat()}
            write_file(path, raw, keep=True)
            write_file(metadata, json_text(saved).encode(), keep=True)
        return {'url': url, 'path': relative.as_posix(), 'sha256': digest(raw)}


def import_task(output, browser, problem, contest, problems, binding, unit):
    if unit['source_images']:
        raise ValueError('This task has source figures needing separate retrieval and review.')
    prefix = output / 'inputs/judge-statements' / problem['id'] / 'statement'
    prior = prefix.with_suffix('.json')
    if prior.is_file():
        saved = read_json(prior)
        if saved.get('source_family') != 'usaco-tjsct' or saved['contest_id'] != contest['id']:
            return 'other_native_source'
        for extension in ('html', 'md', 'pdf'):
            if digest(prefix.with_suffix('.' + extension).read_bytes()) != saved[extension + '_sha256']:
                raise ValueError('A saved historical statement was edited; reconcile it before reimporting.')
        refreshed = {**saved, 'source_binding': binding, 'locator': unit['locator']}
        validate_review(output, prefix, refreshed, problem, {contest['id']: contest}, problems)
        if refreshed != saved:
            write_file(prior, json_text(refreshed).encode())
            return 'review_refreshed'
        return 'cached'
    markdown = literal_markdown(unit['text'])
    options = {'include_title': False, 'preserve_preformatted': True}
    try:
        pdf = render_pdf(browser, problem['title'], markdown, {}, 'en', **options)
    except ValueError as error:
        if 'exceeds the printable page width' not in str(error):
            raise
        options['allow_wide_preformatted'] = True
        pdf = render_pdf(browser, problem['title'], markdown, {}, 'en', **options)
    raw = (output / binding['source']['path']).read_bytes()
    parts = {'html': raw, 'md': markdown.encode(), 'pdf': pdf}
    review = {'contest_id': contest['id'], 'url': binding['source']['url'],
        'judge': 'qoj', 'judge_url': problem['link']['qoj'], 'method': 'markdown', 'language': 'en',
        'source_family': 'usaco-tjsct', 'source_binding': binding, 'locator': unit['locator'],
        'assets': [], 'render_version': RENDER_VERSION, 'render_options': options,
        **{extension + '_sha256': digest(data) for extension, data in parts.items()}}
    with tempfile.TemporaryDirectory(dir=output / 'inputs') as directory:
        staged = Path(directory) / 'statement'
        for extension, data in parts.items():
            staged.with_suffix('.' + extension).write_bytes(data)
        validate_review(output, staged, review, problem, {contest['id']: contest}, problems)
    for extension, data in parts.items():
        write_file(prefix.with_suffix('.' + extension), data)
    write_file(prior, json_text(review).encode())
    return 'checked'


def main():
    from bs4 import BeautifulSoup
    from urllib.parse import urljoin
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--contest', action='append')
    scope.add_argument('--all', action='store_true')
    parser.add_argument('--manifest', type=Path, help='When supplied, select contests still missing a statement PDF.')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error('--limit must be positive.')
    output = args.output.resolve()
    payload = read_json(args.catalog)
    contests, problems, _ = catalog_records(payload, set())
    selected = [c for c in contests.values() if 'USA Computing Olympiad (USACO)' in c['category']
                and int(c['year']) <= 2011 and (args.all or c['id'] in args.contest)]
    if args.contest and set(args.contest) != {c['id'] for c in selected}:
        parser.error('Every requested contest must be a published historical USACO edition.')
    if args.manifest:
        existing = read_json(args.manifest)
        selected = [c for c in selected if any(not existing['problems'][p['problemId']]['materials']['statement']['pdf']
                                               for p in c['problems'])]
    # Validation of cached reviews uses the pinned public problem identities.
    if not (output / 'inputs/catalog.json').exists():
        write_file(output / 'inputs/catalog.json', json_text({'contests': list(contests.values()),
                                                             'problems': list(problems.values())}).encode())
    sources = Sources(output)
    counts, gaps, completed = Counter(), [], []
    report = args.report or output / 'inputs/tjsct-import-report.json'
    try:
        index = sources.page(INDEX)
        root = BeautifulSoup((output / index['path']).read_bytes(), 'lxml').select_one('#page-content')
        root_urls = {urljoin(INDEX, a['href']) for a in root.select('a[href]')}
        with sync_playwright() as runtime, runtime.chromium.launch() as browser:
            for contest in selected[:args.limit]:
                try:
                    label = contest.get('contestLabel')
                    if label not in MONTHS:
                        raise ValueError('The historical contest label needs a separate source review.')
                    calendar_year, label, division = edition(contest)
                    parent_url = BASE + '/usaco-' + MONTHS[label] + calendar_year[-2:]
                    if parent_url not in root_urls:
                        raise ValueError('The historical mirror index does not include this contest.')
                    parent = sources.page(parent_url)
                    source = sources.page(parent_url + '-' + division)
                    binding, units = bind_source(output, contest, problems, index, parent, source)
                    if binding.get('unmatched_source_members'):
                        gaps.append({'contest_id': contest['id'], 'title': contest['title'],
                            'error': 'Some source task titles need separate catalog identity review.',
                            'source_members': binding['unmatched_source_members']})
                        counts['source_review_gap'] += 1
                    complete = not binding.get('unmatched_source_members') and len(units) == len(contest['problems'])
                    for pid, unit in units.items():
                        try:
                            status = import_task(output, browser, problems[pid], contest, problems, binding, unit)
                        except (ValueError, OSError) as error:
                            complete = False
                            status = 'source_review_gap'
                            gaps.append({'contest_id': contest['id'], 'problem_id': pid,
                                         'url': source['url'], 'error': str(error)})
                        counts[status] += 1
                        print(problems[pid]['title'], status, flush=True)
                    if complete:
                        completed.append(contest['id'])
                except (ValueError, OSError, requests.RequestException) as error:
                    gaps.append({'contest_id': contest['id'], 'title': contest['title'], 'error': str(error)})
                    counts['source_review_gap'] += 1
                    print(contest['title'], 'source_review_gap:', str(error), flush=True)
                write_file(report, json_text({'counts': counts, 'contests': completed, 'source_gaps': gaps}).encode())
    finally:
        sources.close()
    print(dict(counts), flush=True)


if __name__ == '__main__':
    main()
