"""Convert LaTeX task PDFs of the corpus to Markdown without a language model.

Each unfinished section with an English PDF is converted, checked and then
either accepted or queued with the reasons a person or a model must look at.
Accepted sections are saved in <output>/conversions, where the exporter reads
them. A reviewed transcription always takes precedence over a conversion.
"""
from argparse import ArgumentParser
from collections import Counter
from multiprocessing import get_context
from pathlib import Path
import hashlib
import json
import os
import re
import resource
import signal
import sys
import unicodedata

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.export_problem_corpus import (  # noqa: E402
    ASSET_PATH, DEFAULT_OUTPUT, DEFAULT_TRANSCRIPTIONS, Pdf, PdfStore, json_text, read_json,
)
from scripts.problem_corpus_content import content_issues  # noqa: E402
from scripts.problem_corpus_tex_pdf import convert  # noqa: E402
from storage.archive import LOCAL_ROOT  # noqa: E402

WORDS = ROOT / 'scripts/problem_corpus_words.txt'
MATHJAX = Path('inputs/renderers/mathjax-3.2.2-tex-svg-full.js')
CODE = ('convert_corpus_pdfs.py', 'problem_corpus_tex_pdf.py', 'problem_corpus_glyph_names.py', WORDS.name)
MATH = re.compile(r'(?<![\\$])(\$\$?)(?!\$)((?:\\.|[^$\\])+?)\1')
FENCE = re.compile(r'(?ms)^(`{3,})[^\n]*\n.*?^\1[ \t]*$|(?<!`)(`+)(?!`).+?(?<!`)\2(?!`)')
COMMON = frozenset('the of and to a in is that for are with as be on it by this an you your not from which can '
                   'will if there each or have has number input output line first all one two given'.split())
MEMORY = 2 << 30       # bytes per worker
SECONDS = 90           # per PDF

store = vocabulary = target = None


def version():
    digest = hashlib.sha256()
    for name in CODE:
        digest.update(hashlib.sha256((ROOT / 'scripts' / name).read_bytes()).digest())
    return digest.hexdigest()[:16]


def letters(text):
    text = unicodedata.normalize('NFKD', text)
    return ''.join(c for c in text.casefold() if c.isalnum())


def english(markdown):
    text = MATH.sub(' ', FENCE.sub(' ', markdown))
    words = re.findall(r"[^\W\d_]+", text.casefold())
    if len(words) < 20:
        return None
    foreign = sum(not c.isascii() for w in words for c in w)
    return sum(w in COMMON for w in words) > .2 * len(words) and foreign < .02 * sum(map(len, words))


def section_reasons(role, title, result, pages):
    """Checks on the whole section, after the converter's own warnings."""
    reasons = Counter(result.reasons)
    markdown = result.markdown
    language = english(markdown)
    if language is False:
        reasons['Not in English'] += 1
    elif language is None:
        reasons['Too little text'] += 1
    for issue in content_issues(role, markdown):
        reasons[issue] += 1
    if role == 'statement':
        head = letters(' '.join([*(text for _, text in result.dropped), *result.blocks[:8]]))
        # Some catalog titles are translations; those cannot be compared.
        if title.isascii() and letters(title) not in head:
            reasons['Title differs from the catalog'] += 1
        titles = re.findall(r'(?m)^#+ (?:Problem|Task) [A-Z0-9]{1,2}(?:\b|$)', markdown)
        if len(set(titles)) > 1:
            reasons['Several problems in one PDF'] += 1
        if pages > 12:
            reasons['Unusually long statement'] += 1
    return reasons


