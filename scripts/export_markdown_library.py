"""Export the finished English sections as a folder of only Markdown and its files.

The folder works on its own: every picture and attachment that a page uses is
copied next to it. A section that is unfinished, not in English or only a copy
of the printed page layout is listed as not available.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from pathlib import Path
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.convert_corpus_pdfs import english  # noqa: E402
from scripts.export_problem_corpus import CONVERTED, DEFAULT_OUTPUT, ROLES, read_json, split_problem  # noqa: E402

DEFAULT_LIBRARY = ROOT / 'storage/output/markdown-library'
LOCAL = re.compile(r'\.\./((?:assets|attachments)/[A-Za-z0-9._-]+)')
REMOTE_IMAGE = re.compile(r'!\[[^\]]*\]\(\s*<?https?://|<img\b[^>]*\bsrc\s*=\s*["\x27]?https?://', re.I)
PAGE_LAYOUT = re.compile(r'position:\s*absolute|class="source-page"', re.I)
TAGS = re.compile(r'(?is)<(style|script|svg|math)\b.*?</\1\s*>|<[^>]+>')
GREEK = re.compile(r'[\u0370-\u03ff\u1f00-\u1fff\u2100-\u214f\U0001d400-\U0001d7ff]')
MISSING = {'unfinished': 'Not available yet.', 'language': 'Not available in English yet.',
           'layout': 'Not available yet.', 'missing': 'Not available.'}


def section_state(section, body):
    """Return None for a section that belongs in the library, or why it does not."""
    if section['status'] == 'missing':
        return 'missing'
    if section['status'] != 'ready':
        return 'unfinished'
    language = section.get('language') or (section['sources'] or [{}])[0].get('language')
    if language and not language.lower().startswith('en'):
        return 'language'
    if len(PAGE_LAYOUT.findall(body)) > 5:
        return 'layout'
    text = TAGS.sub(' ', body)
    letters = [c for c in text if c.isalpha()]
    if sum(ord(c) > 0x36f and not GREEK.match(c) for c in letters) > .1 * len(letters) or (
            not language and english(text) is False):
        return 'language'
    return None


def one_line(text):
    return ' '.join(text.split())


def build(corpus, folder):
    manifest = read_json(corpus / 'manifest.json')
    (folder / 'problems').mkdir(parents=True)
    counts, used, index, contests = Counter(), set(), [], defaultdict(list)
    for pid, problem in manifest['problems'].items():
        metadata, _, bodies = split_problem((corpus / 'problems' / f'{pid}.md').read_text(encoding='utf-8'), pid)
        states = {role: section_state(metadata[role], bodies[role]) for role in ROLES}
        for role, state in states.items():
            counts[role, state or 'included'] += 1
        if all(states.values()):
            continue
        title = one_line(problem['title'])
        header = {'id': pid, 'title': title}
        page = []
        for role in ROLES:
            page.append(f'## {role.title()}\n')
            if states[role]:
                header[role] = 'not available'
                page.append(f'*{MISSING[states[role]]}*\n')
                continue
            body = bodies[role].strip('\n')
            if REMOTE_IMAGE.search(body):
                raise ValueError(f'A library page needs a picture from the internet: {pid} {role}.')
            source = metadata[role]['sources'][0]
            header[role] = {'source': source['url'],
                            'made_by': 'script' if source['method'] == CONVERTED else 'reviewed import'}
            used.update(LOCAL.findall(body))
            page.append(body + '\n')
        text = '---\n' + ''.join(f'{key}: {json.dumps(value, ensure_ascii=False)}\n' for key, value in header.items())
        text += f'---\n\n# {title}\n\n' + '\n'.join(page)
        (folder / 'problems' / f'{pid}.md').write_text(text, encoding='utf-8')
        row = {'id': pid, 'title': title, 'file': f'problems/{pid}.md',
               **{role: not states[role] for role in ROLES}, 'contests': problem['memberships']}
        index.append(row)
        for member in problem['memberships']:
            contests[member['contest_id']].append((member['index'] or '', row))
    for name in sorted(used):
        source, target = corpus / name, folder / name
        if not source.is_file() or not source.stat().st_size:
            raise ValueError(f'A library file is missing: {name}.')
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source, target)
    lines = ['# Problem library', '', f'{len(index)} problems. S: statement, E: editorial.', '']
    for cid, rows in sorted(contests.items(), key=lambda item: one_line(manifest['contests'][item[0]]['title'])):
        lines += [f'## {one_line(manifest["contests"][cid]["title"])}', '']
        for number, row in sorted(rows, key=lambda item: (len(item[0]), item[0])):
            marks = ' '.join(mark for mark, role in zip('SE', ROLES) if row[role])
            title = re.sub(r'([\\\[\]*_`<>$])', r'\\\1', row['title'])
            lines.append(f'- {number + ". " if number else ""}[{title}]({row["file"]}) ({marks})')
        lines.append('')
    (folder / 'README.md').write_text('\n'.join(lines), encoding='utf-8')
    (folder / 'index.json').write_text(json.dumps(index, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return counts, len(index), len(used)


def verify(folder):
    """Check from the finished folder alone that every link stays inside it."""
    for path in (folder / 'problems').glob('*.md'):
        for name in LOCAL.findall(path.read_text(encoding='utf-8')):
            if not (folder / name).is_file():
                raise ValueError(f'{path.name} uses a file outside the library: {name}.')


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--output', type=Path, default=DEFAULT_LIBRARY)
    args = parser.parse_args()
    target = args.output.resolve()
    if target.exists() and not (target / 'index.json').is_file():
        raise SystemExit(f'{target} exists and is not a library made by this script.')
    target.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=target.name + '.', dir=target.parent))
    try:
        os.chmod(work, 0o755)
        counts, problems, files = build(args.corpus.resolve(), work)
        verify(work)
        old = target.with_name(target.name + '.old')
        if target.exists():
            os.replace(target, old)
        os.replace(work, target)
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f'{problems} problems, {files} pictures and attachments in {target}')
    for role in ROLES:
        print(role, {state: number for (name, state), number in sorted(counts.items()) if name == role})


if __name__ == '__main__':
    main()
