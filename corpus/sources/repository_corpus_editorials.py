"""Validate reviewed repository editorials and retain their original source text."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import unicodedata
from urllib.parse import urljoin

from bs4 import BeautifulSoup
import fitz

from corpus.sources.published_corpus_pdfs import LINKED_MARKDOWN_FORMAT, NATIVE_TEXT_FORMATS

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINDINGS = ROOT / 'raw/audit/problem-corpus-repository-editorials.json'
CONVERTER_VERSION = 1


def digest(body):
    return hashlib.sha256(body).hexdigest()


def bindings(path=DEFAULT_BINDINGS):
    if not path.is_file():
        return {}
    payload = json.loads(path.read_text())
    if payload.get('schema_version') != 1:
        raise ValueError('Unsupported repository editorial registry version.')
    records = {}
    for source in payload['sources']:
        pid = source['problem_id']
        if pid in records:
            raise ValueError('A repository editorial task has conflicting source bindings.')
        records[pid] = source
    return records


def text(body):
    return body.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')


def normalized_title(value):
    return ' '.join(unicodedata.normalize('NFKC', value).replace('’', "'").split()).casefold()


def pandoc(value, target):
    converted = subprocess.run(['pandoc', '--from', 'gfm-tex_math_gfm', '--to', target, '--preserve-tabs'],
                               input=value, text=True, capture_output=True, check=True)
    if converted.stderr:
        raise ValueError('Pandoc reported a repository Markdown conversion problem.')
    return converted.stdout


def source_urls(source):
    repository = source['repository_url']
    match = re.fullmatch(r'https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)', repository)
    revision = source['revision']
    member = source['file']
    path = PurePosixPath(member)
    if (not match or not re.fullmatch('[0-9a-f]{40}', revision)
            or path.is_absolute() or any(part in ('', '.', '..') for part in member.split('/'))
            or path.suffix not in ('.cpp', '.cc', '.cxx')
            or not re.fullmatch(r'[A-Za-z0-9_./-]+', member)):
        raise ValueError('A repository editorial needs a pinned revision and safe C++ source path.')
    root = f'https://raw.githubusercontent.com/{match[1]}/{match[2]}/{revision}/'
    return root + member, root + 'README.md'


def markdown(source, cpp, readme):
    source_urls(source)
    if (digest(cpp) != source['source_sha256'] or digest(readme) != source['readme_sha256']
            or hashlib.sha1(b'blob ' + str(len(cpp)).encode() + b'\0' + cpp).hexdigest()
            != source['git_blob_sha1']):
        raise ValueError('Repository source bytes differ from the reviewed revision.')
    raw = text(cpp)
    if not raw.startswith('/*') or '*/' not in raw:
        raise ValueError('A repository editorial needs its leading explanation comment.')
    explanation, implementation = raw[2:].split('*/', 1)
    lines = [line.strip() for line in explanation.splitlines() if line.strip()]
    if (not lines or lines[0] != source['heading']
            or f'Solution by {source["author"]}' not in lines or not implementation.strip()):
        raise ValueError('The repository explanation heading or author differs from its binding.')
    # Image-bearing documents need an adapter that archives those images too.
    if re.search(r'!\[|<(?:img|svg|picture|canvas|iframe|object|embed|video|audio)\b',
                 text(readme) + explanation, re.I):
        raise ValueError('Repository editorial images need explicit asset review.')

    def fenced(value, language):
        fence = '`' * max(3, 1 + max((len(run) for run in re.findall(r'`+', value)), default=0))
        return fence + language + '\n' + value + '\n' + fence + '\n'

    context = text(readme)
    result = context + '\n\n' + fenced(explanation, 'text') + '\n' + fenced(implementation, 'cpp')

    def parsed(value):
        return json.loads(pandoc(value, 'json'))['blocks']

    blocks = parsed(result)
    if (len(blocks) < 2 or blocks[:-2] != parsed(context)
            or any(block['t'] != 'CodeBlock' for block in blocks[-2:])
            or [block['c'][1] for block in blocks[-2:]] != [explanation, implementation]):
        raise ValueError('Repository Markdown parsing changed its context, explanation, or implementation.')
    return result


def publication_binding(output, source, *, judge_url):
    task = re.fullmatch(r'https://codeforces\.com/(gym|contest)/(\d+)/problem/([A-Za-z0-9]+)', judge_url)
    if not task or source['publication_url'] != f'https://codeforces.com/{task[1]}/{task[2]}/attachments':
        raise ValueError('The repository publication page belongs to a different contest.')
    url = source['publication_url']
    relative = 'inputs/cf-source-cache/' + digest(url.encode()) + '.html'
    path = output / relative
    saved = json.loads(path.with_suffix('.json').read_text())
    body = path.read_bytes()
    if (saved.get('url') != url or saved.get('resolved_url', url) != url
            or saved.get('sha256') != digest(body)):
        raise ValueError('The repository publication page differs from its source receipt.')
    page = BeautifulSoup(body, 'lxml')
    matches = [a for a in page.select('#sidebar .sidebar-menu a[href]')
               if urljoin(url, a['href']) == source['repository_url']
               and re.search(r'\b(?:tutorial|editorial)\b', a.get_text(' ', strip=True), re.I)]
    if len(matches) != 1:
        raise ValueError('The contest publication does not identify this editorial repository.')
    return {'url': url, 'html_path': relative, 'html_sha256': digest(body),
            'element_sha256': digest(str(matches[0]).encode()),
            'selector': '#sidebar .sidebar-menu a[href]'}


def validate_review(output, problem, memberships, registry=DEFAULT_BINDINGS, *, contests=None, problems=None):
    prefix = output / 'inputs/repository-editorials' / problem['id'] / 'editorial'
    receipt = prefix.with_suffix('.json')
    source = bindings(registry).get(problem['id'])
    if source and source.get('binding_format') == 'qoj-discussion-editorial-html-v1':
        from corpus.sources.qoj_discussion_editorials import validate_review as validate_qoj_discussion
        return validate_qoj_discussion(output, source, problem, memberships, contests)
    if source and source.get('binding_format') == 'atcoder-linked-editorial-html-v1':
        from corpus.sources.atcoder_linked_editorials import validate_review as validate_linked_atcoder
        return validate_linked_atcoder(output, source, problem, memberships, contests)
    if source and source.get('binding_format') == 'atcoder-native-editorial-html-v1':
        from corpus.sources.atcoder_corpus_editorials import validate_review as validate_atcoder
        return validate_atcoder(output, source, problem, memberships, contests)
    if source and source.get('binding_format') in ('archived-usaco-html-v1', 'usaco-release-zip-v1', 'usaco-original-snapshot-html-v1'):
        from corpus.sources.archived_usaco_editorials import validate_review as validate_archived
        return validate_archived(output, source, problem, memberships, contests, problems)
    if source and source.get('binding_format') == LINKED_MARKDOWN_FORMAT:
        from corpus.sources.linked_corpus_markdown import validate_review as validate_linked_review
        return validate_linked_review(output, source, problem, memberships, contests)
    if source and source.get('binding_format') in NATIVE_TEXT_FORMATS:
        from corpus.sources.boi_corpus_markdown import validate_review as validate_markdown_review
        return validate_markdown_review(output, source, problem, memberships, contests)
    if not receipt.is_file():
        return None
    if not source:
        raise ValueError('The repository editorial has no reviewed registry binding.')
    judge_url = problem['link'].get('cf')
    if (source['judge_url'] != judge_url or source['contest_id'] not in {m['contest_id'] for m in memberships}
            or source.get('kind') != 'community' or source.get('language') != 'en'):
        raise ValueError('The repository editorial no longer matches its catalog task or publication kind.')
    task = re.fullmatch(r'https://codeforces\.com/(gym|contest)/(\d+)/problem/([A-Za-z0-9]+)', judge_url or '')
    heading = re.fullmatch(r'([A-Za-z0-9]+)\. (.+)', source['heading'])
    if (not task or not heading or task[3] != heading[1]
            or not any(m['contest_id'] == source['contest_id'] and m['index'] == task[3] for m in memberships)
            or normalized_title(heading[2]) != normalized_title(problem['title'])):
        raise ValueError('The repository heading belongs to a different catalog problem.')
    review = json.loads(receipt.read_text())
    if (review.get('binding') != source or review.get('converter_version') != CONVERTER_VERSION
            or review.get('kind') != 'community' or review.get('assets') != [] or review.get('issues') != []):
        raise ValueError('The repository editorial review differs from its registry or has unresolved content.')
    parts = {ext: prefix.with_suffix('.' + ext).read_bytes() for ext in ('cpp', 'readme.md', 'md', 'pdf')}
    for extension, body in parts.items():
        if digest(body) != review.get(extension + '_sha256'):
            raise ValueError(f'Reviewed repository {extension} bytes changed.')
    with fitz.open(stream=parts['pdf']) as document:
        if not document.is_pdf or not len(document) or document.needs_pass:
            raise ValueError('The reviewed repository rendering is not a usable PDF.')
        pdf_text = '\n'.join(page.get_text() for page in document)
    expected = markdown(source, parts['cpp'], parts['readme.md'])
    if parts['md'].decode() != expected:
        raise ValueError('Repository Markdown no longer retains its explanation, context, and implementation.')
    def visible(value):
        return ''.join(char for char in unicodedata.normalize('NFKC', value)
                       if not char.isspace() and unicodedata.category(char) != 'Cf')
    if visible(pdf_text) != visible(pandoc(expected, 'plain')):
        raise ValueError('Repository PDF text no longer matches its source Markdown.')
    publication = publication_binding(output, source, judge_url=judge_url)
    if review.get('publication') != publication:
        raise ValueError('The repository editorial publication link changed after review.')
    url, readme_url = source_urls(source)
    locator = {'repository': source['repository_url'], 'revision': source['revision'], 'file': source['file'],
               'heading': source['heading'], 'layout': 'readme_then_leading_comment_then_implementation'}
    detail = {'url': url, 'language': 'en', 'material_id': None, 'archive_id': None,
              'source_sha256': source['source_sha256'], 'method': 'markdown', 'scope': 'problem',
              'contest_id': source['contest_id'], 'locator': locator, 'editorial_kind': 'community',
              'judge_url': judge_url, 'publication_binding': publication,
              'source_parts': [{'url': readme_url, 'sha256': source['readme_sha256'],
                                'path': prefix.with_suffix('.readme.md').relative_to(output).as_posix()}]}
    return {'source': detail, 'markdown': expected, 'pdf': parts['pdf'], 'review': review}