def work(job):
    pid, role, title, pdf_path, pdf, source = job
    signal.alarm(SECONDS)
    try:
        with fitz.open(pdf_path) as document:
            count = document.page_count
            result = convert(document, vocabulary)
            reasons = section_reasons(role, title, result, count)
            if reasons:
                return pid, role, dict(reasons), None
            assets, markdown = [], result.markdown
            locator = source.get('locator') or {}
            for number, figure in enumerate(result.figures):
                page = document[figure['page'] - 1]
                box = [round(v, 2) for v in fitz.Rect(figure['box']) & page.rect]
                alt = f'Figure {number + 1}'
                place = box
                if locator.get('regions'):       # positions are recorded on the original page
                    left, top = locator['regions'][figure['page'] - 1]['box'][:2]
                    place = [round(v, 2) for v in (box[0] + left, box[1] + top, box[2] + left, box[3] + top)]
                asset = store.figure(Pdf(pdf['sha256'], pdf_path, pdf['kind']), source, locator,
                                     {'page': figure['page'], 'box': place, 'alt': alt}, assets=target / 'assets')
                own = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=fitz.Rect(box)).tobytes('png')
                if hashlib.sha256(own).hexdigest() != asset['sha256'] and not same_picture(
                        own, target / 'assets' / Path(asset['path']).name):
                    return pid, role, {'Figure differs from the original PDF': 1}, None
                assets.append(asset)
                markdown = markdown.replace(f'![{alt}](figure:{number})', f'![{alt}]({asset["path"]})')
            if '(figure:' in markdown or Counter(ASSET_PATH.findall(markdown)) != Counter(a['path'] for a in assets):
                return pid, role, {'Figure placement failed': 1}, None
            return pid, role, {}, (markdown, assets, count)
    except TimeoutError:
        return pid, role, {'Conversion took too long': 1}, None
    except MemoryError:
        return pid, role, {'Conversion needs too much memory': 1}, None
    except Exception as error:                     # one unusual PDF must not stop the batch
        return pid, role, {f'Conversion failed: {type(error).__name__}': 1}, None
    finally:
        signal.alarm(0)


def same_picture(data, path):
    first, second = fitz.Pixmap(data), fitz.Pixmap(str(path))
    if abs(first.width - second.width) > 1 or abs(first.height - second.height) > 1:
        return False
    if (first.width, first.height) != (second.width, second.height):
        return True
    a, b = first.samples, second.samples
    return len(a) == len(b) and sum(abs(x - y) for x, y in zip(a[::7], b[::7])) < 3 * len(a[::7])


def too_late(*_):
    raise TimeoutError


def start(corpus, archive, words, destination):
    global store, vocabulary, target
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    signal.signal(signal.SIGALRM, too_late)
    store = PdfStore(corpus, archive, read_json(corpus / 'inputs/archive-index.json'))
    vocabulary, target = words, destination


def math_errors(corpus, sections):
    """Render every distinct formula with the pinned local MathJax; return those that fail."""
    from playwright.sync_api import sync_playwright
    formulas = {}
    for key, markdown in sections.items():
        for marks, body in MATH.findall(FENCE.sub(' ', markdown)):
            formulas.setdefault((body, len(marks) == 2), set()).add(key)
    items, failed = list(formulas), {}
    with sync_playwright() as playwright, playwright.chromium.launch() as browser:
        page = browser.new_page()
        page.route('**/*', lambda route: route.abort())
        page.set_content('<html><body></body></html>')
        page.evaluate("window.MathJax = {startup: {typeset: false}, svg: {fontCache: 'none'}, "
                      "tex: {packages: {'[-]': ['noerrors', 'noundefined']}}}")
        page.add_script_tag(content=(corpus / MATHJAX).read_text(encoding='utf-8'))
        page.evaluate('MathJax.startup.promise')
        for at in range(0, len(items), 400):
            errors = page.evaluate('''items => items.map(([tex, display]) => {
                try {
                    const node = MathJax.tex2svg(tex, {display});
                    const bad = node.querySelector('[data-mjx-error], [data-mml-node="merror"]');
                    return bad ? (bad.getAttribute('data-mjx-error') || 'error') : null;
                } catch (error) { return String(error); }
            })''', [list(item) for item in items[at:at + 400]])
            for item, error in zip(items[at:at + 400], errors):
                if error:
                    for key in formulas[item]:
                        failed.setdefault(key, []).append(f'{item[0]}: {error}')
    return failed, len(items)


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_bytes(data)
    os.replace(temporary, path)


