"""Offline, resumable corpus pilot: deterministic conversion, review reuse, and exceptions.

Never installs into the corpus. No model client or network fetching is implemented.
Run `benchmark` to distinguish fresh conversion from reuse of existing PDF reviews.
"""
from argparse import ArgumentParser
from collections import Counter
from contextlib import contextmanager
import copy
import fcntl
import gzip
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fitz
from bs4 import BeautifulSoup

from corpus import hand_checked
from corpus.export_problem_corpus import (
    DEFAULT_OUTPUT, DEFAULT_TRANSCRIPTIONS, PdfStore, extract_text, json_text,
    physical_page, read_json, reviewed_transcription, split_problem, write_file,
)
from corpus.sources.import_usaco_corpus_html import (
    HTML, MARKDOWN, checked_markdown, comparable, pandoc, render_pdf, statement_fragment,
)
from storage.archive import LOCAL_ROOT

SCHEMA = 1
ROLES = {'statement', 'editorial'}
PROFILE = 'atcoder-statement-v1'


def digest(body):
    return hashlib.sha256(body).hexdigest()


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def save(path, value):
    write_file(Path(path), json_text(value).encode())


def inside(root, relative):
    path = (root / relative).resolve()
    if Path(relative).is_absolute() or not path.is_relative_to(root.resolve()):
        raise ValueError('An artifact path escapes its root.')
    return path


class Cache:
    """A stage is committed atomically; abandoned staging is never a cache hit."""

    def __init__(self, output, environment):
        self.output = output
        self.environment = environment
        self.events = []

    def step(self, name, inputs, build):
        identity = {'schema': SCHEMA, 'stage': name, 'inputs': inputs,
                    'environment': self.environment}
        key = digest(json.dumps(identity, sort_keys=True).encode())
        target = self.output / 'cache' / name / key
        marker = target / 'complete.json'
        started = time.monotonic()
        if marker.exists():
            try:
                receipt = read_json(marker)
            except (ValueError, OSError):
                receipt = {'identity': None, 'artifacts': []}
            valid = (isinstance(receipt, dict) and receipt.get('identity') == identity
                     and isinstance(receipt.get('artifacts'), list) and 'result' in receipt
                     and all(isinstance(item, dict) and isinstance(item.get('path'), str)
                             and isinstance(item.get('sha256'), str)
                             and inside(target, item['path']).is_file()
                             and sha(inside(target, item['path'])) == item['sha256']
                             for item in receipt['artifacts']))
            if valid:
                self.events.append({'stage': name, 'key': key, 'cached': True,
                                    'seconds': time.monotonic() - started})
                return target, receipt['result']
            # Only this runner's corrupt cache is removed; the corpus is read-only.
            shutil.rmtree(target)
        elif target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=key + '.staging-', dir=target.parent))
        try:
            result = build(staging)
            artifacts = [{'path': str(p.relative_to(staging)), 'sha256': sha(p)}
                         for p in sorted(staging.rglob('*')) if p.is_file()]
            save(staging / 'complete.json', {'identity': identity, 'result': result,
                                            'artifacts': artifacts})
            os.replace(staging, target)
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        self.events.append({'stage': name, 'key': key, 'cached': False,
                            'seconds': time.monotonic() - started})
        return target, result


@contextmanager
def single_writer(output):
    output.mkdir(parents=True, exist_ok=True)
    with (output / '.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Another pipeline owns this output directory.') from error
        yield


def environment():
    dependencies = [Path(__file__), ROOT / 'corpus/export_problem_corpus.py',
                    ROOT / 'corpus/sources/import_usaco_corpus_html.py',
                    ROOT / 'corpus/sources/native_pdf_figures.py',
                    ROOT / 'corpus/sources/native_corpus_resources.py']
    # render_pdf uses system serif/monospace fallbacks. Pin the available font
    # inventory so a font package change cannot silently reuse an old rendering.
    font_paths = subprocess.run(['fc-list', '--format=%{file}\n'], capture_output=True,
                                text=True, check=True).stdout.splitlines()
    fonts = {name: sha(Path(name)) for name in sorted(set(font_paths)) if Path(name).is_file()}
    return {'implementation': {str(p.relative_to(ROOT)): sha(p) for p in dependencies},
            'pymupdf': fitz.VersionBind,
            'beautifulsoup4': importlib.metadata.version('beautifulsoup4'),
            'playwright': importlib.metadata.version('playwright'),
            'font_inventory_sha256': digest(json.dumps(fonts, sort_keys=True).encode()),
            'pandoc': subprocess.run(['pandoc', '--version'], capture_output=True,
                                     text=True, check=True).stdout.splitlines()[0]}


