"""Import the verified historical CEOI and KOI statement sources."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup
import fitz
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import DEFAULT_OUTPUT, json_text, read_json, write_file  # noqa: E402
from corpus.sources.import_usaco_corpus_html import (  # noqa: E402
    HTML, MARKDOWN, checked_markdown, comparable, pandoc, render_pdf, statement_fragment,
)

SCHOOL = {'Elementary School Division': '초등부', 'Middle School Division': '중등부',
          'High School Division': '고등부'}
IMAGE = re.compile(r'!\[([^\]\n]*)\]\((https://public-static\.biko\.kr/problem/\d+/statement/images/[^ )\n]+)\)')
IMAGE_FORMATS = ((b'\x89PNG\r\n\x1a\n', '.png'), (b'\xff\xd8\xff', '.jpg'),
                 (b'GIF87a', '.gif'), (b'GIF89a', '.gif'))


def digest(body):
    return hashlib.sha256(body).hexdigest()


def verified_input(directory, item):
    path = (directory / item['cache_path']).resolve()
    if not path.is_relative_to(directory.resolve()):
        raise ValueError(f'Source cache path escapes the inputs directory: {path}.')
    body = path.read_bytes()
    if digest(body) != item['sha256']:
        raise ValueError(f'Staged source bytes changed: {path}.')
    return body


def biko_problem(body):
    scripts = BeautifulSoup(body, 'lxml').select('script')
    frames = []
    for script in scripts:
        text = script.string or ''
        if (match := re.fullmatch(r'self\.__next_f\.push\((.*)\)', text, flags=re.S)):
            record = json.loads(match[1])
            if record[0] == 1:
                frames.append(record[1])
    payload = ''.join(frames)
    properties = list(re.finditer(r'"getProblem":(?=\{)', payload))
    if len(properties) != 1:
        raise ValueError('The page does not carry one public BIKO problem.')
    problem = json.JSONDecoder().raw_decode(payload[properties[0].end():])[0]
    if not problem['isPublic'] or problem['type'] != 'PROGRAMMING':
        raise ValueError('The BIKO page is outside the public programming collection.')
    revisions = [revision for revision in problem['latestStatementRevisions'] if revision['locale'] == 'ko']
    if len(revisions) != 1:
        raise ValueError('The BIKO page does not identify one Korean statement revision.')
    revision = revisions[0]
    if revision['content']['__typename'] != 'ProblemStatementContentMarkdownModel':
        return problem, revision, None
    markdown = revision['content']['text']
    if re.fullmatch(r'\$[0-9a-f]+', markdown):
        frame = re.search(rb'(?m)^' + markdown[1:].encode() + rb':T([0-9a-f]+),', payload.encode())
        if not frame:
            raise ValueError('The statement text frame is missing from the source.')
        markdown = payload.encode()[frame.end():frame.end() + int(frame[1], 16)].decode('utf-8')
    if not markdown.strip():
        raise ValueError('The BIKO statement revision is empty.')
    return problem, revision, markdown


def biko_sources(directory, wanted_titles):
    sources = {}
    for path in sorted(directory.glob('*.html')):
        body = path.read_bytes()
        title = BeautifulSoup(body, 'lxml').title
        if not title or title.get_text(strip=True).removesuffix(' | BIKO') not in wanted_titles:
            continue
        problem, revision, markdown = biko_problem(body)
        if problem['problemId'] != path.stem:
            raise ValueError(f'BIKO identity does not match the cached filename: {path}.')
        if markdown is None:
            continue
        for member in problem['sourceCollectionsWithIndex']:
            title = member['problemCollection']['title']
            match = re.fullmatch(r'KOI (2013|2015) 전국본선 (초등부|중등부|고등부)', title)
            if not match:
                continue
            key = (problem['title'], int(match[1]), match[2], str(member['index']))
            if key in sources:
                raise ValueError(f'Ambiguous BIKO source for {key}.')
            sources[key] = (problem, revision, markdown, body, member)
    return sources


def local_images(markdown, output, inputs, session, biko_id):
    assets = {}
    count = 0

    def keep(match):
        nonlocal count
        count += 1
        alt, url = match.groups()
        if not urlsplit(url).path.startswith(f'/problem/{biko_id}/statement/images/'):
            raise ValueError(f'Image URL does not belong to the bound BIKO task: {url}.')
        cached = inputs / 'biko-source-cache' / 'images' / digest(url.encode())
        if cached.is_file():
            body = cached.read_bytes()
        else:
            with session.get(url, timeout=(8, 20), allow_redirects=False) as response:
                if response.status_code != 200:
                    raise ValueError(f'BIKO image returned HTTP {response.status_code}: {url}.')
                body = response.content
            time.sleep(.2)
        extension = next((ext for header, ext in IMAGE_FORMATS if body.startswith(header)), None)
        if not extension:
            raise ValueError(f'Unexpected BIKO figure format: {url}.')
        with fitz.open(stream=body) as document:
            if document.is_pdf or document.page_count != 1:
                raise ValueError(f'Invalid BIKO figure: {url}.')
        write_file(cached, body, keep=True)
        sha = digest(body)
        name = sha + extension
        write_file(output / 'assets' / name, body, keep=True)
        path = f'../assets/{name}'
        alt = alt or f'그림 {count}'
        info = assets.setdefault(path, {'data': body, 'locations': []})
        info['locations'].append({'kind': 'image', 'path': path, 'sha256': sha, 'source_url': url,
                                  'locator': {'ordinal': count}, 'alt': alt})
        return f'![{alt}]({path})'

    return IMAGE.sub(keep, markdown), assets


def ceoi_pdf(page, body, article, item, contest, inputs):
    frames = article.select('iframe[src]')
    if len(frames) != 1 or article.get_text(strip=True):
        raise ValueError('The CEOI viewer does not identify one PDF statement.')
    viewer = urlsplit(frames[0]['src'])
    target = parse_qs(viewer.query).get('file', [])
    if (not viewer.path.endswith('/pdfjs/web/viewer.html') or target != [item['url']]
            or urlsplit(item['url']).hostname != 'static.oj.uz'):
        raise ValueError('The CEOI PDF is not linked by the saved problem page.')
    pdf = verified_input(inputs, item)
    native = urlsplit(page['url']).path.rsplit('/', 1)[-1].split('_', 1)[1].casefold()
    day_match = re.search(r'\bDay ([12])\b', contest['title'])
    with fitz.open(stream=pdf) as document:
        headers = [line.strip() for line in document[0].get_text().splitlines()[:14]]
        task_names = {line.casefold().removeprefix('task: ') for line in headers}
        if (not document.is_pdf or native not in task_names or not day_match
                or not any(f'Contest Day {day_match[1]}' in line for line in headers)
                or not any(str(contest['year']) in line for line in headers)):
            raise ValueError('The PDF title block disagrees with the CEOI task or edition.')
    return {'html': body, 'pdf': pdf}


def saved_ojuz_fragment(page, article, inputs, output):
    by_url = {asset['url']: asset for asset in page['assets'] if asset['status'] == 'verified_bytes'}

    def read_image(url):
        if url not in by_url:
            raise ValueError(f'No verified oj.uz image for {url}.')
        data = verified_input(inputs, by_url[url])
        extension = next((ext for header, ext in IMAGE_FORMATS if data.startswith(header)), None)
        if not extension:
            raise ValueError(f'Unexpected oj.uz figure format: {url}.')
        return data, extension, None

    fragment, assets = statement_fragment(article, page['url'], read_image, output)
    try:
        return checked_markdown(fragment, page['url']), assets
    except ValueError:
        # Keep HTML for formatting that GFM cannot express, such as merged table cells and underline.
        soup = BeautifulSoup(fragment, 'html.parser')
        blocks = {}
        for node in soup.select('table, p:has(u), p:has(sup), p:has(sub)'):
            if node.find_parent('table'):
                continue
            text = str(node)
            marker = f'CorpusBlock{len(blocks)}{digest(text.encode())}'
            stub = soup.new_tag('p')
            stub.string = marker
            node.replace_with(stub)
            blocks[marker] = text
        markdown = checked_markdown(soup.decode_contents(), page['url'])
        for marker, text in blocks.items():
            if markdown.count(marker) != 1:
                raise ValueError(f'Failed to restore a source block in {page["url"]}.')
            markdown = markdown.replace(marker, text)
        expected = comparable(json.loads(pandoc(fragment, HTML, 'json'))['blocks'], from_html=True)
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
        if actual != expected:
            raise ValueError(f'Restored Markdown changed the source blocks in {page["url"]}.')
        return markdown, assets


def import_statements(output, catalog, manifest):
    from playwright.sync_api import sync_playwright

    inputs = output / 'inputs'
    tasks = read_json(inputs / 'verified-ojuz-statement-inputs.json')
    known = {problem['id']: problem for problem in catalog['problems']}
    titles = {known[item['source_page']['problem_id']]['title'] for item in tasks if 'statement_pdf' not in item}
    sources = biko_sources(inputs / 'biko-source-cache', titles)
    counts = Counter()
    failures = []
    with requests.Session() as session, sync_playwright() as runtime, runtime.chromium.launch() as browser:
        for item in tasks:
            page = item['source_page']
            pid = page['problem_id']
            problem = known[pid]
            if problem['link']['ojuz'] != page['url']:
                raise ValueError(f'Staged judge source changed for {pid}.')
            body = verified_input(inputs, page)
            soup = BeautifulSoup(body, 'lxml')
            article = soup.select_one('#statement')
            if article is None or soup.title.get_text(strip=True) != page['title']:
                raise ValueError(f'Invalid saved source page for {pid}.')
            memberships = manifest['problems'][pid]['memberships']
            assets = []
            try:
                if statement_pdf := item.get('statement_pdf'):
                    contest_id = memberships[0]['contest_id']
                    parts = ceoi_pdf(page, body, article, statement_pdf, manifest['contests'][contest_id], inputs)
                    url, language, method = statement_pdf['url'], 'en', 'pdf'
                    locator = {'viewer': page['url'], 'anchor': 'statement'}
                else:
                    matches = []
                    for member in memberships:
                        cid = member['contest_id']
                        edition = manifest['contests'][cid]
                        key = (problem['title'], int(edition['year']), SCHOOL.get(edition['category'][-1]), str(member['index']))
                        if key in sources:
                            matches.append((cid, sources[key]))
                    if matches and len({rest[0]['problemId'] for _, rest in matches}) == 1:
                        contest_id, (source, revision, markdown, html_body, membership) = matches[0]
                        biko_id = source['problemId']
                        markdown, images = local_images(markdown, output, inputs, session, biko_id)
                        method = 'markdown'
                        url = f'https://www.biko.kr/problem/{biko_id}'
                        locator = {'problem_id': biko_id, 'revision': revision['version'],
                                   'collection': membership['problemCollection']['title'], 'index': membership['index']}
                    elif not matches and item['status'] == 'verified_source_bytes':
                        contest_id = memberships[0]['contest_id']
                        markdown, images = saved_ojuz_fragment(page, article, inputs, output)
                        method = 'html'
                        url, html_body, locator = page['url'], body, {'anchor': 'statement'}
                    else:
                        raise ValueError('The saved sources do not identify one complete statement.')
                    language = 'ko'
                    pdf = render_pdf(browser, problem['title'], markdown, images, language)
                    with fitz.open(stream=pdf) as rendered:
                        if problem['title'] not in rendered[0].get_text():
                            raise ValueError('The rendered PDF lost the Korean title.')
                    parts = {'html': html_body, 'md': markdown.encode('utf-8'), 'pdf': pdf}
                    assets = sorted((location for asset in images.values() for location in asset['locations']),
                                    key=lambda asset: asset['locator']['ordinal'])
                receipt = {'contest_id': contest_id, 'url': url, 'judge_url': page['url'], 'locator': locator,
                           'method': method, 'language': language, 'assets': assets, 'render_version': 2,
                           **{extension + '_sha256': digest(data) for extension, data in parts.items()}}
                target = inputs / 'judge-statements' / pid / 'statement'
                for extension, data in parts.items():
                    write_file(target.with_suffix(f'.{extension}'), data)
                write_file(target.with_suffix('.json'), json_text(receipt).encode('utf-8'))
                counts[method] += 1
                counts['figures'] += len(assets)
            except (ValueError, OSError, requests.RequestException) as error:
                failures.append({'problem_id': pid, 'judge_url': page['url'], 'error': str(error)})
    write_file(inputs / 'judge-statement-import-report.json',
               json_text({'counts': counts, 'failures': failures}).encode('utf-8'))
    print(dict(counts), flush=True)
    if failures:
        print(json_text(failures), flush=True)
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output = args.output.resolve()
    catalog = read_json(output / 'inputs/catalog.json')
    if 'data' in catalog:
        catalog = catalog['data']
    import_statements(output, catalog, read_json(output / 'manifest.json'))


if __name__ == '__main__':
    main()
