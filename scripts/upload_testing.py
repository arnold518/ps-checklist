"""Store what psh needs to test solutions: samples, problem types and graders.

It combines the Markdown library, which markdown/README.md explains how to build, with the
judge pages and packages that catalog/collect_testing.py saved. A sample is used only when
its input and output are clear. Data corrected by hand is kept. Without --apply it only compares.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from bs4 import BeautifulSoup  # noqa: E402
from scripts.deploy_database import environment, psql  # noqa: E402
from scripts.pull_hosted_catalog import local_psql  # noqa: E402

LIBRARY = ROOT / 'markdown/library/problems'
COLLECTED = ROOT / 'local/testing'
# BOJ links are kept apart from the other links of a problem.
CATALOG_SQL = """SELECT COALESCE(jsonb_object_agg(p.id,(p.payload->'link')||jsonb_strip_nulls(jsonb_build_object(
    'boj','https://acmicpc.net/problem/'||b.boj_problem_id))),'{}') FROM catalog.problems p
    LEFT JOIN app_private.catalog_boj_problems b ON b.catalog_problem_id=p.id AND b.preferred WHERE p.is_public;"""
MAX_BYTES = 1048576 * 3 // 4
UUID = re.compile(r'[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}')
PART = re.compile(
    r'^(?P<fence>`{3,}|~{3,})[^\n]*\n(?P<code>.*?)^(?P=fence)[ \t]*$'
    r'|(?P<table><table\b.*?</table>)'
    r'|<pre\b[^>]*>(?P<pre>.*?)</pre>'
    r'|^\#{1,6}[ ](?P<heading>[^\n]+)$'
    r'|^[ ]*(?:\*\*(?P<bold>[^\n*]{1,80})\*\*|`(?P<name>[^\n`]{1,80})`|(?P<plain>[^\W\d][^\n*`|<>$]{1,40}))[ ]*:?[ ]*$',
    re.S | re.M)
SAMPLE = re.compile(r'\b(sample|example)s?\b|예제|예시|入出力例|入力例|出力例', re.I)
INPUT = re.compile(r'\binputs?\b|입력|入力|\.in\b|^in$|\bstdin\b', re.I)
OUTPUT = re.compile(r'\boutputs?\b|출력|出力|\.out\b|^out$|\bstdout\b|\bcorrect (answer|result)\b', re.I)
OUTPUT_FOR = re.compile(r'\W*(sample\s+)?output\b.{0,12}\bfor\b', re.I)
COMMENTARY = re.compile(r'\b(explanations?|notes?|hints?|remarks?|clarifications?|comments?|details)\b|설명|説明', re.I)
INTERACTIVE = re.compile(r'\binteractive (problem|task)\b|\binteraction protocol\b|\bflush(ing|ed)?\b'
                         r'|^\W*(sample |example )?(read (sample )?)?interaction\b', re.I | re.M)
# Old USACO statements are one text block with these headings.
USACO_TITLE = r'^[A-Z][A-Z ]+:[ ]*(?:\(file [^\n)]*\)[ ]*)?$'
USACO = re.compile(r'^SAMPLE INPUT ?(?:\(file [^\n)]*\))?:[ ]*\n(?P<input>.*?)' + USACO_TITLE + r'.*?'
                   r'^SAMPLE OUTPUT ?(?:\(file [^\n)]*\))?:[ ]*\n(?P<output>.*?)'
                   r'(?=' + USACO_TITLE + r'|^\*{5,}|^`{3}|</pre>|^\[Problem credits|\Z)', re.S | re.M)

# BOJ labels.
SPECIAL_JUDGE = '스페셜 저지'
NOT_READY = '채점 준비 중'
# A problem can have several. The first of these says most about how to run it.
BOJ_KINDS = {'투 스텝': 'communication', '인터랙티브': 'interactive', '함수 구현': 'grader'}
OJUZ_KINDS = {'interactive': 'interactive', 'two_steps': 'communication', 'output_only': 'output_only'}
ANY_ANSWER = re.compile(r'\bif there (are|is|exist)\b[^.]{0,40}\b(multiple|several|many|more than one)\b[^.]{0,120}\b(any|arbitrary)\b'
                        r'|\b(print|output|find|report) any (one )?of them\b|\bany (valid|correct|optimal) (answer|solution|output)\b', re.I)
TOLERANCE = re.compile(r'10\s*\^\s*\{?\s*[-−–]\s*(\d{1,2})\b|\b1e\s*[-−–]\s*(\d{1,2})\b|\b0?\.(0{1,11})1\b')
TIME = re.compile(r'\btime limit\W{0,12}(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s|secs?|seconds?)\b', re.I)
MEMORY = re.compile(r'\bmemory limit\W{0,12}(\d+)\s*(kb|kib|kilobytes?|mb|mib|megabytes?|mebibytes?|gb|gib|gigabytes?|gibibytes?)\b', re.I)
INPUT_NAME = re.compile(r'(?<![a-z])(in|input)(?![a-z])', re.I)
OUTPUT_NAMES = ('out', 'output', 'expect', 'ans', 'answer', 'a')
MAIN = re.compile(r'\bmain\s*\(')
COMMENT = re.compile(r'//[^\n]*|/\*.*?\*/', re.S)
CODE_SUFFIXES = ('.cpp', '.cc', '.c', '.h', '.hpp')


def side(text):
    """Which part of a sample a label names: 'in', 'out', 'both' or None."""
    found = bool(INPUT.search(text)), bool(OUTPUT.search(text))
    if all(found):
        return 'out' if OUTPUT_FOR.match(text) else 'both'
    return 'in' if found[0] else 'out' if found[1] else None


def plain(markup):
    return html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'<br\s*/?>', '\n', markup)))


def as_markdown(text):
    """Write HTML headings and indented code as Markdown. Statements copied from judges use them."""
    text = re.sub(r'&#(?:10|13|x0?[aAdD]);', '\n', text)
    text = re.sub(r'<h([1-6])\b[^>]*>(.*?)</h\1>', lambda part: f'\n### {" ".join(plain(part[2]).split())}\n', text, flags=re.S)
    parts = re.split(r'(^(?:`{3,}|~{3,})[^\n]*\n.*?^(?:`{3,}|~{3,})[ \t]*$|<pre\b.*?</pre>)', text, flags=re.S | re.M)
    for n in range(0, len(parts), 2):
        # Only directly under a heading, where it cannot continue a list.
        parts[n] = re.sub(r'^(#{1,6} [^\n]+\n\n+)((?: {4}[^\n]*\n)+)(?=\n|\Z)',
                          lambda part: part[1] + '```\n' + re.sub('^ {4}', '', part[2], flags=re.M) + '```\n', parts[n], flags=re.M)
    return ''.join(parts)


def table_samples(markup):
    """Read a table with an input and an output column. Return None if it is not one."""
    columns, found = None, []
    for row in BeautifulSoup(markup, 'html.parser').find_all('tr'):
        cells = row.find_all(['th', 'td'], recursive=False)
        code = [cell.find_all('pre') for cell in cells]
        if not any(code):
            sides = [side(cell.get_text(' ', strip=True)) for cell in cells]
            if sides.count('in') == sides.count('out') == 1:
                columns = sides.index('in'), sides.index('out')
        else:
            if columns is None:
                # The labels may stand in the same cells, above the code.
                sides = [side(' '.join(text for text in cell.find_all(string=True) if not text.find_parent('pre')))
                         for cell in cells]
                if sides.count('in') != 1 or sides.count('out') != 1:
                    return None
                places = sides.index('in'), sides.index('out')
            else:
                places = columns
            if len(cells) <= max(places) or any(len(code[n]) != 1 for n in places):
                return None
            found.append(tuple(plain(str(code[n][0])) for n in places))
    return found or None


def read_statement(text):
    """Return the samples of a statement, or None if any of them is unclear."""
    if INTERACTIVE.search(text):
        return None
    if old := USACO.search(text):
        both = [old['input'].strip('\n'), old['output'].strip('\n')]
        return cleaned([tuple(html.unescape(value) for value in both) if '<pre' in text else both])
    inside, label, blocks = False, None, []
    for part in PART.finditer(text):
        title = part['heading'] or part['bold'] or part['name'] or part['plain']
        if title:
            title = plain(title)
            if SAMPLE.search(title):
                inside, label = True, None
            elif part['heading'] and not side(title):
                inside = False
            if COMMENTARY.search(title):
                label = 'skip'
            elif side(title):
                label = side(title)
        elif part['table'] and not inside and label != 'skip' and SAMPLE.search(plain(re.sub(r'(?s)<pre.*?</pre>', '', part['table']))):
            # The table's own heading names the samples.
            for given, expected in table_samples(part['table']) or []:
                blocks += [('in', given), ('out', expected)]
        elif not inside or label == 'skip':
            continue
        elif part['table']:
            pairs = table_samples(part['table'])
            if pairs is None:
                return None
            for given, expected in pairs:
                blocks += [('in', given), ('out', expected)]
        else:
            blocks.append((label, part['code'] if part['code'] is not None else plain(part['pre'])))
    sides, half = [name for name, _ in blocks], len(blocks) // 2
    if not blocks or len(blocks) % 2:
        return None
    if all(sides[n] != 'out' and sides[n + 1] != 'in' for n in range(0, len(blocks), 2)):
        pairs = zip(blocks[::2], blocks[1::2])
    elif sides == ['in'] * half + ['out'] * half:
        pairs = zip(blocks[:half], blocks[half:])
    else:
        return None
    return cleaned([(given, expected) for (_, given), (_, expected) in pairs])


def cleaned(pairs):
    samples = [{'input': given + '\n' * (not given.endswith('\n')), 'output': expected + '\n' * (not expected.endswith('\n'))}
               for given, expected in pairs]
    if len(samples) > 50 or not all(sample[key].strip() for sample in samples for key in sample):
        return None
    if any('\0' in sample[key] for sample in samples for key in sample) or len(json.dumps(samples)) > MAX_BYTES:
        return None
    return samples


def statement_of(page):
    start = page.find('\n## Statement')
    end = page.find('\n## Editorial', start)
    text = as_markdown(page[start:end if end > 0 else None]) if start >= 0 else ''
    return '' if 'Not available yet' in text[:80] else text


def text_type(text):
    """What a statement says about its type. A field that is unclear is left out."""
    found = {}
    if INTERACTIVE.search(text):
        found['kind'] = 'interactive'
    if ANY_ANSWER.search(text):
        found['specialJudge'] = True
    errors = set()
    for sentence in re.split(r'(?<=[.!?])\s|\n\n', text):
        if re.search(r'\berrors?\b', sentence, re.I) and re.search(r'\b(absolute|relative|accept|correct|exceed|at most|within)', sentence, re.I):
            errors |= {int(power or short or len(zeros or '') + 1) for power, short, zeros in TOLERANCE.findall(sentence)}
    if len(errors) == 1 and 1 <= (power := errors.pop()) <= 12:
        found['tolerance'] = float(f'1e-{power}')
    plain_text = re.sub(r'[*`|]|<[^>]+>', ' ', text)
    if times := {round(float(value) * (1 if unit.lower().startswith('m') else 1000)) for value, unit in TIME.findall(plain_text)}:
        if len(times) == 1:
            found['timeMs'] = times.pop()
    sizes = {'k': 1 / 1024, 'm': 1, 'g': 1024}
    if memory := {round(int(value) * sizes[unit[0].lower()]) for value, unit in MEMORY.findall(plain_text)}:
        if len(memory) == 1 and min(memory) >= 1:
            found['memoryMb'] = memory.pop()
    return found


def package_files(path):
    """Read the text files of a package, without directories or huge files."""
    files = {}
    with zipfile.ZipFile(path) as package:
        for entry in package.infolist():
            name = PurePosixPath(entry.filename.replace('\\', '/'))
            if entry.is_dir() or entry.file_size > 262144 or name.name.startswith('.') or '__MACOSX' in name.parts:
                continue
            try:
                text = package.read(entry).decode().replace('\r\n', '\n')
            except UnicodeDecodeError:
                continue
            if '\0' not in text:
                files[name] = text
    return files


def natural(name):
    return [(0, int(part), '') if part.isdecimal() else (1, 0, part) for part in re.findall(r'\d+|\D+', str(name))]


def package_samples(files):
    """Pair the inputs of a package with their outputs, whatever they are called. Some have only inputs."""
    names = [name for name in files if name.suffix.lower() not in (*CODE_SUFFIXES, '.pas', '.java', '.py', '.sh', '.bat', '.md', '.html')]
    lower = {PurePosixPath(str(name).lower()): name for name in names}
    paired, alone = [], []
    for name in sorted(names, key=natural):
        matches = list(INPUT_NAME.finditer(name.name))
        outputs = []
        if matches:
            last = matches[-1]
            outputs = [name.with_name(name.name[:last.start()] + word + name.name[last.end():]) for word in OUTPUT_NAMES]
        elif name.parent.name.lower() == 'in':
            # in/sample-01.txt and out/sample-01.txt
            outputs = [name.parent.with_name('out') / name.name]
        elif re.fullmatch(r'\d+', name.name):
            # 01 and 01.a
            outputs = [name.with_name(f'{name.name}.{word}') for word in OUTPUT_NAMES]
        found = next((lower[key] for other in outputs if (key := PurePosixPath(str(other).lower())) in lower), None)
        if found:
            paired.append((files[name], files[found] if files[found].strip() else None))
        elif matches or re.fullmatch(r'sample[-_]?\d+(\.txt)?', name.name, re.I):
            alone.append((files[name], None))
    # Beside real pairs, an input alone is usually test data for something else.
    found = [(given, expected) for given, expected in paired or alone if given.strip()]
    if not 1 <= len(found) <= 50 or sum(len(given) + len(expected or '') for given, expected in found) > MAX_BYTES:
        return None
    return [{'input': given, 'output': expected} for given, expected in found]


def package_grader(files):
    """Return the C++ files needed beside a solution, under the names that psh expects.

    A grader has main() and calls the solution. It becomes grader.cpp, with its headers and the
    example solution. Some old problems have a library instead, for a solution with its own
    main(). It gets the name of its header. Raise ValueError when it is not clear which it is.
    """
    places = {}
    for name, text in files.items():
        if name.suffix.lower() in CODE_SUFFIXES:
            places.setdefault(name.parent, {})[name.name] = text
    if not places:
        return None

    def parts(code):
        sources = {name: text for name, text in code.items() if not name.endswith(('.h', '.hpp'))}
        mains = [name for name, text in sources.items() if MAIN.search(COMMENT.sub(' ', text))]
        # The same file is often there in C and in C++.
        modern = {name.rpartition('.')[0] for name in sources if not name.endswith('.c')}
        return sources, [name for name in mains if not (name.endswith('.c') and name[:-2] in modern)]

    # Folders are often c, cpp, java and pas.
    here = max(places, key=lambda place: (any(not name.endswith(('.c', '.h')) for name in places[place]),
                                          len(parts(places[place])[1]) == 1, len(places[place]), -len(place.parts)))
    code = places[here]
    sources, mains = parts(code)
    headers = {name: text for name, text in code.items() if name not in sources}
    included = {name for text in code.values() for name in re.findall(r'#\s*include\s*"([^"]+)"', text)}
    others = {name: text for name, text in sources.items() if name not in mains and name not in included
              and not (name.endswith('.c') and f'{name[:-2]}.cpp' in sources)}
    if not sources:
        raise ValueError(f'it has only {" ".join(sorted(code))}')
    chosen = {**headers, **{name: sources[name] for name in included & set(sources)}}
    stems = {name.rpartition('.')[0] for name in headers}
    library = [name for name in others if any(name.startswith(stem) and stem in name for stem in stems)]
    # Beside a library called snakelib, a program with main() is the example solution.
    calls_library = len(others) == 1 and 'lib' in next(iter(others)).lower()
    if len(mains) > 1:
        raise ValueError(f'it has several programs: {" ".join(sorted(mains))}')
    if mains and others and not calls_library:
        chosen['grader.cpp'] = sources[mains[0]]
        for name, text in others.items():
            chosen[re.sub(r'[-_]sample$', '', name.rpartition('.')[0]) + '.cpp'] = text
    elif len(library) == 1 and len(headers) == 1:
        stem = next(iter(stems))
        chosen[f'{stem}.{library[0].rpartition(".")[2]}'] = others[library[0]]
    else:
        raise ValueError(f'the role of its files is unclear: {" ".join(sorted(code))}')
    if len(chosen) > 10 or sum(len(text.encode()) for text in chosen.values()) > 262144 \
            or not all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.+-]{0,99}', name) for name in chosen):
        raise ValueError('its files cannot be stored')
    return [{'name': name, 'text': chosen[name]} for name in sorted(chosen)]


def compile_error(grader):
    """Compile a grader with its example solution, or a library alone. Nothing is run."""
    with tempfile.TemporaryDirectory(prefix='grader-') as folder:
        for file in grader:
            Path(folder, file['name']).write_text(file['text'])
        names = [file['name'] for file in grader]
        included = {name for file in grader for name in re.findall(r'#\s*include\s*"([^"]+)"', file['text'])}
        sources = [name for name in names if name.endswith(('.cpp', '.cc', '.c')) and name not in included]
        result = subprocess.run(['g++', '-std=gnu++20', '-w', *(['-o', 'program'] if 'grader.cpp' in names else ['-c']), *sources],
                                cwd=folder, capture_output=True, text=True)
    if result.returncode:
        return next((line for line in result.stderr.splitlines() if 'error' in line or 'undefined' in line), 'it does not compile')[:160]
    return None


def check_graders(problems, unclear):
    """Leave out graders that do not compile."""
    graders = {key: parts['grader'] for key, parts in problems.items() if 'grader' in parts}
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for key, error in zip(graders, pool.map(compile_error, graders.values())):
            if error:
                del problems[key]['grader']
                unclear.append((key, error))


def judge_limits(limits):
    memory = (limits or {}).get('memory') or {}
    found = {'timeMs': (limits or {}).get('timeMs'),
             'memoryMb': memory.get('value') and round(memory['value'] * {'GB': 1024, 'GiB': 1024}.get(memory['unit'], 1))}
    return {key: round(value) for key, value in found.items() if value and value >= 1}


def boj_labels(folder):
    """The labels of each BOJ problem, by its link."""
    labels = {}
    for path in sorted((folder / 'boj').glob('*.json')):
        for problem in json.loads(path.read_text())['problems']:
            if problem['sourceFlags']:
                labels.setdefault(problem['url'], set()).update(problem['sourceFlags'])
    return labels


def ojuz_pages(folder):
    return {page['url']: page for path in sorted((folder / 'ojuz').glob('*.json')) for page in [json.loads(path.read_text())]}


def one_problem(text, labels, page, folder, unclear=lambda reason: None):
    """Combine the sources of one problem. A judge's label for the kind comes before the statement."""
    found, info = {}, text_type(text)
    samples = read_statement(text)
    if labels is not None:
        # BOJ sometimes has its own version of a problem that accepts any answer.
        if SPECIAL_JUDGE in labels or NOT_READY not in labels:
            info['specialJudge'] = SPECIAL_JUDGE in labels or info.get('specialJudge', False)
        if kinds := [kind for label, kind in BOJ_KINDS.items() if label in labels]:
            info['kind'] = kinds[0]
    if page:
        info.update(judge_limits(page.get('limits')))
        for package in page['packages']:
            if 'file' not in package:
                continue
            files = package_files(folder / 'ojuz' / package['file'])
            try:
                if grader := package_grader(files):
                    found['grader'] = grader
            except ValueError as error:
                unclear(f'{package["file"]}: {error}')
            own = package_samples(files)
            # A grader has its own input format, so its inputs are better even without answers.
            if own and ('grader' in found or not samples or all(item['output'] is not None for item in own)):
                samples = own
        flags = page.get('sourceFlags') or []
        commands = ' '.join(item['command'] for item in (page.get('submission') or {}).get('compilationCommands') or [])
        # oj.uz calls a problem with a grader Batch too.
        if 'Communication' in flags:
            info['kind'] = 'communication'
        elif page.get('taskMode') in OJUZ_KINDS:
            info['kind'] = OJUZ_KINDS[page['taskMode']]
        elif 'grader' in found or re.search(r'\bgrader\b', commands + ' ' + text, re.I):
            info['kind'] = 'grader'
        elif page.get('taskMode') == 'batch':
            info.setdefault('kind', 'batch')
    # Without samples or labels, nothing says that it is an ordinary problem.
    if samples or labels is not None:
        info.setdefault('kind', 'batch')
    # An interactive problem has input files only for its grader.
    if samples and (info.get('kind') not in ('interactive', 'communication', 'output_only') or 'grader' in found):
        found['samples'] = samples
    if info:
        found['type'] = info
    return found


