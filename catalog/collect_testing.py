"""Collect problem types and packages from BOJ and oj.uz into local/testing/.

BOJ contest pages label their problems, for example as special judge. oj.uz pages give a
type, and a package with graders and samples. Pages already collected are skipped, so it
can be stopped and run again. scripts/upload_testing.py stores the result.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import requests  # noqa: E402
from catalog.fetch_raw_contests import atomic_json  # noqa: E402
from crawler.contracts import FetchContext, FetchError, FetchRequest  # noqa: E402
from crawler.fetch import FetchService  # noqa: E402
from crawler.sources.boj import problem_tables  # noqa: E402
from crawler.transport import SourceTransport  # noqa: E402

OUTPUT = ROOT / 'local/testing'
API = 'https://ps-checklist-api.arnoldpark03.workers.dev/api'
MAX_PACKAGE = 16 * 1024 * 1024
FIELDS = ('name', 'url', 'taskMode', 'sourceFlags', 'limits', 'samples', 'submission', 'statement', 'materials')


def catalog_pages(catalog):
    """Return the BOJ contest pages and oj.uz problem pages that the catalog links to."""
    contests = [link for item in catalog['contests'] if '/category/detail/' in (link := item['link'].get('boj') or '')]
    problems = [link for item in catalog['problems'] if (link := item['link'].get('ojuz'))]
    return [('boj', 'contest', link) for link in dict.fromkeys(contests)] + \
           [('ojuz', 'problem', link) for link in dict.fromkeys(problems)]


def package_links(problem):
    return [item['url'] for item in problem.get('materials') or [] if urlsplit(item['url']).hostname == 'static.oj.uz'
            and urlsplit(item['url']).scheme == 'https' and urlsplit(item['url']).path.lower().endswith('.zip')]


def download(url, target):
    """Save a package. Return why not, if it is too large to hold only graders and samples."""
    with requests.get(url, stream=True, timeout=(10, 60), allow_redirects=False) as response:
        if response.status_code != 200:
            return f'status {response.status_code}'
        body = b''
        for chunk in response.iter_content(65536):
            body += chunk
            if len(body) > MAX_PACKAGE:
                return 'larger than 16 MiB'
    temporary = target.with_suffix('.part')
    temporary.write_bytes(body)
    temporary.replace(target)


def boj_problems(transport, link):
    """Read the labels of every problem on the page. Some links lead to a page with several contests."""
    page = transport.get(link, FetchContext())
    tables = problem_tables(page.soup(), page.url)
    if not tables:
        raise FetchError('UPSTREAM_PARSE_ERROR', 'The page has no problem table.')
    return [{'url': item['url'], 'sourceFlags': item['sourceFlags']} for table in tables for item in table['problems']]


def collect(service, transport, source, entity, link, output):
    folder = output / source
    name = urlsplit(link).path.rstrip('/').rpartition('/')[2]
    result = {'url': link, 'fetchedAt': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    if entity == 'contest':
        result['problems'] = boj_problems(transport, link)
    else:
        data = service.fetch(FetchRequest.parse(f'/fetch/{source}/{entity}', {'url': link}))['data']
        result.update({field: data.get(field) for field in FIELDS}, packages=[])
        for number, address in enumerate(package_links(data), 1):
            folder.mkdir(parents=True, exist_ok=True)
            file = f'{name}-{number}.zip'
            problem = download(address, folder / file)
            result['packages'].append({'url': address, **({'skipped': problem} if problem else {'file': file})})
    atomic_json(folder / f'{name}.json', result)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--limit', type=int, help='Collect at most this many new pages of each judge.')
    parser.add_argument('--pause', type=float, default=1.5, help='Seconds between pages.')
    args = parser.parse_args()
    catalog = requests.get(API + '/catalog', timeout=60).json()['data']
    pages = [page for page in catalog_pages(catalog)
             if not (args.output / page[0] / f"{urlsplit(page[2]).path.rstrip('/').rpartition('/')[2]}.json").exists()]
    if args.limit:
        pages = [page for source in ('boj', 'ojuz') for page in [p for p in pages if p[0] == source][:args.limit]]
    print(f'{len(pages)} pages to collect.', flush=True)
    service, transport, failures, streak = FetchService(), SourceTransport(), [], 0
    for count, (source, entity, link) in enumerate(pages, 1):
        try:
            collect(service, transport, source, entity, link, args.output)
            streak = 0
        except (FetchError, requests.RequestException) as error:
            failures.append((link, getattr(error, 'code', type(error).__name__)))
            print(f'{link}: {failures[-1][1]} {error}', flush=True)
            # A page that does not exist says nothing about the site.
            streak += getattr(error, 'status', 503) != 404
            if streak >= 8:
                raise SystemExit('Eight pages in a row failed, so the site may be refusing. Try again later.')
            time.sleep(min(60, 5 * streak))
        if count % 50 == 0:
            print(f'{count} of {len(pages)}', flush=True)
        time.sleep(args.pause)
    print(f'Done. {len(pages) - len(failures)} collected, {len(failures)} failed. Run it again to retry those.')


if __name__ == '__main__':
    main()