class Pipeline:
    def __init__(self, corpus, output, batch, *, archive=LOCAL_ROOT,
                 transcriptions=DEFAULT_TRANSCRIPTIONS):
        self.corpus = Path(corpus).resolve()
        self.output = Path(output).resolve()
        if (self.output.is_relative_to(self.corpus)
                or self.corpus.is_relative_to(self.output)
                or hand_checked(self.output)):
            raise ValueError('Use an isolated output outside the corpus and raw inputs.')
        self.archive = Path(archive)
        self.transcriptions = Path(transcriptions)
        self.batch = read_json(batch) if isinstance(batch, (str, Path)) else copy.deepcopy(batch)
        if self.batch.get('schema_version') != SCHEMA:
            raise ValueError('Unsupported batch schema.')
        self.manifest_hash = sha(self.corpus / 'manifest.json')
        if self.batch.get('baseline_manifest_sha256') != self.manifest_hash:
            raise ValueError('The batch baseline manifest changed; re-plan explicitly.')
        self.manifest = read_json(self.corpus / 'manifest.json')
        self.archives = read_json(self.corpus / 'inputs/archive-index.json')
        self.budgets = self.batch.get('budgets', {})
        self.targets = self.batch['targets']
        identities = [(t['problem_id'], t['role']) for t in self.targets]
        if len(identities) != len(set(identities)) or not identities:
            raise ValueError('A batch needs unique problem-role targets.')
        if len(identities) > self.budgets.get('max_roles', 20):
            raise ValueError('Batch exceeds its role budget.')
        if self.budgets.get('max_ai_calls', 0) != 0:
            raise ValueError('This offline pilot supports zero AI calls only.')
        for name, default in [('max_seconds', 180), ('max_native_pages', 50),
                              ('max_ai_input_characters', 12000),
                              ('max_ai_output_tokens', 3000), ('max_ai_attempts', 1)]:
            value = self.budgets.get(name, default)
            if type(value) is not int or value < 1:
                raise ValueError('A pipeline budget must be a positive integer: ' + name)
        for pid, role in identities:
            if role not in ROLES or pid not in self.manifest['problems']:
                raise ValueError('Unknown role or problem identity.')
        self.cache = Cache(self.output, environment())
        self.browser = None
        self.pages_seen = set()

    def material(self, target):
        return self.manifest['problems'][target['problem_id']]['materials'][target['role']]

    def binding(self, target):
        material = self.material(target)
        source = material.get('preferred_source') or {}
        memberships = self.manifest['problems'][target['problem_id']]['memberships']
        bound_contests = {m['contest_id'] for m in memberships}
        if (target['role'] == 'statement' and source.get('method') == 'html'
                and urlsplit(source.get('url', '')).hostname == 'atcoder.jp'):
            prefix = self.corpus / 'inputs/judge-statements' / target['problem_id'] / 'statement'
            review = read_json(prefix.with_suffix('.json'))
            if (review.get('judge') != 'atcoder' or review['url'] != source['url']
                    or review['contest_id'] not in bound_contests
                    or review['contest_id'] != source['contest_id']
                    or source['source_sha256'] != review['html_sha256']
                    or sha(prefix.with_suffix('.html')) != review['html_sha256']):
                raise ValueError('AtCoder source identity or bytes changed.')
            return PROFILE, prefix, review
        if material.get('pdf'):
            pdf = material['pdf']
            source = pdf.get('source') or {}
            if source.get('contest_id') not in bound_contests:
                raise ValueError('Native PDF belongs to a different contest membership.')
            if pdf['kind'] not in ('archived', 'excerpt') or not source.get('archive_id'):
                return 'unsupported', None, None
            archive = self.archives.get(source['archive_id'])
            if not archive or archive['sha256'] != source.get('source_sha256'):
                raise ValueError('Native PDF source binding changed.')
            path = self.archive / archive['sha256']
            if sha(path) != archive['sha256'] or path.stat().st_size != archive['size']:
                raise ValueError('Native PDF source bytes changed.')
            if sha(self.corpus / pdf['path']) != pdf['sha256']:
                raise ValueError('Selected corpus PDF bytes changed.')
            return 'native-pdf-v1', path, source
        return 'unsupported', None, None

    def plan(self):
        rows = []
        for target in self.targets:
            profile, _, _ = self.binding(target)
            rows.append({**target, 'title': self.manifest['problems'][target['problem_id']]['title'],
                         'profile': profile,
                         'fresh_policy': 'deterministic-structure-check' if profile == PROFILE
                         else 'partial-with-review-request',
                         'review_reuse_available': profile == 'native-pdf-v1' and (
                             self.transcriptions / 'problems' /
                             (target['problem_id'] + '.' + target['role'] + '.json')).exists()})
        return {'schema_version': SCHEMA, 'baseline_manifest_sha256': self.manifest_hash,
                'targets': rows, 'budgets': self.budgets, 'model_calls': 0,
                'network_requests': 0, 'global_install_supported': False}

    def html_fragment(self, prefix, review, output):
        soup = BeautifulSoup(prefix.with_suffix('.html').read_bytes(), 'lxml')
        if review['locator'].get('anchor') != 'task-statement':
            raise ValueError('Unrecognized AtCoder source anchor.')
        selection = soup.select('#task-statement ' + review['locator']['selector'])
        if len(selection) != 1:
            raise ValueError('Native source language container is ambiguous.')
        content = selection[0]
        if content.select('iframe,object,embed,video,audio,svg,canvas'):
            raise ValueError('Unsupported source media requires an explicit profile.')
        for element in content.select('var'):
            element.replace_with('$' + element.get_text() + '$')

        def image(url):
            path = self.corpus / 'inputs/atcoder-source-cache' / digest(url.encode())
            if not path.is_file():
                raise ValueError('Native image is absent from the offline source cache.')
            raw = path.read_bytes()
            extension = next((ext for signature, ext in [
                (b'\x89PNG\r\n\x1a\n', '.png'), (b'\xff\xd8\xff', '.jpg'),
                (b'GIF87a', '.gif'), (b'GIF89a', '.gif')] if raw.startswith(signature)), None)
            if extension is None:
                raise ValueError('Unrecognized native image format.')
            return raw, extension, None

        fragment, assets = statement_fragment(content, review['url'], image, output)
        expected = comparable(json.loads(pandoc(fragment, HTML, 'json'))['blocks'], from_html=True)
        return fragment, assets, expected, soup

    def html_job(self, target, prefix, review):
        # Cached source images are verified independently of the candidate Markdown.
        bindings = []
        for asset in review['assets']:
            native = self.corpus / 'inputs/atcoder-source-cache' / digest(asset['source_url'].encode())
            if sha(native) != asset['sha256']:
                raise ValueError('Native image cache bytes changed.')
            bindings.append({'url': asset['source_url'], 'sha256': sha(native)})
        inputs = {'profile': PROFILE, 'target': target, 'source': review['html_sha256'],
                  'url': review['url'], 'contest_id': review['contest_id'],
                  'locator': review['locator'], 'assets': bindings,
                  'language': review['language'],
                  'runtime': sha(self.corpus / 'inputs/renderers/mathjax-3.2.2-tex-svg-full.js'),
                  'browser_version': self.browser.version}

        def build(folder):
            fragment, assets, expected, soup = self.html_fragment(prefix, review, folder)
            markdown = checked_markdown(fragment, review['url'])
            write_file(folder / 'problems/candidate.md', markdown.encode())
            save(folder / 'source-AST.json', expected)
            save(folder / 'source-assets.json', [a for v in assets.values() for a in v['locations']])
            verify_html_candidate(folder)
            issues, renderer = [], {}
            heading = soup.select_one('#main-container h3')
            if heading is None:
                raise ValueError('Native page title is missing.')
            pdf = render_pdf(self.browser, heading.get_text(' ', strip=True), markdown,
                             assets, review['language'],
                             mathjax=self.corpus / 'inputs/renderers/mathjax-3.2.2-tex-svg-full.js',
                             source_issues=issues, renderer_info=renderer)
            write_file(folder / 'candidate.pdf', pdf)
            if issues:
                raise ValueError('Renderer issues: ' + '; '.join(issues))
            document = json.loads(pandoc(markdown, MARKDOWN, 'json'))
            return {'status': 'validated', 'decision': 'fresh-deterministic-conversion',
                    'profile': PROFILE, 'assets': read_json(folder / 'source-assets.json'),
                    'source_sha256': review['html_sha256'],
                    'source_url': review['url'], 'renderer': renderer,
                    'math_expressions': len(find_nodes(document, 'Math')),
                    'literal_blocks': len(find_nodes(document, 'CodeBlock')),
                    'ai_needed': False, 'ready_claim': 'native-HTML-structure-and-render-checks',
                    'source_review_reused': False}

        return self.cache.step('html-convert', inputs, build)

    def native_pdf(self, target, original, source):
        material = self.material(target)['pdf']
        inputs = {'target': target, 'source': source, 'expected_pdf_sha256': material['sha256']}

        def build(folder):
            store = PdfStore(folder, self.archive, self.archives)
            raw = {'archiveId': source['archive_id'], 'url': source['url']}
            selected = store.selected_pdf(raw, source.get('locator') or {})
            if not selected or selected.digest != material['sha256']:
                raise ValueError('Source reconstruction differs from the selected PDF.')
            write_file(folder / 'candidate.pdf', selected.path.read_bytes())
            # The production splitter and reviewed PDF are independent comparison inputs.
            from corpus.check_problem_corpus import same_page, same_region, same_region_links
            checks = []
            with fitz.open(original) as native, fitz.open(selected.path) as derived:
                locator = source.get('locator') or {}
                for i, page in enumerate(derived, 1):
                    number = physical_page(locator, i)
                    if locator.get('regions'):
                        region = locator['regions'][i - 1]
                        equivalent = same_region(page, native, region) and same_region_links(
                            page, native[number - 1], region, source['url'])
                    else:
                        if native[number - 1].get_links() or page.get_links():
                            raise ValueError('Whole-page PDF navigation requires its own profile.')
                        equivalent = same_page(page, native[number - 1])
                    if not equivalent:
                        raise ValueError('A reconstructed native PDF page differs from its source.')
                    checks.append({'excerpt_page': i, 'physical_source_page': number,
                                   'production_source_page_comparison_passed': True})
            save(folder / 'native-page-checks.json', checks)
            return {'pdf_sha256': selected.digest, 'kind': selected.kind,
                    'page_checks': len(checks), 'source': source,
                    'PDF_matches_previously_reviewed_bytes': True}

        folder, result = self.cache.step('native-pdf', inputs, build)
        return folder, result

    def capture_page(self, original, source, number):
        self.pages_seen.add((source['source_sha256'], number))
        if len(self.pages_seen) > self.budgets.get('max_native_pages', 50):
            raise ValueError('Batch exceeds its native page budget.')

        def build(folder):
            with fitz.open(original) as document:
                page = document[number - 1]
                raw = page.get_text('rawdict', flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
                drawings = page.get_drawings()
                data = {'page': number, 'source_sha256': source['source_sha256'],
                        'rect': list(page.rect), 'raw_glyphs': raw,
                        'drawing_groups': len(drawings),
                        'bitmap_placements': len(page.get_image_info()),
                        'fonts': page.get_fonts(full=True)}
                write_file(folder / 'native.json.gz', gzip.compress(
                    json_text(data).encode(), mtime=0))
            return {'page': number, 'glyph_payload': 'native.json.gz',
                    'drawing_groups': data['drawing_groups'],
                    'bitmap_placements': data['bitmap_placements']}

        return self.cache.step('pdf-page', {'source_sha256': source['source_sha256'],
                                           'page': number}, build)

    def pdf_job(self, target, original, source, mode):
        native_folder, native = self.native_pdf(target, original, source)
        pdf = native_folder / 'candidate.pdf'
        locator = source.get('locator') or {}
        with fitz.open(pdf) as selected:
            numbers = sorted({physical_page(locator, i) for i in range(1, len(selected) + 1)})
        page_records = [self.capture_page(original, source, n) for n in numbers]
        review_prefix = self.transcriptions / 'problems' / (
            target['problem_id'] + '.' + target['role'])
        # A suffix is not a role separator: keep the UUID.role basename intact.
        review_path = Path(str(review_prefix) + '.json')
        md_path = Path(str(review_prefix) + '.md')
        reuse = mode == 'reviewed' and review_path.exists() and md_path.exists()
        inputs = {'target': target, 'source': source, 'pdf_sha256': native['pdf_sha256'],
                  'mode': 'reviewed' if reuse else 'fresh'}
        assets = []
        if reuse:
            review = read_json(review_path)
            if review.get('status') != 'ready':
                raise ValueError('An existing partial review cannot become ready by reuse.')
            assets = review['assets']
            inputs.update(review_sha256=sha(review_path), markdown_sha256=sha(md_path),
                          assets=[{'path': a['path'], 'sha256': sha(
                              self.transcriptions / 'assets' / Path(a['path']).name)} for a in assets])

        def build(folder):
            write_file(folder / 'candidate.pdf', pdf.read_bytes())
            if reuse:
                for asset in assets:
                    raw = self.transcriptions / 'assets' / Path(asset['path']).name
                    if sha(raw) != asset['sha256']:
                        raise ValueError('An approved native asset changed.')
                    write_file(folder / 'assets' / raw.name, raw.read_bytes())
                store = PdfStore(folder, self.archive, self.archives)
                from corpus.export_problem_corpus import Pdf
                selected = Pdf(native['pdf_sha256'], pdf, native['kind'])
                result = reviewed_transcription(self.transcriptions, store,
                    target['problem_id'], target['role'], selected, source)
                if result['status'] != 'ready':
                    raise ValueError('Production transcription validator rejected review reuse.')
                write_file(folder / 'problems/candidate.md', result['body'].encode())
                write_file(folder / 'approved-review.json', review_path.read_bytes())
                verify_reviewed_candidate(folder, source, native['pdf_sha256'])
                return {'status': 'ready', 'decision': 'unchanged-approved-review-reused',
                        'profile': 'reviewed-pdf-v1', 'source': source, 'assets': assets,
                        'ai_needed': False, 'source_review_reused': True,
                        'fresh_transcription_proved': False}
            from corpus.export_problem_corpus import Pdf
            body = extract_text(Pdf(native['pdf_sha256'], pdf, native['kind']))
            write_file(folder / 'problems/candidate.md', body.encode())
            return {'status': 'partial', 'decision': 'native-PDF-draft-needs-source-review',
                    'profile': 'pdf-text-draft-v1', 'source': source, 'assets': [],
                    'ai_needed': True, 'source_review_reused': False,
                    'reasons': ['pdf-text-is-not-a-reviewed-Markdown-transcription'],
                    'native_pages': numbers,
                    'native_page_evidence': [str(p.relative_to(self.output)) for p, _ in page_records],
                    'drawing_groups': sum(r['drawing_groups'] for _, r in page_records),
                    'bitmap_placements': sum(r['bitmap_placements'] for _, r in page_records),
                    'artwork_completeness_in_Markdown_proved': False}

        return self.cache.step('pdf-transcription', inputs, build)

    def run(self, mode):
        started = time.monotonic()
        self.cache.events = []
        rows, exceptions = [], []
        from playwright.sync_api import sync_playwright
        requests = []
        with sync_playwright() as runtime, runtime.chromium.launch() as browser:
            self.browser = browser
            # Existing render_pdf uses data URIs/local fonts. Any attempted network is denied.
            def refuse(route):
                requests.append(route.request.url)
                route.abort()

            def configure(page):
                page.set_default_timeout(15000)
                page.route('http://**/*', refuse)
                page.route('https://**/*', refuse)

            browser.on('page', configure)
            for target in self.targets:
                if time.monotonic() - started > self.budgets.get('max_seconds', 180):
                    raise ValueError('Batch exceeded its elapsed-time budget; completed stages remain cached.')
                try:
                    profile, path, binding = self.binding(target)
                    if profile == PROFILE:
                        folder, result = self.html_job(target, path, binding)
                    elif profile == 'native-pdf-v1':
                        folder, result = self.pdf_job(target, path, binding, mode)
                    else:
                        raise ValueError('No supported deterministic source adapter.')
                    row = {**target, **result, 'artifact_root': str(folder.relative_to(self.output)),
                           'Markdown_sha256': sha(folder / 'problems/candidate.md'),
                           'PDF_sha256': sha(folder / 'candidate.pdf')}
                except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
                    row = {**target, 'status': 'failed', 'decision': 'blocked-by-validation',
                           'reason': str(error), 'ai_needed': False}
                rows.append(row)
                if row.get('ai_needed'):
                    request = {'problem_id': target['problem_id'], 'role': target['role'],
                               'source_sha256': row['source']['source_sha256'],
                               'reason': row['reasons'], 'artifact_root': row['artifact_root'],
                               'native_pages': row['native_pages'],
                               'max_input_characters': self.budgets.get('max_ai_input_characters', 12000),
                               'max_output_tokens': self.budgets.get('max_ai_output_tokens', 3000),
                               'max_attempts': self.budgets.get('max_ai_attempts', 1),
                               'execution': 'disabled-in-this-zero-AI-batch'}
                    draft = inside(self.output, row['artifact_root']) / 'problems/candidate.md'
                    text = draft.read_text()
                    limit = request['max_input_characters']
                    request['draft_path'] = str(draft.relative_to(self.output))
                    request['draft_sha256'] = sha(draft)
                    # Never silently truncate source or include image/base64 payloads.
                    request['scope_requires_split'] = len(text) > limit
                    request['bounded_text'] = text if len(text) <= limit else None
                    request['source_size_characters'] = len(text)
                    request['source_evidence'] = row['native_page_evidence']
                    exceptions.append(request)
        if sha(self.corpus / 'manifest.json') != self.manifest_hash:
            raise ValueError('The corpus changed during this isolated run.')
        return {'schema_version': SCHEMA, 'mode': mode, 'records': rows,
                'counts': dict(Counter(r['status'] for r in rows)),
                'profiles': dict(Counter(r.get('profile', 'unsupported') for r in rows)),
                'elapsed_seconds': time.monotonic() - started,
                'cache_hits': sum(e['cached'] for e in self.cache.events),
                'stages_executed': sum(not e['cached'] for e in self.cache.events),
                'stage_events': self.cache.events, 'exceptions': exceptions,
                'model_calls': 0, 'model_input_tokens': 0, 'model_output_tokens': 0,
                'token_accounting_scope': 'pipeline model calls only; excludes development conversation',
                'network_requests': 0, 'network_attempts_blocked': len(requests),
                'global_install_performed': False,
                'baseline_manifest_sha256_unchanged': self.manifest_hash}


def find_nodes(value, name):
    if isinstance(value, dict):
        return ([value['c']] if value.get('t') == name else []) + [
            x for child in value.values() for x in find_nodes(child, name)]
    if isinstance(value, list):
        return [x for child in value for x in find_nodes(child, name)]
    return []


def verify_html_candidate(folder):
    """Compare source AST and literal blocks, even if a caller recomputes file hashes."""
    expected = read_json(folder / 'source-AST.json')
    document = json.loads(pandoc((folder / 'problems/candidate.md').read_text(), MARKDOWN, 'json'))
    actual = comparable(document['blocks'], from_html=False)
    if actual != expected:
        raise ValueError('Candidate prose, math, code, table, link or image structure differs from native HTML.')
    for asset in read_json(folder / 'source-assets.json'):
        path = folder / 'assets' / Path(asset['path']).name
        reference = (folder / 'problems' / asset['path']).resolve()
        if reference != path.resolve() or not path.is_file() or sha(path) != asset['sha256']:
            raise ValueError('Candidate asset bytes differ from the source asset.')


def verify_reviewed_candidate(folder, source, pdf_sha256):
    review = read_json(folder / 'approved-review.json')
    if (review.get('status') != 'ready' or review.get('issues')
            or review.get('source') != source or review.get('pdf_sha256') != pdf_sha256
            or sha(folder / 'candidate.pdf') != pdf_sha256
            or sha(folder / 'problems/candidate.md') != review.get('markdown_sha256')):
        raise ValueError('Candidate differs from its complete source-bound PDF review.')
    with fitz.open(folder / 'candidate.pdf') as document:
        if review['reviewed_pdf_pages'] != list(range(1, len(document) + 1)):
            raise ValueError('A review does not cover every selected PDF page.')
    links = re.findall(r'\.\./assets/[0-9a-f]{64}\.[a-zA-Z0-9]+',
                       (folder / 'problems/candidate.md').read_text())
    if Counter(links) != Counter(a['path'] for a in review['assets']):
        raise ValueError('Candidate artwork placements differ from its approved review.')
    for asset in review['assets']:
        path = folder / 'assets' / Path(asset['path']).name
        reference = (folder / 'problems' / asset['path']).resolve()
        if reference != path.resolve() or not path.is_file() or sha(path) != asset['sha256']:
            raise ValueError('Candidate native artwork changed.')


def fault_probes(pipeline, reviewed_report):
    """Mutate isolated copies of actual pilot artifacts; never modify cached gold."""
    rows = reviewed_report['records']
    html = [r for r in rows if r.get('profile') == PROFILE]
    native = [r for r in rows if r.get('profile') == 'reviewed-pdf-v1']
    required = {'76d9c5a1-6bb9-4945-b92f-3b857e5e3713'}
    if (not html or not native or not required <= {r['problem_id'] for r in html}
            or not any(r['assets'] for r in html)
            or not any(a['path'].endswith('.svg') for r in native for a in r['assets'])
            or not any(a['path'].endswith('.png') for r in native for a in r['assets'])):
        return {'status': 'not-applicable', 'cases': [],
                'reason': 'These fault probes require the published mixed-format pilot fixtures.'}
    code_row = next(r for r in html if r['problem_id'] == '76d9c5a1-6bb9-4945-b92f-3b857e5e3713')
    image_row = next(r for r in html if r['assets'])
    svg_row = next(r for r in native if any(a['path'].endswith('.svg') for a in r['assets']))
    rgba_row = next(r for r in native if any(a['path'].endswith('.png') for a in r['assets']))
    cases = []

    def probe(name, row, change, source_change=None):
        with tempfile.TemporaryDirectory(prefix='fault-', dir=pipeline.output) as temporary:
            folder = Path(temporary) / 'copy'
            shutil.copytree(inside(pipeline.output, row['artifact_root']), folder)
            if row['profile'] == PROFILE:
                verify_html_candidate(folder)
            else:
                verify_reviewed_candidate(folder, row['source'], row['PDF_sha256'])
            change(folder)
            try:
                if row['profile'] == PROFILE:
                    verify_html_candidate(folder)
                else:
                    source = copy.deepcopy(row['source'])
                    if source_change:
                        source_change(source)
                    verify_reviewed_candidate(folder, source, row['PDF_sha256'])
            except (ValueError, OSError, RuntimeError) as error:
                cases.append({'case': name, 'rejected': True, 'reason': str(error),
                              'problem_id': row['problem_id'], 'role': row['role']})
            else:
                cases.append({'case': name, 'rejected': False,
                              'problem_id': row['problem_id'], 'role': row['role']})

    def edit_body(transform):
        def apply(folder):
            path = folder / 'problems/candidate.md'
            original = path.read_text()
            modified = transform(original)
            if original == modified:
                raise ValueError('Fault injection did not change its fixture.')
            write_file(path, modified.encode())
        return apply

    probe('missing-HTML-paragraph', html[0], edit_body(lambda s: '\n'.join(s.splitlines()[2:]) + '\n'))
    probe('changed-HTML-formula', html[0], edit_body(
        lambda s: re.sub(r'\$([^$\n]+)\$', lambda m: '$(' + m[1] + ')+1$', s, count=1)))
    probe('changed-native-sample-space', code_row, edit_body(lambda s: s.replace('4 50', '4  50', 1)))
    probe('omitted-HTML-figure', image_row, edit_body(lambda s: re.sub(r'<img\b[^>]*>', '', s, count=1)))
    probe('corrupted-HTML-image-bytes', image_row,
          lambda f: write_file(f / 'assets' / Path(image_row['assets'][0]['path']).name, b'corrupt'))
    probe('changed-reviewed-PDF-formula', native[0], edit_body(lambda s: s.replace('$n$', '$m$', 1)))
    probe('removed-publication-credit', native[0], edit_body(lambda s: s.replace('Copyright', '', 1)))
    probe('omitted-native-SVG-asset', svg_row,
          lambda f: (f / 'assets' / Path(svg_row['assets'][0]['path']).name).unlink())

    def change_alpha(folder):
        from PIL import Image
        path = folder / 'assets' / Path(rgba_row['assets'][0]['path']).name
        with Image.open(path) as image:
            pixels = image.convert('RGBA')
            r, g, b, a = pixels.getpixel((0, 0))
            pixels.putpixel((0, 0), (r, g, b, a ^ 1))
            pixels.save(path)

    probe('changed-one-alpha-sample', rgba_row, change_alpha)
    probe('wrong-native-source-binding', native[0], lambda f: None,
          lambda s: s.update(url=s['url'] + '#wrong-source'))

    def change_review(field, value):
        def apply(folder):
            review = read_json(folder / 'approved-review.json')
            review[field] = value
            save(folder / 'approved-review.json', review)
        return apply

    probe('incomplete-reviewed-page-coverage', native[0], change_review('reviewed_pdf_pages', [1]))
    probe('partial-review-presented-as-complete', native[0], change_review('status', 'partial'))
    probe('truncated-native-PDF', native[0], lambda f: write_file(
        f / 'candidate.pdf', (f / 'candidate.pdf').read_bytes()[:-20]))
    result = {'status': 'passed' if all(r['rejected'] for r in cases) else 'failed',
              'injected_faults': len(cases), 'rejected_faults': sum(r['rejected'] for r in cases),
              'false_acceptances_in_these_probes': sum(not r['rejected'] for r in cases),
              'cases': cases, 'original_artifacts_and_corpus_unchanged': True,
              'not_a_universal_semantic_fidelity_guarantee': True}
    save(pipeline.output / 'fault-probes.json', result)
    return result


def benchmark(pipeline):
    """Gold Markdown is read only after fresh/reviewed conversion runs finish."""
    runs = []
    for name, mode in [('fresh-cold', 'fresh'), ('fresh-warm', 'fresh'),
                       ('reviewed-cold', 'reviewed'), ('reviewed-warm', 'reviewed')]:
        report = pipeline.run(mode)
        save(pipeline.output / 'reports' / (name + '.json'), report)
        runs.append((name, report))
    faults = fault_probes(pipeline, runs[-1][1])
    comparisons = {}
    for name, report in runs:
        rows = []
        for row in report['records']:
            if row['status'] == 'failed':
                rows.append({**row, 'gold_comparison': 'not-available'})
                continue
            pid, role = row['problem_id'], row['role']
            _, _, bodies = split_problem((pipeline.corpus / 'problems' / (pid + '.md')).read_text(), pid)
            folder = inside(pipeline.output, row['artifact_root'])
            candidate = (folder / 'problems/candidate.md').read_text()
            exact = candidate.strip('\n') == bodies[role].strip('\n')
            assets = pipeline.material(row)['assets']
            rows.append({'problem_id': pid, 'role': role, 'status': row['status'],
                         'decision': row['decision'], 'Markdown_body_byte_exact': exact,
                         'assets_exact': row['assets'] == assets,
                         'PDF_byte_exact': sha(folder / 'candidate.pdf') == pipeline.material(row)['pdf']['sha256'],
                         'gold_review_reused': row['source_review_reused']})
        comparisons[name] = rows
    result = {'schema_version': SCHEMA, 'sample_roles': len(pipeline.targets),
              'sample_problems': len({r['problem_id'] for r in pipeline.targets}),
              'runs': {name: {k: v for k, v in r.items() if k not in (
                  'records', 'stage_events', 'exceptions')} for name, r in runs},
              'gold_comparisons': comparisons,
              'fault_probes': {k: v for k, v in faults.items() if k != 'cases'},
              'fresh_conversion_did_not_read_reviewed_Markdown': True,
              'fresh_PDF_page_bindings_reused': True,
              'sample_is_known_regression_data_not_unseen_holdout': True,
              'model_calls': 0, 'pipeline_AI_tokens': 0,
              'no_claim_that_PDF_text_drafts_are_faithful_Markdown': True,
              'global_corpus_unchanged': sha(pipeline.corpus / 'manifest.json') == pipeline.manifest_hash}
    if any(r['counts'].get('failed', 0) for _, r in runs):
        result['status'] = 'failed'
    elif faults['status'] == 'failed':
        result['status'] = 'failed'
    else:
        result['status'] = 'passed-with-explicit-PDF-review-boundary'
    save(pipeline.output / 'benchmark.json', result)
    save(pipeline.output / 'exceptions.json', runs[0][1]['exceptions'])
    return result


def main():
    started = time.monotonic()
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['plan', 'run', 'benchmark'])
    parser.add_argument('--corpus', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--batch', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--mode', choices=['fresh', 'reviewed'], default='fresh')
    args = parser.parse_args()
    pipeline = Pipeline(args.corpus, args.output, args.batch)
    with single_writer(pipeline.output):
        save(pipeline.output / 'plan.json', pipeline.plan())
        if args.command == 'benchmark':
            result = benchmark(pipeline)
            result['whole_command_seconds_before_final_report'] = time.monotonic() - started
            save(pipeline.output / 'benchmark.json', result)
            summary = {k: result[k] for k in ['status', 'sample_problems', 'sample_roles',
                       'fault_probes', 'model_calls', 'global_corpus_unchanged']}
            summary['runs'] = {name: {k: report[k] for k in ['counts', 'elapsed_seconds',
                               'cache_hits', 'stages_executed']} for name, report in result['runs'].items()}
            print(json_text(summary))
            if result['status'] == 'failed':
                raise SystemExit(1)
        elif args.command == 'run':
            result = pipeline.run(args.mode)
            save(pipeline.output / 'reports' / (args.mode + '.json'), result)
            save(pipeline.output / 'exceptions.json', result['exceptions'])
            print(json_text({k: result[k] for k in ['counts', 'elapsed_seconds', 'cache_hits',
                             'stages_executed', 'model_calls']}))
            if result['counts'].get('failed', 0):
                raise SystemExit(1)
        else:
            print(json_text(pipeline.plan()))


if __name__ == '__main__':
    main()