def jobs(corpus, transcriptions, roles, only):
    for pid, problem in read_json(corpus / 'manifest.json')['problems'].items():
        if only and not any(pid.startswith(prefix) for prefix in only):
            continue
        for role in roles:
            material = problem['materials'][role]
            pdf = material.get('pdf')
            methods = {source.get('method') for source in material['markdown_sources']}
            if (not pdf or not pdf.get('source') or methods - {'pdf_text', 'tex_pdf'}
                    or pdf['kind'] not in ('archived', 'excerpt', 'archive_member', 'judge_pdf', 'published_pdf')
                    or (transcriptions / 'problems' / f'{pid}.{role}.json').exists()):
                continue
            if material['markdown_status'] == 'ready' and methods == {'pdf_text'}:
                continue
            yield pid, role, problem['title'], (corpus / pdf['path']).resolve(), pdf, pdf['source']


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT, help='Corpus directory.')
    parser.add_argument('--conversions', type=Path, help='Defaults to <output>/conversions.')
    parser.add_argument('--transcriptions', type=Path, default=DEFAULT_TRANSCRIPTIONS)
    parser.add_argument('--archive', type=Path, default=LOCAL_ROOT)
    parser.add_argument('--role', action='append', choices=('statement', 'editorial'))
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--only', nargs='*', default=[], help='Problem id prefixes, for a small test.')
    args = parser.parse_args()
    corpus = args.output.resolve()
    target = (args.conversions or corpus / 'conversions').resolve()
    words = Counter({word: int(n) for word, n in (line.split() for line in WORDS.read_text(encoding='utf-8').splitlines())})
    todo = list(jobs(corpus, args.transcriptions, args.role or ['statement'], args.only))
    current = version()
    (target / 'assets').mkdir(parents=True, exist_ok=True)
    accepted, queue = {}, {}
    context = get_context('fork')
    with context.Pool(args.workers, start, (corpus, args.archive, words, target), maxtasksperchild=40) as pool:
        for number, (pid, role, reasons, done) in enumerate(pool.imap_unordered(work, todo, 4), 1):
            if reasons:
                queue[pid, role] = reasons
            else:
                accepted[pid, role] = done
            if number % 500 == 0:
                print(f'{number}/{len(todo)} converted, {len(accepted)} accepted', flush=True)
    failed, formulas = math_errors(corpus, {key: value[0] for key, value in accepted.items()})
    for key, errors in failed.items():
        queue[key] = {'Formula does not render: ' + errors[0][:200]: len(errors)}
        del accepted[key]
    for pid, role, _, _, pdf, source in todo:
        prefix = target / 'problems' / f'{pid}.{role}'
        paths = [Path(str(prefix) + end) for end in ('.md', '.json')]
        if (pid, role) not in accepted:
            for path in paths:
                path.unlink(missing_ok=True)
            continue
        markdown, assets, count = accepted[pid, role]
        body = (markdown.strip('\n') + '\n').encode('utf-8')
        record = {
            'schema_version': 1, 'problem_id': pid, 'role': role, 'status': 'ready', 'language': 'en',
            'task_mode': None, 'kind': None, 'pdf_sha256': pdf['sha256'], 'source': source,
            'markdown_sha256': hashlib.sha256(body).hexdigest(),
            'converter': {'name': 'convert_corpus_pdfs', 'version': current},
            'converted_pdf_pages': list(range(1, count + 1)), 'assets': assets, 'issues': [],
            'review_notes': 'Converted from the PDF by a script. Nobody reviewed this section.'}
        save(paths[0], body)
        save(paths[1], json_text(record).encode('utf-8'))
    # Remove pictures that no saved conversion uses.
    used = {Path(asset['path']).name for path in (target / 'problems').glob('*.json') for asset in read_json(path)['assets']}
    for path in (target / 'assets').iterdir():
        if path.name not in used:
            path.unlink()
    reasons = Counter(reason.split(' U+')[0] for found in queue.values() for reason in found)
    report = {'schema_version': 1, 'converter_version': current, 'sections': len(todo), 'accepted': len(accepted),
              'queued': len(queue), 'distinct_formulas': formulas, 'reasons': dict(reasons.most_common()),
              'queue': [{'problem_id': pid, 'role': role, 'reasons': found}
                        for (pid, role), found in sorted(queue.items())]}
    save(target / 'report.json', json_text(report).encode('utf-8'))
    print(f'{len(accepted)} accepted, {len(queue)} queued of {len(todo)}; {formulas} distinct formulas, '
          f'{len(failed)} sections with a formula error.')
    for reason, number in reasons.most_common(20):
        print(f'{number:6} {reason}')


if __name__ == '__main__':
    main()