def read_all(links, library, collected, unclear):
    """Return the parts of every problem of the catalog, by ID, and add unclear graders to a list."""
    pages = {path.stem: path for path in library.glob('*.md') if UUID.fullmatch(path.stem)}
    if not pages:
        raise ValueError(f'There are no problem pages in {library}. Build the library first.')
    labels, judged, result = boj_labels(collected), ojuz_pages(collected), {}
    for key, link in links.items():
        text = statement_of(pages[key].read_text()) if key in pages else ''
        parts = one_problem(text, labels.get(link.get('boj')), judged.get(link.get('ojuz')), collected,
                            lambda reason, key=key: unclear.append((key, reason)))
        if parts:
            result[key] = parts
    return result


def quoted(value):
    return "'" + value.replace("'", "''") + "'"


def staged(problems):
    rows = [f'({quoted(key)},{quoted(part)},{quoted(json.dumps(data, ensure_ascii=False))})'
            for key, parts in problems.items() for part, data in parts.items()]
    # Every statement waits for the online database, so send many rows in each.
    inserts = '\n'.join('INSERT INTO wanted SELECT v.id::uuid,v.part,v.data::jsonb FROM (VALUES '
                        + ',\n'.join(rows[start:start + 500]) + ') AS v(id,part,data);' for start in range(0, len(rows), 500))
    return ('BEGIN;\nSET LOCAL standard_conforming_strings=on;\nCREATE TEMP TABLE wanted(problem_id uuid,part text,'
            'data jsonb NOT NULL,PRIMARY KEY(problem_id,part)) ON COMMIT DROP;\n' + inserts)


