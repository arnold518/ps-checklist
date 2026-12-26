"""Write out the PDF pages that the automatic converter rejected, and check them.

A batch goes through five stages, one folder per page in work/transcribe/<batch>/:

  prepare   save the PDF's pages as pictures and the converter's rejected draft
  (write)   a model or a person corrects page.md and figures.json against the pictures
  compare   compare every letter, number, sign and sample line with the PDF's own text
  look      draw the PDF beside the finished page, for a second reading (second.json)
  accept    copy pages that passed everything to transcriptions/

`compare` lists differences and never decides that one is harmless. Each has to be
fixed, or explained in notes.json, before `accept` takes the page.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import date
from html import unescape
from pathlib import Path
from unicodedata import normalize
import hashlib
import json
import random
import re
import signal
import sys

import fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from corpus.convert_corpus_pdfs import MATHJAX, WORDS, english, math_errors, too_late  # noqa: E402
from corpus.export_problem_corpus import (  # noqa: E402
    ASSET_PATH, DEFAULT_OUTPUT, DEFAULT_TRANSCRIPTIONS, Pdf, PdfStore, json_text, read_json, reviewed_transcription,
)
from corpus.problem_corpus_content import content_issues  # noqa: E402
from corpus.problem_corpus_glyph_names import GlyphNames  # noqa: E402
from corpus.problem_corpus_tex_pdf import (  # noqa: E402
    BULLETS, GREEK, SYMBOLS, build_lines, collapse_structures, convert, header_footer, merge_rules, page_glyphs, page_marks,
)
from storage.archive import LOCAL_ROOT  # noqa: E402

BATCHES = ROOT / 'work/transcribe'
FIGURE = re.compile(r'figure:(\d+)')
WINDOW = 7          # characters that must agree in a row
SECONDS = 90

# --- both texts in one alphabet ---------------------------------------------------------------

SAME = str.maketrans({'⩽': '≤', '≦': '≤', '⩾': '≥', '≧': '≥', '∆': 'Δ', '∑': 'Σ', '∏': 'Π', 'ϵ': 'ε', 'ϕ': 'φ', 'ϑ': 'θ',
                      'ϱ': 'ρ', 'ϖ': 'π', '∙': '·', '⋅': '·', '•': '·', '↦': '→', '⇥': '→', '′': "'", 'µ': 'μ', 'ℓ': 'l', 'ℎ': 'h',
                      'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬀ': 'ff', 'ﬃ': 'ffi', 'ﬄ': 'ffl',
                      '∣': '|', 'ı': 'i', 'ȷ': 'j', '∖': '\\', '⋯': '…'})
SIGNS = set('<>≤≥=≠+×÷·∈∉∪∩⊕⊗→←↔⇒⇔≡≈∞√⌊⌋⌈⌉∀∃±∧∨¬⊆⊂∅%$#@&^~/…')
SAME.update({n: normalize('NFKC', chr(n)) for n in range(0x1D400, 0x1D7FF) if normalize('NFKC', chr(n)) != chr(n)})      # letters of formula fonts
COMMANDS = {}
for char, command in [*GREEK.items(), *SYMBOLS.items()]:
    if command.startswith('\\') and command[1:].isalpha():
        COMMANDS.setdefault(command[1:], char.translate(SAME))
COMMANDS.update({'le': '≤', 'leq': '≤', 'leqslant': '≤', 'ge': '≥', 'geq': '≥', 'geqslant': '≥', 'ne': '≠', 'neq': '≠', 'to': '→',
                 'rightarrow': '→', 'leftarrow': '←', 'gets': '←', 'ldots': '…', 'dots': '…', 'cdots': '…', 'dotsc': '…', 'dotsb': '…',
                 'cdot': '·', 'bullet': '·', 'sqrt': '√', 'lor': '∨', 'land': '∧', 'vee': '∨', 'wedge': '∧', 'sum': 'Σ', 'prod': 'Π',
                 'notin': '∉', 'ell': 'l', 'pm': '±', 'bmod': 'mod', 'pmod': 'mod', 'varphi': 'φ', 'varepsilon': 'ε', 'epsilon': 'ε',
                 'prime': "'", 'lvert': '|', 'rvert': '|', 'vert': '|', 'setminus': '\\', 'backslash': '\\', 'implies': '⇒',
                 'iff': '⇔', 'emptyset': '∅', 'varnothing': '∅', 'mid': '|', 'triangle': '△', 'Longrightarrow': '⇒', 'vdots': '…', 'ddots': '…'})
UNNAMED = '□'       # a character that the PDF draws but cannot name
WORDY = {'max', 'min', 'gcd', 'log', 'ln', 'sin', 'cos', 'tan', 'exp', 'lim', 'det', 'deg', 'arg', 'dim', 'sup', 'inf', 'lg', 'Pr'}


def squeeze(pairs):
    """Keep what must agree: letters, digits, signs, decimal points and minus signs. Commas are left out."""
    text = [(c, level) for part, level in pairs for c in part.translate(SAME)]
    joined, out = ''.join(c for c, _ in text), []
    for m in reversed(list(re.finditer(r'\.(?:\s*\.){2,}|·(?:\s*·){2}|\u0338\s*[=∈]|[=∈]\s*\u0338|=\s*⇒|[−-]\s*→', joined))):
        text[m.start():m.end()] = [('⇒' if '⇒' in m[0] else '→' if '→' in m[0] else '≠' if '=' in m[0] else '∉' if '∈' in m[0] else '…', 0)]
    for i, (c, level) in enumerate(text):
        after = text[i + 1][0] if i + 1 < len(text) else ''
        before = text[i - 1][0] if i else ''
        if c in '-−–' and after.isspace() and (not before or before in ' ('):      # a line that ends after the sign
            after = next((n for n, _ in text[i + 1:i + 5] if not n.isspace()), '')
        if c in '-−–‐' and (after.isdigit() or after == '∞' or c == '−'):
            out.append(('−', level))
        elif c == '.' and before.isdigit() and after.isdigit():
            out.append((c, level))
        elif c.isalnum() or c in SIGNS:
            out.append((c, level))
        elif c == '\ufffd' or '\ue000' <= c <= '\uf8ff':
            out.append((UNNAMED, level))
    return out


def math_text(tex):
    """Return the characters of a formula with their level: 0, raised or lowered."""
    out, at, level, stack = [], 0, 0, []
    pending = None
    def put(text):
        out.append((text, pending if pending is not None else level))
    while at < len(tex):
        c = tex[at]
        if c == '\\':
            name = re.match(r'\\([A-Za-z]+|.)', tex[at:], re.S)
            at += name.end()
            name = name[1]
            if name in ('text', 'textbf', 'textit', 'texttt', 'textrm', 'mathrm', 'mathbf', 'mathit', 'mathtt', 'mathsf', 'operatorname',
                        'mathcal', 'mathbb', 'boldsymbol', 'overline', 'underline', 'frac', 'dfrac', 'tfrac', 'binom', 'left', 'right'):
                continue
            if name in ('begin', 'end'):
                skip = re.match(r'\{[^}]*\}(\{[^}]*\})?', tex[at:])
                at += skip.end() if skip else 0
                continue
            if name in COMMANDS:
                put(COMMANDS[name])
            elif name in WORDY:
                put(name)
            elif not name.isalpha():
                put(name if name in '%#&$_|' else ' ')
            pending = None
        elif c in '^_':
            pending = 1 if c == '^' else -1
            at += 1
        elif c == '{':
            stack.append(level)
            level, pending = pending if pending is not None else level, None
            at += 1
        elif c == '}':
            level, pending = stack.pop() if stack else 0, None
            at += 1
        else:
            put('−' if c == '-' else ' ' if c == '&' else c)      # "&" only aligns columns
            pending = pending if c.isspace() else None
            at += 1
    return out


FENCE = re.compile(r'(?ms)^[ \t]*(`{3,})[^\n]*\n(.*?)^[ \t]*\1[ \t]*$')
INLINE = re.compile(r'(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)|(?<![\\$])(\$\$?)(?!\$)((?:\\.|[^$\\])+?)\3', re.S)


def prose_text(text):
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)|<!--.*?-->', ' ', text, flags=re.S)
    text = re.sub(r'\]\([^)\s]*\)', ' ', text)
    text = re.sub(r'<(sup|sub)>(.*?)</\1>', lambda m: ('\x01' if m[1] == 'sup' else '\x02') + m[2] + '\x03', text)
    text = unescape(re.sub(r'</?[a-zA-Z][^>]*>', ' ', text))
    text = re.sub(r'(?m)^(?:> ?)?#* ?', '', text)
    text = re.sub(r'\\([^\w\s])', r'\1', text)
    level, out = 0, []
    for c in text:
        if c in '\x01\x02\x03':
            level = {'\x01': 1, '\x02': -1, '\x03': 0}[c]
        else:
            out.append((c, level))
    return out


LABEL = re.compile(r'\W*(?:sample|example|standard)?\s*(?:input|output|\w+\.(?:in|out|txt)|std(?:in|out))(?:\.txt)?\s*(?:for|of)?\s*(?:the)?\s*(?:sample|example)?\s*(?:input)?\s*#?\s*\d*\W*', re.I)


def is_label(text):
    """Headings of samples may be written alike on all pages, such as "Sample Input 1" for "standard input"."""
    text = text.replace('\\', '')
    return bool(LABEL.fullmatch(text)) and re.search(r'sample|example|standard|\d', text, re.I) is not None


def markdown_text(markdown):
    """Return the squeezed text of a page and, apart from it, its sample and code lines."""
    pairs, code, at = [], [], 0
    markdown = re.sub(r'(?m)^(?:#+ |\*\*)(.*?)(?:\*\*)?$', lambda m: '' if is_label(m[1]) else m[0], markdown)
    markdown = re.sub(r'(?m)^\s*[-*+] ', '', markdown)
    for fence in FENCE.finditer(markdown):
        pairs += inline_text(markdown[at:fence.start()])
        code += [line for line in fence[2].split('\n') if line.strip()]
        pairs.append((' ', 0))
        at = fence.end()
    pairs += inline_text(markdown[at:])
    return squeeze(pairs), code


def inline_text(text):
    pairs, at = [], 0
    for m in INLINE.finditer(text):
        pairs += prose_text(text[at:m.start()])
        pairs += [(m[2], 0)] if m[1] else math_text(m[4])
        at = m.end()
    return pairs + prose_text(text[at:])


def office_letters():
    """Return what the glyph numbers of the fonts of Microsoft Office stand for.

    Word can save a PDF whose letters have no names, only the numbers that they have in the
    font. In these fonts the numbers follow the alphabet, so they can be read.
    """
    plain = {n: chr(n + 29) for n in range(3, 98)} | dict(zip(range(177, 183), '–—“”‘’'))
    formula = {4: 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 131: 'abcdefghijklmnopqrstuvwxyz', 882: '0123456789',
               1827: 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 1853: 'abcdefghijklmnopqrstuvwxyz',                  # slanted
               2157: 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 2183: 'abcdefghijklmnopqrstuvwxyz', 2777: '0123456789',      # bold
               2868: '0123456789', 2878: '+−', 3002: 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 3028: 'abcdefghijklmnopqrstuvwxyz',  # small
               3404: '=≠', 3407: '<>≤≥', 3397: '+−', 4666: '(){}[]'}
    formula = {first + i: c for first, letters in formula.items() for i, c in enumerate(letters)}
    formula |= {3: ' ', 481: ',', 485: '…', 513: '|', 963: '∑', 1314: '′', 1372: '→', 1488: '∈', 1710: '⋯', 4593: '′'}
    return {'TimesNewRoman': plain, 'Arial': plain, 'CourierNew': plain, 'Cambria': formula}


def tex_codes():
    """Return what the codes of TeX fonts stand for. Codes 0 to 9 are stored as 161 to 170, codes 10 to 32 as 173 to 195."""
    low = lambda letters: {chr((161 if i < 10 else 163) + i): c for i, c in enumerate(letters) if c != ' '}
    capitals, rest = 'ΓΔΘΛΞΠΣΥΦΨΩ', 'αβγδεζηθικλμνξπρστυφχ'
    return {'CMR': low(capitals) | {'®': 'ff', '¯': 'fi', '°': 'fl', '±': 'ffi', '²': 'ffl', '\\': '“', '"': '”'},
            'CMMI': low(capitals + rest) | {':': '.', ';': ',', '=': '\u0338'},
            'CMSY': low('−·×∗÷⋄±∓⊕⊖⊗⊘⊙◯∘•≍≡⊆⊇≤≥') | dict(zip('012689:;[\\^_bcdefghijkp', '′∞∈\u0338∀∃¬∅∪∩∧∨⌊⌋⌈⌉{}⟨⟩|‖√')),
            'CMEX': {'P': '∑', 'X': '∑', 'Q': '∏', 'Y': '∏', 'Ã': '(', '!': ')', '(': '{'}}


class Names(GlyphNames):
    """The names inside the fonts, the letters of Office fonts that were saved without names,
    and the signs of TeX fonts that were stored as plain characters under another font name."""
    TEX = re.compile(r"Ribbit's (CMR|CMMI|CMSY|CMEX|CMBX|CMTI)\d+$")
    def __init__(self, document):
        super().__init__(document)
        known, fits = office_letters(), defaultdict(Counter)
        self.letters = {}
        for page in document:
            for span in page.get_texttrace():
                font = span['font'].split('+')[-1]
                table = next((known[k] for k in known if font.startswith(k)), None)
                for code, glyph, *_ in span['chars'] if table else ():
                    if code > 32 and code != 0xFFFD:           # letters that do have a name must agree with the table
                        fits[font][table.get(glyph, '').translate(SAME) == chr(code).translate(SAME)] += 1
                    self.letters[font] = table
        for font, seen in fits.items():
            if seen[False]:
                del self.letters[font]

    def page(self, page):
        found = super().page(page)
        tex = tex_codes()
        for span in page.get_texttrace():
            font = span['font'].split('+')[-1]
            table, kind = self.letters.get(font, {}), self.TEX.match(font)
            codes = tex.get(kind[1], tex['CMR']) if kind else {}
            for code, glyph, origin, _ in span['chars']:
                if chr(code) in codes:
                    found[round(origin[0], 1), round(origin[1], 1), chr(code)] = codes[chr(code)]
                if code in (0, 0xFFFD) and glyph in table:
                    place = round(origin[0], 1), round(origin[1], 1)
                    found[place] = found[place + ('\ufffd',)] = table[glyph]
        return found


def pdf_text(document, figures, left_out=()):
    """Return the PDF's rows as (space before, character, level) without its figures, its margins,
    and what the comparison of characters cannot see: text inside figures, and pictures left out."""
    names, every, left_out = Names(document), [], list(left_out)
    for page in document:
        every.append((page, page_glyphs(page, Counter(), names), page_marks(page)))
    boxes = defaultdict(list)
    for figure in figures:
        boxes[figure['page']].append(fitz.Rect(figure['box']))
    ranges = header_footer([(p, g, merge_rules(m[0], 'h'), m[2], merge_rules(m[1], 'v')) for p, g, m in every], Counter())
    rows, margins, unseen = [], [], []
    for (page, glyphs, marks), (low, high) in zip(every, ranges):
        inside = lambda g: any(b.contains(fitz.Point(g.mid, g.y - .3 * g.size)) for b in boxes[page.number + 1])
        for line in build_lines([g for g in glyphs if inside(g)], page.number, Counter()):
            if len(re.findall(r'[^\W\d_]{2,}', line.text)) >= 5 or re.search(r'sample\s+(in|out)put', line.text, re.I):
                unseen.append(f'text inside a figure on page {page.number + 1}: {" ".join(line.text.split())}')
        glyphs = [g for g in glyphs if not inside(g)]
        pictures = []
        for image in page.get_image_info():
            box = fitz.Rect(image['bbox']) & page.rect
            middle = fitz.Point((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
            if min(box.width, box.height) < 3 or box.get_area() > .8 * page.rect.get_area() or not low < middle.y < high \
                    or any(b.contains(middle) for b in boxes[page.number + 1]):
                continue
            near = [g for g in glyphs if abs(g.y - .3 * g.size - middle.y) < .6 * g.size]
            before = ''.join(g.c for g in sorted(near, key=lambda g: g.x0) if g.mid < middle.x)[-15:]
            pictures.append(f'at {box.x0:.0f},{box.y0:.0f}' + (f' after "{before}"' if before else ''))
        if pictures:
            unseen.append(f'pictures that are not figures on page {page.number + 1}: {len(pictures)}, {"; ".join(pictures[:4])}')
        body = lambda g: low < g.y - .2 * g.size < high
        for line in build_lines([g for g in glyphs if not body(g)], page.number, Counter()):
            row, last = [], None
            for g in sorted(line.glyphs, key=lambda g: g.x0):
                gap = g.x0 - last.x1 if last else 99
                row.append(('' if gap <= .16 * line.size else ' ' if gap < 1.2 * line.size else '\n', g.c, 0))
                last = g
            margins.append((page.number, row))
        bars = [r for r in merge_rules(marks[0], 'h') if not any(        # a rule that meets an upright one belongs to a table
            v.y0 - 2 < r.y0 < v.y1 + 2 and r.x0 - 3 < v.x0 < r.x1 + 3 for v in merge_rules(marks[1], 'v'))]
        glyphs, _ = collapse_structures([g for g in glyphs if body(g)], bars, Counter())      # fractions and roots
        for line in build_lines(glyphs, page.number, Counter()):
            row, last = [], None
            for g in sorted(line.glyphs, key=lambda g: g.x0):
                raised = g.y < line.y - .12 * line.size
                level = 1 if raised else -1 if g.y > line.y + .06 * line.size else 0
                gap = g.x0 - last.x1 if last else 99
                space = '' if gap <= .16 * line.size else ' ' if gap < 1.2 * line.size else '\n'
                if g.latex is not None:
                    row += [(space if not i else '', c, at or level) for i, (part, at) in enumerate(math_text(g.latex)) for c in part]
                elif last or g.c not in BULLETS:
                    row.append((space, g.c, level))
                last = g
            if row and ' '.join(line.text.split()) in left_out and not .2 < line.y / page.rect.height < .85:
                left_out.remove(' '.join(line.text.split()))
            else:
                rows.append(row)
    return rows, margins, unseen


def take_code(rows, code):
    """Remove each code line from the row that prints it. Return the lines that no row prints."""
    clean = lambda s: ' '.join(s.translate(SAME).replace('−', '-').split())
    missing = []
    for line in code:
        wanted, best = clean(line), None
        for number, row in enumerate(rows):
            text, places = '', []
            for i, (space, c, _) in enumerate(row):
                piece = (' ' if space and text else '') + c.translate(SAME).replace('−', '-')
                text += piece
                places += [i] * len(piece)
            for m in re.finditer(r'(?<!\S)' + re.escape(wanted) + r'(?!\S)', text):
                first, last = places[m.start()], places[m.end() - 1]
                edges = (row[first][0] == '\n') + (last + 1 == len(row) or row[last + 1][0] == '\n')
                if best is None or edges > best[0]:
                    best = edges, number, first, last
            if best and best[0] == 2:
                break
        if best is None:
            missing.append(line)
        else:
            _, number, first, last = best
            rows[number][first:last + 1] = [('\n', '\n', 0)]
    return missing


def pdf_pairs(rows):
    pairs = []
    for row in rows:
        cells = [[]]
        for item in row:
            if item[0] == '\n':
                cells.append([])
            cells[-1].append(item)
        shown = [text for cell in cells if (text := ''.join(space + c for space, c, _ in cell).strip())]
        titles = all(map(is_label, shown)) or len(shown) > 1 and len(set(shown)) > 1 and all(map(LABEL.fullmatch, shown))
        for cell in cells:
            if not titles:
                pairs += [(part, level if part is c else 0) for space, c, level in cell for part in (space, c)]
            pairs.append((' ', 0))
    return squeeze(pairs)


# --- comparing ---------------------------------------------------------------------------------

def unmatched(text, other):
    """Return the runs of `text` that are not inside any window shared with `other`."""
    known = {other[i:i + WINDOW] for i in range(len(other) - WINDOW + 1)}
    seen = bytearray(len(text))
    for i in range(len(text) - WINDOW + 1):
        if text[i:i + WINDOW] in known:
            seen[i:i + WINDOW] = b'\1' * WINDOW
    return [(m.start(), m.end()) for m in re.finditer(rb'\0+', bytes(seen))]


def show(runs):
    return ' | '.join(f'{before[-8:]}[{run}]{after[:8]}' for run, before, after, *_ in runs)


def differences(page, original):
    """Compare two squeezed texts both ways. Return the differences and the places they cover."""
    a, b = ''.join(c for c, _ in page), ''.join(c for c, _ in original)
    only_page = [(a[s:e], a[max(0, s - 12):s], a[e:e + 12], s, e) for s, e in unmatched(a, b)]
    only_pdf = [(b[s:e], b[max(0, s - 12):s], b[e:e + 12], s, e) for s, e in unmatched(b, a)]
    covered = [{i for r in runs for i in range(r[3], r[4])} for runs in (only_page, only_pdf)]
    moved = Counter(r[0] for r in only_page) & Counter(r[0] for r in only_pdf)      # short pieces in another place
    for runs in (only_page, only_pdf):
        left = Counter(moved)
        for r in list(runs):
            if left[r[0]]:
                left[r[0]] -= 1
                runs.remove(r)
    written, printed = Counter(a), Counter(b)
    unnamed = printed.pop(UNNAMED, 0)
    if not only_page and not only_pdf:
        total = Counter(a)
        total.subtract(Counter(b))
        counts = ' '.join(f'{c}{n:+d}' for c, n in sorted(total.items()) if n)
        found = [f'a different number of characters: {counts}'] if counts else []
    elif unnamed and not printed - written:
        found = [f'the PDF has {unnamed} characters without a name; written there: {show(only_page) or "nothing"}']
    elif not unnamed and written == printed:
        found = [f'the same characters in another order: {show(only_page)} instead of {show(only_pdf)}']
    elif not only_pdf:
        found = [f'only on the page: {show(only_page)}']
    else:
        found = [f'only on the page: {show([r])}' for r in only_page] + [f'only in the PDF: {show([r])}' for r in only_pdf]
    return found, covered


def level_differences(page, original, covered):
    """Digits that are raised or lowered in one text only, such as 10^5 against 105."""
    def marked(text, skip):
        return Counter((''.join(c for c, _ in text[max(0, i - 3):i]) + '^_'[level < 0] + c)
                       for i, (c, level) in enumerate(text) if level and c.isdigit() and i not in skip)
    a, b = marked(page, covered[0]), marked(original, covered[1])
    return [f'raised or lowered only on the page: {k}' for k in (a - b).elements()] + \
           [f'raised or lowered only in the PDF: {k}' for k in (b - a).elements()]


def compare_page(document, markdown, figures, left_out=()):
    rows, margins, unseen = pdf_text(document, figures, left_out)
    page, code = markdown_text(markdown)
    if sum(map(len, rows + [row for _, row in margins])) < 80:
        return ['The PDF has no readable text, so nothing could be compared.']
    # A sample at the foot of a page can look like a footer. Margin text that the page has is
    # compared like any other, and the rest is listed so that somebody confirms it is a header.
    missing = take_code(rows + [row for _, row in margins], code)
    # Bare numbers are page numbers only when they count up with the pages.
    offsets = defaultdict(set)
    for number, row in margins:
        text = ''.join(c for _, c, _ in row).strip()
        if text.isdigit():
            offsets[int(text) - number].add(number)
    counted = {offset for offset, on in offsets.items() if len(on) > 1}
    whole, lost, spare, kept = ''.join(c for c, _ in page), [], '', []
    for number, row in margins:
        text = ''.join(space + c for space, c, _ in row).strip()
        key = ''.join(c for c, _ in squeeze([(text, 0)]))
        cells = [cell for cell in text.split('\n') if cell.strip()]
        if not key or all(map(is_label, cells)):
            continue
        if len(key) > 6 and key in whole:
            kept.append(row)
        elif text.isdigit() and int(text) - number in counted:
            continue
        elif not re.fullmatch(r'\W*(page\W*\d{1,3}(\W*(of|/)\W*\d+)?|\d{1,3}\W*(of|/)\W*\d+)\W*', text, re.I):
            lost.append(' '.join(text.split()))
            spare += key
    surplus = Counter(c for c, _ in pdf_pairs(rows + kept))
    surplus.subtract(Counter(whole))
    for row in list(kept):                 # a header that repeats words of the page
        letters = Counter(c for c, _ in pdf_pairs([row]))
        if all(surplus[c] >= n for c, n in letters.items()):
            surplus.subtract(letters)
            kept.remove(row)
    original = pdf_pairs(rows + kept)
    found, covered = differences(page, original)
    found = [d for d in found if not (d.startswith('only on the page') and all(
        len(run) > 3 and run in spare for run in re.findall(r'\[(.*?)\]', d)))]
    if lost:
        found.append('margin text that is not on the page: ' + ' | '.join(dict.fromkeys(lost)))
    unseen += [f'nothing follows the title "{title}"' for title in re.findall(
        r'(?mi)^#+ *((?:sample|example) *(?:in|out)put[ #]*\d*) *\n+(?=#|\Z)', markdown.strip() + '\n')]
    return found + unseen + level_differences(page, original, covered) + [f'sample line not in the PDF: {line}' for line in missing]


# --- stages ------------------------------------------------------------------------------------

def open_items(batch):
    for path in sorted(batch.glob('*/info.json')):
        yield path.parent, read_json(path)


def listed(corpus, path):
    """Take the sections of a list, such as pages of the converter that turned out to be damaged."""
    problems = read_json(corpus / 'manifest.json')['problems']
    return [(item['problem_id'], item['faults'], problems[item['problem_id']]) for item in read_json(path)]


def pick(corpus, transcriptions, role, count, seed):
    """Choose sections spread over every kind of rejection and length."""
    problems = read_json(corpus / 'manifest.json')['problems']
    taken = {(info['problem_id'], info['role']) for b in BATCHES.glob('*') for _, info in open_items(b)}
    groups = defaultdict(list)
    for item in read_json(corpus / 'conversions/report.json')['queue']:
        key = item['problem_id'], item['role']
        if (item['role'] != role or 'Not in English' in item['reasons'] or key in taken
                or (transcriptions / 'problems' / f'{key[0]}.{role}.json').exists()):
            continue
        reason = 'No usable text layer' if 'No usable text layer' in item['reasons'] else sorted(item['reasons'])[0].split(' “')[0]
        groups[reason if len(item['reasons']) < 3 else 'many: ' + reason].append((key[0], item['reasons']))
    rng = random.Random(seed)
    for group in groups.values():
        rng.shuffle(group)
    # Large groups are drawn from more often, small ones still get a turn.
    order = sorted(((i + rng.random()) / len(g) ** .5, name, i) for name, g in groups.items() for i in range(len(g)))
    return [(*groups[name][i], problems[groups[name][i][0]]) for _, name, i in order[:count]]


def prepare(args):
    batch = BATCHES / args.batch
    if batch.exists():
        raise SystemExit(f'{batch} exists already.')
    words = Counter({w: int(n) for w, n in (line.split() for line in WORDS.read_text(encoding='utf-8').splitlines())})
    signal.signal(signal.SIGALRM, too_late)
    chosen = listed(args.output, args.list) if args.list else \
        pick(args.output, args.transcriptions, args.role, args.count, args.seed)
    for number, (pid, reasons, problem) in enumerate(chosen, 1):
        pdf = problem['materials'][args.role]['pdf']
        folder = batch / f'{number:03}-{pid[:8]}'
        folder.mkdir(parents=True)
        with fitz.open(args.output / pdf['path']) as document:
            signal.alarm(SECONDS)
            try:
                result = convert(document, words)
                draft, figures, dropped = result.markdown, result.figures, [t for _, t in result.dropped]
            except Exception as error:
                draft, figures, dropped = '\n\n'.join(p.get_text() for p in document), [], [f'converter failed: {error!r}']
            finally:
                signal.alarm(0)
            pages = document.page_count
            for page in document:
                page.get_pixmap(dpi=args.dpi).save(folder / f'pdf-{page.number + 1}.png')
        figures = [{'page': f['page'], 'box': [round(v, 1) for v in f['box']], 'alt': f'Figure {i + 1}'} for i, f in enumerate(figures)]
        for name, data in (('info.json', {'problem_id': pid, 'role': args.role, 'title': problem['title'], 'pages': pages, 'pdf': pdf,
                                          'reasons': reasons, 'margins': dropped, 'draft_language': english(draft)}),
                           ('figures.json', figures), ('notes.json', {'explained': {}, 'notes': ''})):
            (folder / name).write_text(json_text(data), encoding='utf-8')
        for name in ('draft.md', 'page.md'):
            (folder / name).write_text(draft, encoding='utf-8')
    print(f'{number} sections in {batch}')


def problems_of(folder, info, corpus):
    """Return every open difference of one page and those already explained."""
    markdown, figures = (folder / 'page.md').read_text(encoding='utf-8'), read_json(folder / 'figures.json')
    found = content_issues(info['role'], markdown)
    used = [int(n) for n in FIGURE.findall(markdown)]
    if sorted(used) != list(range(len(figures))):
        found.append(f'figures.json has {len(figures)} figures but the page uses {used}')
    if english(markdown) is False:
        found.append('Not in English')
    found += [f'unreadable character: {m[0]!r}' for m in re.finditer(r'.{0,12}[\ufffd\ue000-\uf8ff\x00-\x08\x0b-\x1f].{0,12}', markdown)]
    notes = read_json(folder / 'notes.json')
    explained = notes['explained']
    with fitz.open(corpus / info['pdf']['path']) as document:
        found += compare_page(document, markdown, figures, notes.get('left_out', ()))
    unused = [f'explanation no longer needed: {key}' for key in explained if key not in found]
    return [d for d in found if d not in explained] + unused, sum(d in explained for d in found)


def compare(args):
    items = [(f, i) for f, i in open_items(BATCHES / args.batch) if not args.only or any(f.name.startswith(o) for o in args.only)]
    bad_math, _ = math_errors(args.output, {f: (f / 'page.md').read_text(encoding='utf-8') for f, _ in items})
    clean = 0
    for folder, info in items:
        found, explained = problems_of(folder, info, args.output)
        found += [f'formula does not render: {e}' for e in bad_math.get(folder, [])]
        (folder / 'compare.json').write_text(json_text({'markdown_sha256': digest(folder / 'page.md'),
            'figures_sha256': digest(folder / 'figures.json'), 'notes_sha256': digest(folder / 'notes.json'),
            'open': found, 'explained': explained}), encoding='utf-8')
        clean += not found
        if found:
            print(f'{folder.name}  {info["title"]}: {len(found)}')
            for d in found[:args.show]:
                print('    ' + d[:200])
    print(f'{clean} of {len(items)} agree with the PDF')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def look(args):
    """Draw the PDF on the left and the finished page on the right."""
    from playwright.sync_api import sync_playwright
    from corpus.sources.import_usaco_corpus_html import pandoc
    import base64
    with sync_playwright() as playwright, playwright.chromium.launch() as browser:
        view = browser.new_page(viewport={'width': 1560, 'height': 900})
        for folder, info in open_items(BATCHES / args.batch):
            if args.only and not any(folder.name.startswith(o) for o in args.only):
                continue
            for old in folder.glob('look-*.png'):
                old.unlink()
            markdown, figures = (folder / 'page.md').read_text(encoding='utf-8'), read_json(folder / 'figures.json')
            left, pictures = '', {}
            with fitz.open(args.output / info['pdf']['path']) as document:
                for page in document:
                    marks = [fitz.Rect(b[:4]) for b in page.get_text('blocks')] + [fitz.Rect(i['bbox']) for i in page.get_image_info()]
                    area = fitz.Rect(marks[0]) if marks else page.rect
                    for m in marks:
                        area |= m
                    area = (area + (-8, -8, 8, 8)) & page.rect
                    data = page.get_pixmap(dpi=170, clip=area).tobytes('png')
                    left += f'<img src="data:image/png;base64,{base64.b64encode(data).decode()}" style="width:100%"><hr>'
                for number, figure in enumerate(figures):
                    data = document[figure['page'] - 1].get_pixmap(dpi=144, clip=fitz.Rect(figure['box'])).tobytes('png')
                    pictures[number] = 'data:image/png;base64,' + base64.b64encode(data).decode()
            html = pandoc(FIGURE.sub(lambda m: f'https://figure.invalid/{m[1]}', markdown), 'gfm+tex_math_dollars', 'html', '--mathjax')
            html = re.sub(r'https://figure\.invalid/(\d+)', lambda m: pictures.get(int(m[1]), ''), html)
            view.set_content('<style>body{margin:0;font:17px/1.4 serif;display:flex}#l,#r{width:760px;padding:8px;box-sizing:border-box}'
                             '#r{border-left:2px solid red}pre{background:#eee;padding:6px;white-space:pre-wrap;margin:6px 0}code{background:#eee}'
                             'h1,h2,h3,h4{margin:8px 0}p{margin:8px 0}img{max-width:100%}td,th{border:1px solid #888;padding:3px}table{border-collapse:collapse}'
                             f'</style><div id="l">{left}</div><div id="r">{html}</div>')
            view.evaluate("window.MathJax = {svg: {fontCache: 'none'}}")
            view.add_script_tag(content=(args.output / MATHJAX).read_text(encoding='utf-8'))
            view.evaluate('MathJax.startup.promise')
            height = max(900, int(view.evaluate("Math.max(...[...document.querySelectorAll('#l>*,#r>*')].map(e => e.getBoundingClientRect().bottom))")) + 12)
            view.set_viewport_size({'width': 1560, 'height': height})
            tops = range(0, max(1, height - 60), 1500)
            for part, top in enumerate(tops, 1):
                view.screenshot(path=folder / f'look-{part}.png', full_page=True,
                                clip={'x': 0, 'y': top, 'width': 1560, 'height': min(1560, height - top)})
            print(folder.name, info['title'], f'{len(tops)} pictures')


def accept(args):
    """Install pages that agree with the PDF and passed the second reading unchanged."""
    batch, done, waiting = BATCHES / args.batch, 0, []
    store = PdfStore(batch / 'store', LOCAL_ROOT, read_json(args.output / 'inputs/archive-index.json'))
    for folder, info in open_items(batch):
        checked = read_json(folder / 'compare.json') if (folder / 'compare.json').exists() else {}
        second = read_json(folder / 'second.json') if (folder / 'second.json').exists() else {}
        now, notes = digest(folder / 'page.md'), read_json(folder / 'notes.json')
        same = all(checked.get(f'{n}_sha256') == digest(folder / f) for n, f in
                   (('markdown', 'page.md'), ('figures', 'figures.json'), ('notes', 'notes.json')))
        if notes.get('leave_out') or not same or checked['open'] or second.get('markdown_sha256') != now or second.get('verdict') != 'same':
            waiting.append(f'{folder.name}: ' + (notes.get('leave_out') or ('not compared since the last change' if not same else
                           f'{len(checked["open"])} open differences' if checked['open'] else 'needs a second reading')))
            continue
        pdf, source = info['pdf'], info['pdf']['source']
        original = Pdf(pdf['sha256'], (args.output / pdf['path']).resolve(), pdf['kind'])
        markdown, assets, locator = (folder / 'page.md').read_text(encoding='utf-8'), [], source.get('locator') or {}
        (args.transcriptions / 'assets').mkdir(parents=True, exist_ok=True)
        figures = read_json(folder / 'figures.json')
        order = [int(n) for n in FIGURE.findall(markdown)]
        for number in order:
            figure = dict(figures[number])
            if locator.get('regions'):
                left, top = locator['regions'][figure['page'] - 1]['box'][:2]
                box = figure['box']
                figure['box'] = [round(v, 2) for v in (box[0] + left, box[1] + top, box[2] + left, box[3] + top)]
            assets.append(store.figure(original, source, locator, figure, assets=args.transcriptions / 'assets'))
        paths = iter(assets)
        body = (FIGURE.sub(lambda m: next(paths)['path'], markdown).strip('\n') + '\n').encode('utf-8')
        explained = [f'{key} ({why})' for key, why in notes['explained'].items()]
        record = {
            'schema_version': 1, 'problem_id': info['problem_id'], 'role': info['role'], 'status': 'ready', 'language': 'en',
            'task_mode': notes.get('task_mode'), 'kind': None, 'source': source, 'pdf_sha256': pdf['sha256'],
            'markdown_sha256': hashlib.sha256(body).hexdigest(), 'reviewed_pdf_pages': list(range(1, info['pages'] + 1)),
            'assets': assets, 'issues': [],
            'review_notes': ' '.join(filter(None, [
                f'Written by {args.author} from the converter\'s draft and the PDF\'s pages, compared with the PDF\'s text by '
                f'corpus/transcribe.py, then read again beside the PDF by {args.reader}.', notes['notes'],
                'Differences explained: ' + '; '.join(explained) + '.' if explained else ''])),
            'transcribed': {'batch': args.batch, 'date': str(date.today()), 'author': args.author, 'second_reader': args.reader,
                            'differences_explained': notes['explained'], 'corrected_in_second_reading': second.get('found', [])}}
        prefix = args.transcriptions / 'problems' / f'{info["problem_id"]}.{info["role"]}'
        if Path(f'{prefix}.json').exists():
            continue
        Path(f'{prefix}.md').write_bytes(body)
        Path(f'{prefix}.json').write_text(json_text(record), encoding='utf-8')
        try:
            reviewed_transcription(args.transcriptions, store, info['problem_id'], info['role'], original, source, install_assets=True)
        except Exception:
            Path(f'{prefix}.md').unlink()
            Path(f'{prefix}.json').unlink()
            raise
        done += 1
    print(f'{done} pages added to {args.transcriptions}')
    for line in waiting:
        print('waiting  ' + line)


def audit(args):
    """Run the comparison on pages that are already in transcriptions/, or that the converter made. Changes nothing."""
    problems, report = read_json(args.output / 'manifest.json')['problems'], []
    root = args.output / 'conversions' if args.converted else args.transcriptions
    for path in sorted((root / 'problems').glob(f'*.{args.role}.json')):
        review = read_json(path)
        pdf = problems[review['problem_id']]['materials'][review['role']].get('pdf')
        if not pdf or review.get('transcribed') or pdf['sha256'] != review['pdf_sha256'] or not review['language'].startswith('en'):
            continue
        locator = review['source'].get('locator') or {}
        figures = []
        for asset in review['assets']:
            place = asset['locator']
            if not locator:
                figures.append({'page': place['page'], 'box': place['box']})
            for number, region in enumerate(locator.get('regions') or [{'page': p, 'box': [0, 0, 9999, 9999]} for p in locator.get('pages', [])], 1):
                if region['page'] == place.get('page') and fitz.Rect(region['box']).intersects(fitz.Rect(place['box'])):
                    left, top = region['box'][:2]
                    x0, y0, x1, y1 = place['box']
                    figures.append({'page': number, 'box': [x0 - left, y0 - top, x1 - left, y1 - top]})
        with fitz.open(args.output / pdf['path']) as document:
            try:
                found = compare_page(document, path.with_suffix('.md').read_text(encoding='utf-8'), figures)
            except Exception as error:
                found = [f'could not be compared: {error!r}']
        report.append({'problem_id': review['problem_id'], 'role': review['role'], 'title': problems[review['problem_id']]['title'],
                       'differences': found})
    report.sort(key=lambda r: len(r['differences']))
    BATCHES.mkdir(parents=True, exist_ok=True)
    (BATCHES / f'audit-{"converted-" if args.converted else ""}{args.role}.json').write_text(json_text(report), encoding='utf-8')
    sizes = Counter(min(len(r['differences']), 10) for r in report)
    print(len(report), 'pages; differences per page:', dict(sorted(sizes.items())))


def main():
    parser = ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('stage', choices=('prepare', 'compare', 'look', 'accept', 'audit'))
    parser.add_argument('batch', nargs='?', default='', help='Name of the batch folder in work/transcribe/.')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT, help='Corpus directory.')
    parser.add_argument('--transcriptions', type=Path, default=DEFAULT_TRANSCRIPTIONS)
    parser.add_argument('--role', choices=('statement', 'editorial'), default='statement')
    parser.add_argument('--converted', action='store_true', help='Audit the converter\'s pages instead of transcriptions/.')
    parser.add_argument('--count', type=int, default=50)
    parser.add_argument('--list', type=Path, help='Prepare the problems of this JSON list (problem_id, faults) instead of choosing.')
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--dpi', type=int, default=110)
    parser.add_argument('--show', type=int, default=12, help='Differences to print per page.')
    parser.add_argument('--only', nargs='*', default=[], help='Folder name prefixes.')
    parser.add_argument('--author', default='Claude')
    parser.add_argument('--reader', default='Claude')
    args = parser.parse_args()
    args.output, args.transcriptions = args.output.resolve(), args.transcriptions.resolve()
    if args.stage != 'audit' and not re.fullmatch(r'[\w.-]+', args.batch):
        parser.error('Name the batch.')
    globals()[args.stage](args)


if __name__ == '__main__':
    main()