COMPARE_SQL = """
SELECT part||'|'||state||'|'||count(*) FROM (SELECT part,CASE
        WHEN w.data IS NULL THEN 'to remove, no longer found'
        WHEN t.data IS NULL THEN 'new' WHEN t.source='manual' THEN 'kept, corrected by hand'
        WHEN t.data=w.data AND t.source='collected' THEN 'unchanged' ELSE 'to replace' END AS state
    FROM (SELECT * FROM catalog.problem_testing WHERE source='collected' OR (problem_id,part) IN (SELECT problem_id,part FROM wanted)) t
    FULL JOIN wanted w USING(problem_id,part)) rows GROUP BY part,state ORDER BY part,state;
"""
APPLY_SQL = """
DELETE FROM catalog.problem_testing t WHERE source='collected'
    AND NOT EXISTS(SELECT 1 FROM wanted w WHERE (w.problem_id,w.part)=(t.problem_id,t.part));
DO $$ BEGIN PERFORM public.save_problem_testing(problem_id,part,data,'collected') FROM wanted; END $$;
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('target', choices=['local', 'online'], help='Which database to compare or change.')
    parser.add_argument('--config', default=str(ROOT / '.env.deployment'))
    parser.add_argument('--library', type=Path, default=LIBRARY)
    parser.add_argument('--collected', type=Path, default=COLLECTED)
    parser.add_argument('--apply', action='store_true', help='Store the data; otherwise only compare.')
    args = parser.parse_args()
    config = environment(args.config) if args.target == 'online' else None

    def run(sql):
        return psql(config, sql) if config else local_psql(sql)

    links = json.loads(run(CATALOG_SQL))
    unclear = []
    problems = read_all(links, args.library, args.collected, unclear)
    check_graders(problems, unclear)
    kinds = Counter(parts['type'].get('kind', 'unknown') for parts in problems.values() if 'type' in parts)
    print(f'{len(links)} problems. Types: ' + ', '.join(f'{name} {count}' for name, count in kinds.most_common()))
    for key, reason in sorted(unclear, key=lambda item: item[1]):
        print(f'  No grader for {links[key].get("ojuz") or key}: {reason}')
    for line in run(staged(problems) + COMPARE_SQL + (APPLY_SQL + 'COMMIT;' if args.apply else 'ROLLBACK;')).splitlines():
        if line.count('|') == 2:
            part, state, count = line.split('|')
            print(f'  {part}, {state}: {count}')
    print('Stored.' if args.apply else 'Nothing was changed. Add --apply to store them.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        raise SystemExit(str(error)) from None
