"""Convert a PDF made with LaTeX into Markdown without a language model.

LaTeX PDFs keep the font, size and baseline of every glyph. Those identify math
letters, code, headings, superscripts, subscripts and fractions. The converter
does not guess: whatever it does not recognise is listed in `reasons`, and a
result with reasons has to be reviewed or transcribed in another way.
"""
from collections import Counter
from dataclasses import dataclass, field
import re
import unicodedata

import fitz

from scripts.problem_corpus_glyph_names import GlyphNames, PIECE


CONVERTER_VERSION = 1

GREEK = dict(zip('αβγδεζηθικλμνξπρστυφχψωϕϑϵϱϖςΓΔΘΛΞΠΣΥΦΨΩ∆', (
    r'\alpha \beta \gamma \delta \varepsilon \zeta \eta \theta \iota \kappa \lambda \mu \nu \xi \pi \rho \sigma '
    r'\tau \upsilon \varphi \chi \psi \omega \phi \vartheta \epsilon \varrho \varpi \varsigma \Gamma \Delta \Theta '
    r'\Lambda \Xi \Pi \Sigma \Upsilon \Phi \Psi \Omega \Delta').split()))
SYMBOLS = {
    '≤': r'\le', '≥': r'\ge', '⩽': r'\le', '⩾': r'\ge', '≦': r'\le', '≧': r'\ge', '≠': r'\ne', '−': '-', '·': r'\cdot',
    '×': r'\times', '→': r'\to', '←': r'\gets', '↔': r'\leftrightarrow', '⇒': r'\Rightarrow', '⇐': r'\Leftarrow',
    '⇔': r'\Leftrightarrow', '↑': r'\uparrow', '↓': r'\downarrow', '⟨': r'\langle', '⟩': r'\rangle', '∈': r'\in',
    '∋': r'\ni', '⊕': r'\oplus', '⊗': r'\otimes', '∗': '*', '≡': r'\equiv', '◦': r'\circ', '∧': r'\land', '∨': r'\lor',
    '⌊': r'\lfloor', '⌋': r'\rfloor', '⌈': r'\lceil', '⌉': r'\rceil', '∪': r'\cup', '∩': r'\cap', '∞': r'\infty',
    '¬': r'\neg', '⊆': r'\subseteq', '⊂': r'\subset', '⊇': r'\supseteq', '⊃': r'\supset', '⊊': r'\subsetneq',
    '≺': r'\prec', '≻': r'\succ', '∀': r'\forall', '∃': r'\exists', '±': r'\pm', '∓': r'\mp', '÷': r'\div',
    '≈': r'\approx', '∼': r'\sim', '≃': r'\simeq', '≅': r'\cong', '∅': r'\emptyset', '∥': r'\|', '‖': r'\|',
    '∖': r'\setminus', '⋆': r'\star', '⋄': r'\diamond', 'ℓ': r'\ell', '∂': r'\partial', '∇': r'\nabla', '…': r'\ldots',
    '⋯': r'\cdots', '∣': r'\mid', '∤': r'\nmid', '⊥': r'\perp', '∑': r'\sum', '∏': r'\prod', '∫': r'\int',
    '⋃': r'\bigcup', '⋂': r'\bigcap', '{': r'\{', '}': r'\}', '%': r'\%', '#': r'\#', '&': r'\&', '$': r'\$', '_': r'\_',
    '|': '|', '′': "'", 'ℎ': 'h', '∙': r'\bullet', '⇥': r'\mapsto', '↦': r'\mapsto', 'ℏ': r'\hbar',
}
PLAIN_MATH = set("0123456789()[]+-=<>/,.;:!*'|?\"")
# Bytes of unmapped cmsy fonts that have only one possible reading.
SYMBOL_CODES = {'2': '∈', '6': '\u0338', '0': '′', 'h': '⟨', 'i': '⟩', 'b': '⌊', 'c': '⌋', 'd': '⌈', 'e': '⌉',
                'f': '{', 'g': '}', 'j': '|', 'k': '‖', 'p': '√'}
LIGATURES = {'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl', '\u00ad': '-', '\u00a0': ' ', '∆': 'Δ'}
ACCENTS = {'´': '\u0301', '`': '\u0300', '¨': '\u0308', 'ˆ': '\u0302', '˜': '\u0303', 'ˇ': '\u030c', '˘': '\u0306',
           '¯': '\u0304', '˙': '\u0307', '˚': '\u030a', '¸': '\u0327', '˝': '\u030b', '˛': '\u0328'}
BULLETS = '•∙▶■◦⋄–∗*'
RELATIONS = set('=<>≤≥⩽⩾≦≧≠−+·×→∈⊕≡/∼≈⊆⊂|*')
FONT = {
    'mathit': re.compile(r'^(CMMI|CMMIB|LMMathItalic|PLMathItalic|r?txmi|NewTXMI|pxmi|EU[RS]M|MathematicalPi|zplm|cmmi)', re.I),
    'symbol': re.compile(r'^(CMSY|CMBSY|LMMathSymbols|PLMathSymbols|txsy|pxsy|MSAM|MSBM|txsya|txsyb|cmsy|msam|msbm|Symbol)', re.I),
    'big': re.compile(r'^(CMEX|LMMathExtension|PLMathExtension|txex|pxex|cmex)', re.I),
    'code': re.compile(r'(CMTT|CMSLTT|SFTT|LMMono|Typewriter|NimbusMon|txb?tt|Courier|TeX-pcr|Inconsolata|Consol|'
                       r'SansMono|MonoSans|LucidaSansTypewriter|BeraMono|SourceCode|Menlo|Monaco)', re.I),
    'bold': re.compile(r'(CMBX|CMSSBX|SFBX|SFSX|SFBI|SFXC|Bold|-Medi|-Demi|rtxb|CMB10|Black)', re.I),
    'italic': re.compile(r'(CMTI|SFTI|SFSL|CMSL\d|CMSL$|SFIT|SFST|SFBI|Ital|Obli|Slant|CMBXTI)', re.I),
}
HEADINGS = re.compile(
    r'^(problem\s+)?(description|statement|input|output|interaction|examples?|notes?|explanations?|scoring|subtasks?|'
    r'constraints?|limits?|hints?|sample\b.*|input\s+(format|specification|data|file)|output\s+(format|specification|data|file)|'
    r'implementation(\s+details)?|grading|evaluation|task|background|remarks?|communication\s+protocol|'
    r'(sample|example)\s+(input|output|interaction|explanation)s?.*|explanation\s+(of|for)\b.*|local\s+testing|scores?)\s*:?$', re.I)


@dataclass
class Glyph:
    c: str
    x0: float
    x1: float
    y: float
    size: float
    font: str
    kind: str
    bold: bool = False
    italic: bool = False
    latex: str | None = None     # a structure already converted, such as a fraction
    color: int = 0
    thin: bool = False           # follows a thin space inside a number

    @property
    def mid(self):
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    glyphs: list
    y: float
    size: float
    page: int = 0

    @property
    def x0(self):
        return min(g.x0 for g in self.glyphs)

    @property
    def x1(self):
        return max(g.x1 for g in self.glyphs)

    @property
    def text(self):
        out, last = '', None
        for g in sorted(self.glyphs, key=lambda g: g.x0):
            if last is not None and g.x0 - last > .16 * self.size:
                out += ' '
            out += g.c
            last = g.x1
        return out


@dataclass
class Result:
    blocks: list = field(default_factory=list)
    reasons: Counter = field(default_factory=Counter)
    figures: list = field(default_factory=list)
    samples: list = field(default_factory=list)
    dropped: list = field(default_factory=list)
    in_figures: list = field(default_factory=list)
    labels: list = field(default_factory=list)      # (label in the PDF, label written)

    @property
    def markdown(self):
        return '\n\n'.join(b for b in self.blocks if b.strip()).strip() + '\n'


def font_kind(name):
    name = name.split('+')[-1]
    for kind in ('mathit', 'symbol', 'big', 'code'):
        if FONT[kind].search(name):
            return kind
    return 'text'


def page_glyphs(page, reasons, names=None):
    """Read each visible glyph with its baseline, joining nothing yet."""
    glyphs, seen = [], {}
    real = names.page(page) if names else {}
    unnamed = Counter()
    area = page.rect
    flags = fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_LIGATURES
    for block in page.get_text('rawdict', flags=flags)['blocks']:
        for line in block.get('lines', ()):
            upright = abs(line['dir'][0] - 1) < .01
            for span in line['spans']:
                name = span['font'].split('+')[-1]
                kind = font_kind(name)
                bold, italic = bool(FONT['bold'].search(name)), bool(FONT['italic'].search(name))
                previous, rest = None, ''
                for char in span['chars']:
                    c, box = char['c'], char['bbox']
                    if rest and c == rest[0]:      # already read as part of a ligature
                        rest = rest[1:]
                        continue
                    rest = ''
                    if c in '\u200e\u200f\u200b\ufeff':
                        continue
                    empty = box[2] - box[0] < .01
                    # "f" as wide as "ff" is a ligature whose other letters follow separately.
                    wide = previous and kind != 'code' and previous[1].x1 - previous[1].x0 > .45 * span['size']
                    if previous and c in 'fil' and (empty or wide or char['origin'] == previous[0]) and previous[0][1] == char['origin'][1]:
                        if previous[1].c in ('f', 'ff'):   # one ligature glyph reported letter by letter
                            previous[1].c += c
                            if not wide:
                                previous[1].x1 = max(previous[1].x1, box[2])
                            continue
                        if empty and previous[1].c in ('ff', 'fi', 'fl', 'ffi', 'ffl'):
                            continue
                    previous = None
                    if not (area.x0 - 1 < (box[0] + box[2]) / 2 < area.x1 + 1 and area.y0 - 1 < (box[1] + box[3]) / 2 < area.y1 + 1):
                        continue             # an excerpt keeps the hidden rest of its page
                    if c.isspace() or '\ufe00' <= c <= '\ufe0f':
                        continue
                    place = round(char['origin'][0], 1), round(char['origin'][1], 1)
                    drawn = real.get(place + (c,)) or real.get(place)
                    if drawn:
                        rest = drawn[1:] if len(drawn) > 1 and drawn[0] == c and drawn.isalpha() else ''
                        c = drawn
                    elif kind in ('symbol', 'big') and c not in '•':
                        unnamed[name] += 1
                    c = LIGATURES.get(c, c)
                    if c == PIECE:
                        reasons['Bracket or accent built from parts'] += 1
                    if not drawn and kind == 'symbol' and c in SYMBOL_CODES and not name.upper().startswith('MSBM'):
                        c = SYMBOL_CODES[c]
                    if kind == 'mathit' and len(c) == 1:
                        c = unicodedata.normalize('NFKC', c) if ord(c) > 0x1d3ff else c
                    x, y = char['origin']
                    key = (c, round(x), round(y))
                    if any((c, round(x) + i, round(y) + j) in seen for i in (-1, 0, 1) for j in (-1, 0, 1)):
                        old = next(seen[c, round(x) + i, round(y) + j] for i in (-1, 0, 1) for j in (-1, 0, 1)
                                   if (c, round(x) + i, round(y) + j) in seen)
                        if abs(old.x0 - box[0]) < .8 and abs(old.y - y) < .8 and box[2] - box[0] > 1.7:
                            old.bold = True          # a bold effect made by printing twice
                            continue
                    glyph = Glyph(c, box[0], box[2], y, span['size'], name, kind if upright else 'rotated',
                                  bold, italic, color=span['color'])
                    seen[key] = glyph
                    previous = (char['origin'], glyph) if c[:1] == 'f' else None
                    glyphs.append(glyph)
    if unnamed:
        reasons['Math glyph without a name'] += sum(unnamed.values())
    return glyphs


def page_marks(page):
    """Split drawings into horizontal rules, vertical rules and other artwork."""
    horizontal, vertical, art = [], [], []
    for drawing in page.get_drawings():
        rect = drawing['rect']
        if rect.width > page.rect.width * .97 and rect.height > page.rect.height * .9:
            continue
        fill, color = drawing.get('fill'), drawing.get('color')
        if drawing['type'] == 'f' and fill and min(fill) > .97:
            continue
        items = drawing['items']
        pieces = []
        for item in items:
            if item[0] == 'l':
                pieces.append(fitz.Rect(min(item[1].x, item[2].x), min(item[1].y, item[2].y),
                                        max(item[1].x, item[2].x), max(item[1].y, item[2].y)))
            elif item[0] == 're':
                r = fitz.Rect(item[1])
                if r.width < 1.6 or r.height < 1.6:
                    pieces.append(r)
                elif drawing['type'] == 's':
                    pieces += [fitz.Rect(r.x0, r.y0, r.x1, r.y0), fitz.Rect(r.x0, r.y1, r.x1, r.y1),
                               fitz.Rect(r.x0, r.y0, r.x0, r.y1), fitz.Rect(r.x1, r.y0, r.x1, r.y1)]
                else:
                    pieces = None
                    break
            else:
                pieces = None
                break
        if pieces is None or any(p.width >= 1.6 and p.height >= 1.6 for p in pieces):
            art.append(rect)
            continue
        for p in pieces:
            if p.height < 1.6 and p.width >= 1.6:
                horizontal.append(p)
            elif p.width < 1.6 and p.height >= 1.6:
                vertical.append(p)
    for image in page.get_image_info():
        box = fitz.Rect(image['bbox'])
        if box.height < 1.6 <= box.width:
            horizontal.append(box)
        elif box.width < 1.6 <= box.height:
            vertical.append(box)
    def visible(boxes):
        found = [fitz.Rect(max(b.x0, page.rect.x0), max(b.y0, page.rect.y0), min(b.x1, page.rect.x1), min(b.y1, page.rect.y1))
                 for b in boxes]
        return [b for b in found if b.x1 >= b.x0 and b.y1 >= b.y0 and max(b.width, b.height) > .3]
    return visible(horizontal), visible(vertical), visible(art)


def merge_rules(rules, axis):
    """Join collinear touching segments of table borders."""
    a, b, c = ('x0', 'x1', 'y0') if axis == 'h' else ('y0', 'y1', 'x0')
    merged = []
    for rule in sorted(rules, key=lambda r: (round(getattr(r, c)), getattr(r, a))):
        for old in merged:
            if abs(getattr(old, c) - getattr(rule, c)) < 1.2 and getattr(rule, a) <= getattr(old, b) + 1.5 \
                    and getattr(rule, b) >= getattr(old, a) - 1.5:
                setattr(old, a, min(getattr(old, a), getattr(rule, a)))
                setattr(old, b, max(getattr(old, b), getattr(rule, b)))
                break
        else:
            merged.append(fitz.Rect(rule))
    return merged


def grids(horizontal, vertical):
    """Find ruled boxes: vertical borders joined by horizontal ones."""
    lines = [('h', r) for r in horizontal if r.width > 25] + [('v', r) for r in vertical if r.height > 6]
    parent = list(range(len(lines)))

    def find(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for i, (kind, a) in enumerate(lines):
        for j, (other, b) in enumerate(lines[:i]):
            if kind != other and fitz.Rect(a.x0 - 2, a.y0 - 2, a.x1 + 2, a.y1 + 2).intersects(
                    fitz.Rect(b.x0 - .1, b.y0 - .1, b.x1 + .1, b.y1 + .1)):
                parent[find(i)] = find(j)
        if kind == 'v':
            for j, (other, b) in enumerate(lines[:i]):
                if other == 'v' and abs(a.y0 - b.y0) < 1 and abs(a.y1 - b.y1) < 1 and abs(a.x0 - b.x0) > 40:
                    parent[find(i)] = find(j)
    groups = {}
    for i, line in enumerate(lines):
        groups.setdefault(find(i), []).append(line)
    found = []
    for group in groups.values():
        h, v = [r for k, r in group if k == 'h'], [r for k, r in group if k == 'v']
        if len(h) < 2 and len(v) == 2 and abs(v[0].y0 - v[1].y0) < 2 and abs(v[0].y1 - v[1].y1) < 2:
            left, right = sorted(r.x0 for r in v)
            h = [fitz.Rect(left, v[0].y0, right, v[0].y0), fitz.Rect(left, v[0].y1, right, v[0].y1)]
        if len(h) >= 2 and len(v) >= 1:
            found.append((fitz.Rect(min(r.x0 for _, r in group), min(r.y0 for _, r in group),
                                    max(r.x1 for _, r in group), max(r.y1 for _, r in group)), h, v))
    return sorted(found, key=lambda g: g[0].y0)


def distinct(values, gap=2.5):
    out = []
    for value in sorted(values):
        if not out or value - out[-1] > gap:
            out.append(value)
    return out


# --- math ---------------------------------------------------------------------------------------

def letter_latex(g, reasons):
    c = g.c
    if g.latex is not None:
        return g.latex
    if c in GREEK:
        return GREEK[c]
    if g.kind == 'symbol' and 'A' <= c <= 'Z':
        return (r'\mathbb{%s}' if re.match(r'(?i)msbm|txsyb', g.font) else r'\mathcal{%s}') % c
    if c in SYMBOLS:
        return SYMBOLS[c]
    if c.isascii() and (c.isalnum() or c in PLAIN_MATH):
        return c
    if c in '’‘':
        return "'"
    if c in '–—':
        return '-'
    reasons['Unknown math symbol ' + (c if c.isprintable() and ord(c) < 0xe000 else f'U+{ord(c):04X}')] += 1
    return c


def join_dots(run):
    """Three spaced dots are one ellipsis."""
    out, i = [], 0
    while i < len(run):
        three = run[i:i + 3]
        if len(three) == 3 and all(g.latex is None and g.c == three[0].c for g in three) and three[0].c in '.·':
            dots = r'\ldots' if three[0].c == '.' else r'\cdots'
            out.append(Glyph('…', three[0].x0, three[2].x1, three[0].y, three[0].size, three[0].font, 'math', latex=dots))
            i += 3
        else:
            out.append(run[i])
            i += 1
    return out


def join_latex(parts):
    out = ''
    for part in parts:
        if out and part and re.search(r'\\[A-Za-z]+$', out) and re.match(r'[A-Za-z0-9]', part):
            out += ' '
        out += part
    return out


def words_latex(run, reasons):
    """Convert glyphs on one baseline; roman words inside math stay upright."""
    run = join_dots(run)
    out, i = [], 0
    spaced = {'≤', '≥', '⩽', '⩾', '≦', '≧', '≠', '=', '<', '>', '→', '←', '∈', '≡', '⇒', '+', '−', '×', '·', '⊕', '∧', '∨', '∪',
              '∩', '⊆', '⊂', '≈', '∼'}
    while i < len(run):
        g = run[i]
        if g.latex is None and g.c.isascii() and g.c.isalpha() and (g.kind == 'code' or g.kind == 'text' and not g.italic):
            j = i + 1
            while (j < len(run) and run[j].latex is None and run[j].c.isascii() and run[j].c.isalnum()
                   and run[j].kind == g.kind and run[j].bold == g.bold and run[j].italic == g.italic
                   and run[j].x0 - run[j - 1].x1 < .16 * g.size):
                j += 1
            word = ''.join(x.c for x in run[i:j])
            command = r'\texttt' if g.kind == 'code' else r'\mathbf' if g.bold else r'\mathrm'
            name = word in {'max', 'min', 'gcd', 'log', 'ln', 'sin', 'cos', 'tan', 'exp', 'lim', 'det', 'deg', 'arg', 'dim', 'sup', 'inf'}
            piece = '\\' + word if name and command == r'\mathrm' else r'\bmod' if word == 'mod' and command == r'\mathrm' \
                else command + '{' + word + '}'
            if i and g.x0 - run[i - 1].x1 > .16 * g.size and not name and word != 'mod':
                piece = r'\ ' + piece
            out.append(piece)
            i = j
            continue
        piece = letter_latex(g, reasons)
        if g.c == '\u0338' and i + 1 < len(run):
            following = run[i + 1].c
            negated = {'=': r'\ne', '∈': r'\notin', '|': r'\nmid', '≡': r'\not\equiv', '⊆': r'\not\subseteq', '⊂': r'\not\subset'}
            reasons.pop('Unknown math symbol \u0338', None)
            if following not in negated:
                reasons['Unknown negated symbol'] += 1
            out.append(negated.get(following, ''))
            i += 2
            continue
        gap = g.x0 - run[i - 1].x1 if i else 0
        if i and g.c.isdigit() and run[i - 1].c.isdigit() and gap > .1 * g.size:
            piece = r'\,' + piece
        elif i and gap > .6 * g.size and g.c not in spaced and run[i - 1].c not in spaced:
            piece = (r'\qquad ' if gap > 1.6 * g.size else r'\quad ') + piece
        if g.c in '−+' and g.latex is None and (not i or run[i - 1].latex is None and (
                run[i - 1].c in spaced or run[i - 1].c in '([{,;|⌊⌈⟨')):
            out.append('-' if g.c == '−' else '+')
            i += 1
            continue
        if g.c in spaced and g.latex is None:
            piece = (' ' if out else '') + piece + ' '
        elif g.c in ',;' and i + 1 < len(run) and run[i + 1].x0 - g.x1 > .08 * g.size:
            piece += ' '
        out.append(piece)
        i += 1
    return re.sub(r' {2,}', ' ', join_latex(out)).strip()


def scripted(glyphs, y, size, reasons, depth=0):
    """Turn glyphs around one baseline into (glyph, script LaTeX) atoms."""
    glyphs = sorted(glyphs, key=lambda g: (g.x0, abs(g.y - y)))
    atoms, scripts = [], []

    def flush():
        if not scripts:
            return
        up, down = [], []
        for g in scripts:
            largest = max(s.size for s in scripts)
            if g.size < .86 * largest and (up or down):
                group = min((q for q in (up, down) if q), key=lambda q: (abs(q[-1].x1 - g.x0) > .8 * size, abs(q[-1].y - g.y)))
                group.append(g)
            else:
                (up if g.y < y else down).append(g)
        text = ''
        for group, sign in ((down, '_'), (up, '^')):
            if not group:
                continue
            main = max(g.size for g in group)
            base = Counter(round(g.y, 1) for g in group if g.size >= .9 * main).most_common(1)[0][0]
            if all(g.c == '′' for g in group):
                text += "'" * len(group)
                continue
            if depth > 2:
                reasons['Deeply nested script'] += 1
                text += sign + '{' + ''.join(letter_latex(g, reasons) for g in group) + '}'
                continue
            inner = math_latex(group, base, main, reasons, depth + 1)
            text += sign + '{' + inner + '}' if len(inner) != 1 else sign + inner
        if atoms:
            atoms[-1][1] += text
            if atoms[-1][0].c in '([{⌊⌈⟨' and atoms[-1][0].latex is None:
                reasons['Script on an opening bracket'] += 1
        else:
            atoms.append([Glyph('', scripts[0].x0, scripts[0].x0, y, size, '', 'math', latex='{}'), text, 0])
        atoms[-1][2] = max(atoms[-1][0].x1, max(g.x1 for g in scripts))
        scripts.clear()

    for g in glyphs:
        level = abs(g.y - y) < .1 * size and (g.size > .86 * size or g.latex is not None or g.kind == 'big')
        if not level and g.c in '−-·•∗*/|' and g.size > .86 * size and abs(g.y - y) < .3 * size:
            level = True
        if level:
            flush()
            atoms.append([g, '', g.x1])
        else:
            if g.size > .93 * size and g.latex is None:
                reasons['Full-size glyph off the baseline'] += 1
            scripts.append(g)
    flush()
    return [(g, script, end or g.x1) for g, script, end in atoms]


def math_latex(glyphs, y, size, reasons, depth=0):
    run = []
    for g, script, end in scripted(glyphs, y, size, reasons, depth):
        if script:
            base = g.latex if g.latex is not None else letter_latex(g, reasons)
            g = Glyph(g.c, g.x0, end, g.y, g.size, g.font, 'math', latex=base + script)
        run.append(g)
    return words_latex(run, reasons)


def collapse_structures(glyphs, rules, reasons):
    """Replace fractions, roots and operators with limits by single glyphs."""
    glyphs, used = list(glyphs), []
    for rule in sorted(rules, key=lambda r: r.width):
        if rule.width > 330:
            continue
        ry, height = (rule.y0 + rule.y1) / 2, None
        inside = [g for g in glyphs if g.mid > rule.x0 - .5 and g.mid < rule.x1 + .5]
        above = [g for g in inside if g.kind != 'big' and 0 < ry - g.y < 1.25 * g.size and g.y < ry]
        below = [g for g in inside if g.kind != 'big' and 0 < g.y - ry < 1.35 * g.size]
        roots = [g for g in glyphs if g.c == '√' and abs(g.x1 - rule.x0) < 2.5 and -2.5 < g.y - ry < 30]
        if roots:
            under = [g for g in glyphs if rule.x0 - .8 < g.mid < rule.x1 + .8 and ry < g.y < ry + 2.2 * g.size and g.c != '√']
            if not under:
                continue
            size = max(g.size for g in under)
            base = Counter(round(g.y, 1) for g in under if g.size > .9 * size).most_common(1)[0][0]
            node = Glyph('√', roots[0].x0, rule.x1, base, size, '', 'math',
                         latex=r'\sqrt{' + math_latex(under, base, size, reasons) + '}')
            glyphs = [g for g in glyphs if g not in under and g is not roots[0]] + [node]
            used.append(rule)
            continue
        if not above or not below:
            continue
        # An underlined word also has glyphs above it; a denominator starts close below.
        top = [g for g in above if ry - g.y < 1.0 * g.size]
        size_a, size_b = max(g.size for g in top or above), max(g.size for g in below)
        if not top or abs(size_a - size_b) > .2 * size_b or min(g.y - ry for g in below) > 1.25 * size_b:
            continue
        def spills(group):
            return any(g not in group and any(abs(g.y - o.y) < .6 and (0 <= g.x0 - o.x1 < .5 * o.size or 0 <= o.x0 - g.x1 < .5 * o.size)
                       for o in group) for g in glyphs)
        if spills(top) or spills(below):
            reasons['Line above or below a formula'] += 1
            continue
        spread = max(g.x1 for g in top + below) - min(g.x0 for g in top + below)
        if spread < .55 * rule.width or rule.width > 60 and all(g.kind == 'text' for g in top + below):
            continue
        parts = []
        for group, size in ((top, size_a), (below, size_b)):
            base = Counter(round(g.y, 1) for g in group if g.size > .9 * size).most_common(1)[0][0]
            parts.append(math_latex(group, base, size, reasons))
        beside = [g for g in glyphs if g not in top and g not in below and g.kind != 'big' and g.latex is None
                  and abs(g.y - ry - .25 * g.size) < .1 * g.size and min(abs(g.x0 - rule.x1), abs(g.x1 - rule.x0)) < 12]
        closest = min(beside, key=lambda g: min(abs(g.x0 - rule.x1), abs(g.x1 - rule.x0)), default=None)
        words = ''.join(g.c for g in top if g.kind == 'text' and g.latex is None and g.c.isalpha())
        if len(words) > 3 and words not in ('number', 'total'):
            reasons['Rule between words'] += 1
        nearby = [g.size for g in glyphs if abs(g.y - ry) < 1.1 * g.size and g not in top and g not in below
                  and (abs(g.x0 - rule.x1) < 25 or abs(g.x1 - rule.x0) < 25)]
        outer = max(nearby, default=size_a)
        around = [g.y for g in glyphs if g not in top and g not in below and 0 < g.y - ry < .45 * outer
                  and g.size > .86 * outer]
        base = min(around, key=lambda v: abs(v - ry - .25 * outer), default=ry + .25 * outer)
        if closest:
            outer, base = closest.size, closest.y
        node = Glyph('/', rule.x0, rule.x1, base, outer, '', 'math', latex=r'\frac{%s}{%s}' % tuple(parts))
        glyphs = [g for g in glyphs if g not in top and g not in below] + [node]
        used.append(rule)
    for op in [g for g in glyphs if g.kind == 'big' and g.c in '∑∏⋃⋂∫⨁⨂⋀⋁']:
        big = op.x1 - op.x0 > 1.2 * op.size
        base = op.y + (.95 if big else .75) * op.size
        lines = [g.y for g in glyphs if g.kind != 'big' and g.size > .86 * op.size and abs(g.y - base) < .4 * op.size
                 and (0 <= g.x0 - op.x1 < 40 or 0 <= op.x0 - g.x1 < 40)]
        base = min(lines, key=lambda v: abs(v - base), default=base)
        reach = 1.3 * op.size
        small = [g for g in glyphs if g is not op and g.size < .86 * op.size and op.x0 - reach < g.mid < op.x1 + reach]
        limits = []
        for low, high in ((base + .55 * op.size, base + 1.9 * op.size), (base - 2.4 * op.size, base - .95 * op.size)):
            near = [g for g in small if low < g.y < high]
            limits.append(near if near and abs((min(g.x0 for g in near) + max(g.x1 for g in near)) / 2 - op.mid) < 3 else [])
        latex = {'⨁': r'\bigoplus', '⨂': r'\bigotimes', '⋀': r'\bigwedge', '⋁': r'\bigvee'}.get(op.c) or SYMBOLS[op.c]
        for group, sign in zip(limits, '_^'):
            if group and big:
                size = max(g.size for g in group)
                y = Counter(round(g.y, 1) for g in group if g.size > .9 * size).most_common(1)[0][0]
                latex += sign + '{' + math_latex(group, y, size, reasons) + '}'
                glyphs = [g for g in glyphs if g not in group]
        glyphs = [g for g in glyphs if g is not op] + [Glyph(op.c, op.x0, op.x1, base, op.size, '', 'math', latex=latex)]
    return glyphs, used


# --- lines --------------------------------------------------------------------------------------

def segments(glyphs, gap):
    out = []
    for g in sorted(glyphs, key=lambda g: g.x0):
        if out and g.x0 - out[-1][-1].x1 < gap:
            out[-1].append(g)
        else:
            out.append([g])
    return out


def build_lines(glyphs, page, reasons):
    """Group glyphs by baseline and attach scripts to the line they belong to."""
    glyphs = [g for g in glyphs if g.kind != 'rotated']
    level = {}
    for g in glyphs:
        if g.kind == 'big':
            continue
        key = next((k for k in (round(g.y * 2) + d for d in (0, -1, 1)) if k in level), round(g.y * 2))
        level.setdefault(key, []).append(g)
    lines = []
    for key in sorted(level, key=lambda k: -max(g.size for g in level[k] if g.latex is None or len(level[k]) == 1)
                      if any(g.latex is None for g in level[k]) or len(level[k]) == 1 else -level[k][0].size):
        for part in segments(level[key], 14):
            size = max(g.size for g in part)
            y = Counter(round(g.y, 2) for g in part if g.size > .9 * size).most_common(1)[0][0]
            hosts = []
            for line in lines:
                off = abs(line.y - y)
                if off < .72 * line.size and (size < .9 * line.size or off < .32 * line.size and len(part) <= 2) and off > .02:
                    near = min((max(part[0].x0 - g.x1, g.x0 - part[-1].x1) for g in line.glyphs))
                    if near < .9 * line.size:
                        hosts.append((off / line.size + max(near, 0) / line.size, line))
            if hosts:
                min(hosts, key=lambda h: h[0])[1].glyphs.extend(part)
                continue
            same = [line for line in lines if abs(line.y - y) < .3 and (abs(line.size - size) < .25 * line.size)]
            if same:
                same[0].glyphs.extend(part)
                same[0].size = max(same[0].size, size)
            else:
                lines.append(Line(part, y, size, page))
    for g in glyphs:
        if g.kind == 'big':
            near = [l for l in lines if g.y - .2 * g.size < l.y < g.y + 2.2 * g.size and l.x0 - 30 < g.x0 < l.x1 + 30]
            if not near:
                reasons['Large delimiter without a line'] += 1
                continue
            line = min(near, key=lambda l: abs(l.y - g.y - .85 * g.size))
            line.glyphs.append(Glyph(g.c, g.x0, g.x1, line.y, line.size, g.font, 'big'))
    return sorted(lines, key=lambda l: (l.y, l.x0))


# --- inline Markdown ----------------------------------------------------------------------------

def is_math(g, script, words):
    if g.kind in ('mathit', 'symbol', 'big', 'math') or script:
        return True
    if g.c in GREEK or g.c in SYMBOLS and g.c not in "{}%#&$_|–'…" and not g.c.isascii():
        return True
    return False


def separate(atoms, j, space):
    """A space without an operator beside it is a space between two formulas."""
    a, b = atoms[j - 1][0], atoms[j][0]
    if not space[j] or a.thin or b.thin:
        return False
    if a.c == '.' and a.latex is None and b.c != '.' and b.x0 - a.x1 > .22 * a.size and j > 1 and atoms[j - 2][0].c != '.':
        return True                      # the end of a sentence
    operator = lambda g: g.c in RELATIONS or g.latex is None and g.c in ',;:.…⋯!' or g.kind == 'big' or g.latex is None and g.c in SYMBOLS \
        and g.c not in "⌋⌉⟩}′|{⌊⌈⟨ℓ∞∅" or g.c in '∑∏∫⋃⋂'
    return not operator(a) and not operator(b)


def inline(line, reasons, state):
    """Return Markdown for one line and record its words."""
    atoms = scripted(line.glyphs, line.y, line.size, reasons)
    # Accents drawn as separate glyphs.
    merged = []
    for atom in atoms:
        g, script, end = atom
        if merged and g.latex is None and merged[-1][0].latex is None:
            last = merged[-1][0]
            pair = (last, g) if last.c in ACCENTS else (g, last) if g.c in ACCENTS else None
            if pair and min(last.x1, g.x1) - max(last.x0, g.x0) > .35 * min(last.x1 - last.x0, g.x1 - g.x0):
                letter = {'ı': 'i', 'ȷ': 'j'}.get(pair[1].c, pair[1].c)
                combined = unicodedata.normalize('NFC', letter + ACCENTS[pair[0].c])
                if len(combined) == 1 and pair[1].kind != 'mathit':
                    last.c, last.x0, last.x1 = combined, min(last.x0, g.x0), max(last.x1, g.x1)
                    merged[-1] = (last, script, max(end, merged[-1][2]))
                else:
                    reasons['Accent over a math letter'] += 1
                continue
        merged.append(atom)
    atoms = merged
    n = len(atoms)
    joined = []
    for atom in atoms:                   # symbols that TeX builds by printing two glyphs on each other
        g, last = atom[0], joined[-1] if joined else None
        if last and not last[1] and last[0].latex is None and g.latex is None and g.x0 < last[0].x1 - .5:
            if last[0].c == '∈' and g.c == '/':
                last[0].latex, last[0].x1 = r'\notin', max(last[0].x1, g.x1)
                joined[-1] = (last[0], atom[1], max(last[2], atom[2]))
                continue
            if last[0].c == '−' and g.c in '−→':
                if g.c == '→':
                    last[0].c, last[0].latex = '→', r'\longrightarrow'
                last[0].x1 = g.x1
                joined[-1] = (last[0], atom[1], max(last[2], atom[2]))
                continue
        joined.append(atom)
    atoms = joined
    n = len(atoms)
    for (a, script, _), (b, _, _) in zip(atoms, atoms[1:]):
        if a.kind == b.kind == 'text' and b.c in '.,' or PIECE in (a.c, b.c):
            continue                     # kerning
        if a.c != '\u0338' and '\u0338' != b.c and min(a.x1, b.x1) - max(a.x0, b.x0) > .5 * min(a.x1 - a.x0, b.x1 - b.x0) > .3:
            reasons['Overlapping glyphs'] += 1
    gaps = [0] + [atoms[i][0].x0 - atoms[i - 1][2] for i in range(1, n)]
    space = [False] + [gaps[i] > .155 * line.size for i in range(1, n)]
    for i in range(1, n):        # a thin space groups the digits of a long number
        a, b = atoms[i - 1], atoms[i]
        if a[0].c.isdigit() and b[0].c.isdigit() and not a[1] and .1 * line.size < gaps[i] < .205 * line.size:
            space[i] = False
            b[0].thin = True
    # A lone italic letter is a variable when the document has no separate math font.
    math = []
    for i, (g, script, _) in enumerate(atoms):
        value = is_math(g, script, None)
        if not value and g.italic and g.kind == 'text' and g.c.isalpha() and g.c.isascii():
            left = i == 0 or space[i] or not atoms[i - 1][0].c.isalpha()
            right = i == n - 1 or space[i + 1] or not atoms[i + 1][0].c.isalpha()
            close = [atoms[j][0] for j in range(max(0, i - 4), min(n, i + 5)) if j != i]
            if left and right and not all(o.italic for o in close if o.c.isalpha()):
                value = True
        math.append(value)
    for i in range(n):
        if atoms[i][0].thin:
            a, b = i - 1, i
            while a and atoms[a - 1][0].c.isdigit() and not space[a]:
                a -= 1
            while b + 1 < n and atoms[b + 1][0].c.isdigit() and not space[b + 1]:
                b += 1
            math[a:b + 1] = [True] * (b + 1 - a)
    for i in range(n):
        g = atoms[i][0]
        if math[i] and g.c in '•∙▶■' and g.latex is None:
            math[i] = False
    # Roman digits, brackets and operators join math when a formula surrounds them.
    glue = lambda i: atoms[i][0].latex is None and atoms[i][0].kind == 'text' and (
        atoms[i][0].c.isdigit() or atoms[i][0].c in "()[]+=/|!<>'%:;,.")
    changed = True
    while changed:
        changed = False
        i = 0
        while i < n:
            if math[i] or not glue(i):
                i += 1
                continue
            j = i
            while j < n and not math[j] and glue(j):
                j += 1
            left, right = i > 0 and math[i - 1], j < n and math[j]
            run = [atoms[k][0].c for k in range(i, j)]
            wide = any(space[k + 1] for k in range(i, j) if k + 1 < n and atoms[k][0].c in ',.;:')
            if left and right and not wide and not (len(run) == 1 and run[0] in ',.;:' and space[j]):
                math[i:j] = [True] * (j - i)
                changed = True
            else:
                if left:
                    k = i
                    symbol = atoms[i - 1][0].c in RELATIONS or atoms[i - 1][0].c in ',;⌊⌈⟨{(['
                    while k < j and (atoms[k][0].c.isdigit() or atoms[k][0].c in '+=/!<>' or atoms[k][0].c in '.,' and k + 1 < j
                                     and atoms[k + 1][0].c.isdigit() and not space[k + 1] or atoms[k][0].c in '([' and not space[k]
                                     and k + 1 < j) and (symbol or not space[k] or atoms[k][0].c in '+=/<>'):
                        math[k] = changed = True
                        symbol = symbol or atoms[k][0].c in '+-=/<>'
                        k += 1
                if right:
                    k = j - 1
                    symbol = atoms[j][0].c in RELATIONS or atoms[j][0].c in ',…'
                    while k >= i and not math[k] and (atoms[k][0].c.isdigit() or atoms[k][0].c in '+=/<>|' or atoms[k][0].c in '.,'
                            and k > i and atoms[k - 1][0].c.isdigit() and not space[k + 1]) and (
                            symbol or not space[k + 1] or atoms[k][0].c in '+=/<>'):
                        math[k] = changed = True
                        symbol = symbol or atoms[k][0].c in '+-=/<>'
                        k -= 1
            i = j
    # Balance brackets at the ends of each formula.
    i = 0
    while i < n:
        if not math[i]:
            i += 1
            continue
        j = i
        while j < n and math[j]:
            j += 1
        text = [atoms[k][0].c if atoms[k][0].latex is None or atoms[k][0].kind == 'math' and atoms[k][0].c in '()[]' else '' for k in range(i, j)]
        depth = 0
        opened = []
        closers = []
        for k, c in enumerate(text):
            if c in ('(', '['):
                opened.append(i + k)
            elif c in (')', ']'):
                opened.pop() if opened else closers.append(i + k)
        if opened and j < n and atoms[j][0].c in ')]' and not atoms[j][1]:
            math[j] = True
            j += 1
        elif opened and opened[-1] == j - 1 and not atoms[j - 1][1]:
            math[j - 1] = False
        elif closers and i and atoms[i - 1][0].c in '([':
            math[i - 1] = True
        elif closers and closers[0] == i:
            math[i] = False
        elif closers and closers[-1] == j - 1 and not atoms[j - 1][1] and atoms[j - 1][0].kind == 'text':
            math[j - 1] = False
        i = max(j, i + 1)
    out, i = [], 0
    while i < n:
        j = i
        if math[i]:
            while j < n and math[j] and not (j > i and (gaps[j] > 1.9 * line.size or separate(atoms, j, space))):
                j += 1
            run = [Glyph(g.c, g.x0, end, g.y, g.size, g.font, 'math',
                         latex=(g.latex if g.latex is not None else letter_latex(g, reasons)) + script) if script else g
                   for g, script, end in atoms[i:j]]
            tail = ''
            while len(run) > 1 and run[-1].c in ',.;:' and run[-1].latex is None:
                tail = run.pop().c + tail
            if len(run) == 1 and run[0].latex is None and run[0].c in ',.;:':
                out.append((space[i], run[0].c + tail, 'text'))
            else:
                latex = words_latex(run, reasons)
                if latex.count('{') - latex.count(r'\{') != latex.count('}') - latex.count(r'\}'):
                    reasons['Unbalanced formula'] += 1
                out.append((space[i], '$' + latex + '$', 'math'))
                if tail:
                    out.append((False, tail, 'text'))
        else:
            style = lambda k: ('code' if atoms[k][0].kind == 'code' else '') or \
                ('bold ' if atoms[k][0].bold else '') + ('italic' if atoms[k][0].italic else '')
            look = style(i)
            while j < n and not math[j] and style(j) == look and (j == i or not space[j]):
                j += 1
            word = ''.join(atoms[k][0].c for k in range(i, j))
            for c in word:
                if ord(c) in (0xfffd, 0xffff) or ord(c) >= 0xe000 or unicodedata.category(c) in ('Cc', 'Cn'):
                    reasons['Unreadable character'] += 1
                elif c in ACCENTS and c != '`' and look != 'code':
                    reasons['Separate accent'] += 1
            if any(atoms[k][0].kind == 'big' for k in range(i, j)):
                reasons['Large symbol in text'] += 1
            out.append((space[i], word, look or 'text'))
        i = j
    return out


ESCAPE = re.compile(r'([\\*_`<>\[\]#$|~])')


def escape(text):
    return ESCAPE.sub(r'\\\1', text)


def render(tokens):
    """Join inline tokens, merging neighbours that share a style."""
    out, i = '', 0
    while i < len(tokens):
        gap, text, style = tokens[i]
        j = i + 1
        if style not in ('text', 'math'):
            while j < len(tokens) and tokens[j][2] == style:
                text += (' ' if tokens[j][0] else '') + tokens[j][1]
                j += 1
        if style == 'math':
            piece = text
        elif style == 'text':
            piece = escape(text)
        elif style == 'code':
            fence = '``' if '`' in text else '`'
            piece = fence + text + fence
        else:
            mark = {'bold ': '**', 'italic': '*', 'bold italic': '***'}[style]
            lead, core, trail = re.fullmatch(r'([^\w(“‘"]*)(.*?)([,.;:]*)', text, re.S).groups()
            piece = escape(lead) + (mark + escape(core) + mark if core else '') + escape(trail)
        previous = out[-1:]
        if gap and out:
            out += ' '
        elif out and style == 'math' and previous == '$':
            out += ' '
        out += piece
        i = j
    return out


# --- samples and tables -------------------------------------------------------------------------

def code_lines(glyphs, left=None):
    """Rebuild monospaced text from its character grid, keeping inner spaces."""
    if not glyphs:
        return []
    size = Counter(round(g.size, 1) for g in glyphs).most_common(1)[0][0]
    rows = {}
    for g in glyphs:
        key = next((k for k in rows if abs(k - g.y) < .3 * size), g.y)
        rows.setdefault(key, []).append(g)
    widths = Counter(round(g.x1 - g.x0, 2) for g in glyphs if g.kind == 'code')
    pitch = widths.most_common(1)[0][0] if widths else None
    left = min(g.x0 for g in glyphs) if left is None else left
    keys = sorted(rows)
    steps = [b - a for a, b in zip(keys, keys[1:])]
    step = min(steps, default=0)
    out = []
    for n, key in enumerate(keys):
        if n and step and (extra := round((key - keys[n - 1]) / step) - 1) > 0 and step > .9 * size:
            out += [''] * extra
        text, last = '', left
        for g in sorted(rows[key], key=lambda g: g.x0):
            gap = g.x0 - last
            if pitch:
                text += ' ' * max(0, round(gap / pitch))
            elif text and gap > .16 * g.size:
                text += ' '
            text += {'’': "'", '‘': '`', '−': '-', '´': "'", '\u0338': '/'}.get(g.c, g.c)
            last = g.x1
        out.append(text.rstrip())
    return out


def fenced(lines):
    body = '\n'.join(lines)
    fence = '```'
    while fence in body:
        fence += '`'
    return f'{fence}text\n{body}\n{fence}'


INPUT = re.compile(r'^(standard input|input|sample input|example input|stdin|[\w.-]+\.in|input\.txt)\b.*$', re.I)
OUTPUT = re.compile(r'^(standard output|output|sample output|example output|output for.*|stdout|[\w.-]+\.out|output\.txt)\b.*$', re.I)


def table_cells(box, h, v, glyphs):
    xs, ys = distinct([r.x0 for r in v] + [box.x0, box.x1]), distinct([r.y0 for r in h] + [box.y0, box.y1])
    cells = [[[] for _ in xs[1:]] for _ in ys[1:]]
    for g in glyphs:
        row = next((i for i in range(len(ys) - 1) if ys[i] <= g.y - .25 * g.size < ys[i + 1]), None)
        col = next((i for i in range(len(xs) - 1) if xs[i] - .5 <= g.mid < xs[i + 1] + .5), None)
        if row is None or col is None:
            return None, xs, ys
        cells[row][col].append(g)
    return cells, xs, ys


def plain(glyphs):
    return ' '.join(l.text for l in build_lines(glyphs, 0, Counter())).strip()


# --- document -----------------------------------------------------------------------------------

@dataclass
class Item:
    kind: str                    # line, figure, samples, table
    page: int
    y0: float
    y1: float
    data: object


LABEL = re.compile(r'(sample|example|input|output|note|explanation|constraints?|limits?|scoring|subtask|interaction)', re.I)


def header_footer(pages, reasons):
    """Return the vertical range of each page that holds the document body."""
    ranges = []
    tops, bottoms = Counter(), Counter()
    info = []
    for page, glyphs, horizontal, _, _ in pages:
        lines = build_lines(glyphs, page.number, Counter())
        info.append(lines)
        height = page.rect.height
        for l in lines:
            key = (round(l.y), re.sub(r'\d+', '#', l.text))
            if l.y < .16 * height:
                tops[key] += 1
            if l.y > .84 * height:
                bottoms[key] += 1
    for number, ((page, glyphs, horizontal, art, vertical), lines) in enumerate(zip(pages, info)):
        art = max((a.y1 for a in art if a.y1 < .97 * page.rect.height), default=0)
        height, width = page.rect.height, page.rect.width
        low, high = 0, height
        heads = [r for r in horizontal if r.width > .55 * width and r.y0 < .16 * height and any(l.y < r.y0 for l in lines)
                 and not any(abs(v.x0 - x) < 2.5 and v.y0 - 2 < r.y0 < v.y1 + 2 for v in vertical for x in (r.x0, r.x1))]
        if heads:
            low = min(r.y0 for r in heads)
        for r in horizontal:
            if r.width > .55 * width and r.y0 > .84 * height:
                below = [l for l in lines if l.y > r.y0]
                if len(below) <= 2:
                    high = min(high, r.y0)
        last = max(lines, key=lambda l: l.y, default=None)
        if last and re.fullmatch(r'page\s*\d+\s*(of|/)\s*\d+', last.text.strip(), re.I) and last.y > art:
            high = min(high, last.y - .9 * last.size)
        elif last and re.fullmatch(r'[-–—\s]*\d{1,3}[-–—\s]*', last.text) and last.y > art + 8 \
                and all(g.kind == 'text' for g in last.glyphs):
            before = max((l.y for l in lines if l is not last), default=0)
            if last.y - before > 1.75 * last.size:
                high = min(high, last.y - .9 * last.size)
        for l in lines:
            if LABEL.match(l.text.strip()):
                continue
            key = (round(l.y), re.sub(r'\d+', '#', l.text))
            if l.y > .84 * height and l.y >= max(o.y for o in lines) - 1 and l.y > art + 8 and (re.fullmatch(r'(page\s*)?[-–—\s]*\d+([\s/]*(of)?\s*\d+)?[-–—\s]*', l.text.strip(), re.I)
                                       or len(pages) > 1 and bottoms[key] > 1):
                high = min(high, l.y - l.size * .9)
            if l.y < .16 * height and tops[key] > 1:
                low = max(low, l.y + .3 * l.size)
        body = [l for l in lines if low < l.y < high]
        sizes = Counter(round(l.size, 1) for l in body for _ in l.glyphs).most_common(1)
        if len(body) > 4 and sizes:
            size = sizes[0][0]
            foot, above = body[-1], body[-2]
            if foot.y > .86 * height and foot.y - above.y > 2.2 * size and foot.y > art + 8 and len(foot.glyphs) < 110 and not foot.text.rstrip().endswith(('.', ':', ';')) and (
                    len(segments(foot.glyphs, 2.2 * foot.size)) > 1 or re.search(r'\bproblem\b|\d\s*$|page', foot.text, re.I)):
                high = min(high, foot.y - .9 * foot.size)
            first, below = body[0], body[1]
            if not LABEL.match(first.text.strip()) and first.y < .12 * height and below.y - first.y > 1.35 * size and first.size <= 1.05 * size and below.size >= first.size and (
                    len(segments(first.glyphs, 2.2 * first.size)) > 1):
                low = max(low, first.y + .3 * first.size)
        if not number:
            shown = [l for l in lines if low < l.y < .4 * height]
            big = max((l.size for l in shown), default=0)
            title = next((l for l in shown if l.size > .97 * big and big > 1.25 * (sizes[0][0] if sizes else big)), None)
            above = [l for l in shown if title and l.y < title.y - .5 * title.size]
            if above and len(above) <= 6 and title.y < .3 * height and all(l.size < .9 * big for l in above) and not any(
                    re.search(r'problem|task|time|limit|memory', l.text, re.I) for l in above):
                low = max(low, max(l.y + .3 * l.size for l in above))
        ranges.append((low, high))
    return ranges


def figure_boxes(page, art, glyphs, body, reasons):
    """Join artwork and pictures into figure regions."""
    boxes = [fitz.Rect(a) for a in art]
    for image in page.get_image_info():
        box = fitz.Rect(image['bbox']) & page.rect
        if box.width >= 1.6 and box.height >= 1.6:
            boxes.append(box)
    changed = True
    while changed:
        changed = False
        out = []
        for box in boxes:
            for n, other in enumerate(out):
                if fitz.Rect(other.x0 - 24, other.y0 - 16, other.x1 + 24, other.y1 + 16).intersects(
                        fitz.Rect(box.x0 - .1, box.y0 - .1, box.x1 + .1, box.y1 + .1)):
                    out[n] = other | box
                    changed = True
                    break
            else:
                out.append(fitz.Rect(box))
        boxes = out
    return boxes


def join_panels(boxes, glyphs):
    """Join drawings that stand side by side with no text column between them."""
    boxes, changed = [fitz.Rect(b) for b in boxes], True
    while changed:
        changed = False
        for i, a in enumerate(boxes):
            for j, b in enumerate(boxes[:i]):
                shared = min(a.y1, b.y1) - max(a.y0, b.y0)
                if shared < .5 * min(a.height, b.height) or max(a.height, b.height) < 15:
                    continue
                left, right = sorted((a, b), key=lambda r: r.x0)
                between = [g for g in glyphs if left.x1 < g.mid < right.x0 and max(a.y0, b.y0) < g.y < min(a.y1, b.y1)]
                if len(between) < 40:
                    boxes[j] = a | b
                    del boxes[i]
                    changed = True
                    break
            if changed:
                break
    return boxes


def banner(box, page, lines, pages):
    """Recognise the logo strip above the title."""
    height = page.rect.height
    if box.y0 > .1 * height or box.y1 > .2 * height:
        return False
    above = [l for l in lines if l.y < box.y0]
    return not above


def side_text(box, glyphs, area, body):
    """Separate the caption of a figure that text flows around from that text."""
    rows = {}
    for g in glyphs:
        rows.setdefault(round(g.y / 2), []).append(g)
    level = [g for g in glyphs if box.y0 < g.y < box.y1 and g.kind != 'rotated']
    right = sum(g.x1 <= box.x0 + 2 for g in level)
    left = sum(g.x0 >= box.x1 - 2 for g in level)
    if max(right, left) < 25 or box.width > .7 * area.width:
        return None, glyphs
    on_right = right >= left
    edge = box.x0 - 3 if on_right else box.x1 + 3
    lines = build_lines(glyphs, 0, Counter())
    # The paragraph beside the figure may reach a little further than its artwork.
    limit = max((g.x1 for g in level if g.x1 <= box.x0 + 2), default=edge) if on_right else min((g.x0 for g in level if g.x0 >= box.x1 - 2), default=edge)
    caption = []
    for direction in (1, -1):
        near = sorted((l for l in lines if (l.y >= box.y1 - 2 if direction > 0 else l.y <= box.y0 + 2)), key=lambda l: direction * l.y)
        last = box.y1 if direction > 0 else box.y0
        for line in near:
            if abs(line.y - last) > 2.2 * body:
                break
            other = [g for g in line.glyphs if (g.mid > limit + 1 if on_right else g.mid < limit - 1)]
            if not other:
                if len(line.glyphs) > 3 and caption:
                    continue
                continue
            mine = [g for g in line.glyphs if g not in other]
            hole = (min(g.x0 for g in other) - max(g.x1 for g in mine) if on_right else min(g.x0 for g in mine) - max(g.x1 for g in other)) if mine else 99
            if hole < 5 or mine and hole < .5 * line.size:
                break
            caption += other
            last = line.y
    ids = {id(g) for g in caption}
    return caption, [g for g in glyphs if id(g) not in ids]


def convert(source, vocabulary=None, title=None):
    """Convert an open document and explain anything that needs review."""
    result = Result()
    reasons = result.reasons
    pages, names = [], GlyphNames(source)
    for page in source:
        if page.rotation:
            reasons['Rotated page'] += 1
        pages.append((page, page_glyphs(page, reasons, names), page_marks(page)))
    every = [g for _, glyphs, _ in pages for g in glyphs]
    if len(every) < 80:
        reasons['No usable text layer'] += 1
        return result
    if any(re.match(r'(Type3|T3|F\d*$|CairoFont)', g.font) for g in every):
        reasons['Font without character names'] += 1
    if not any(FONT['mathit'].match(g.font) or re.match(r'(CM|SF[A-Z]{2}|LMRoman|Nimbus|URWPall|TeX|PLRoman|rtx|txsy)', g.font) for g in every):
        reasons['Not a LaTeX PDF'] += 1
    body = Counter(round(g.size, 1) for g in every if g.kind == 'text').most_common(1)
    body = body[0][0] if body else 10
    ranges = header_footer([(p, g, merge_rules(m[0], 'h'), m[2], merge_rules(m[1], 'v')) for p, g, m in pages], reasons)
    items = []
    for (page, glyphs, (horizontal, vertical, art)), (low, high) in zip(pages, ranges):
        horizontal, vertical = merge_rules(horizontal, 'h'), merge_rules(vertical, 'v')
        outside = [g for g in glyphs if not low < g.y - .2 * g.size < high]
        if outside:
            result.dropped += [(page.number, l.text) for l in build_lines(outside, page.number, Counter())]
        glyphs = [g for g in glyphs if low < g.y - .2 * g.size < high]
        horizontal = [r for r in horizontal if low + 1 < r.y0 < high - 1]
        vertical = [r for r in vertical if r.y1 > low + 1 and r.y0 < high - 1]
        boxes = figure_boxes(page, [a for a in art if a.y1 > low and a.y0 < high], glyphs, body, reasons)
        if low:
            boxes = [b for b in boxes if b.y1 > low + 4]
        rulegrids, loose_h, loose_v = [], list(horizontal), list(vertical)
        for box, h, v in grids(horizontal, vertical):
            inner = [g for g in glyphs if box.contains(fitz.Point(g.mid, g.y - .25 * g.size))]
            touching = [b for b in boxes if b.intersects(box)]
            if inner and not touching:
                cells, xs, ys = table_cells(box, h, v, inner)
                if cells and sum(bool(c) for row in cells for c in row) * 2 >= sum(len(row) for row in cells) or \
                        cells and len(cells[0]) <= 3 and len(cells) <= 40:
                    rulegrids.append((box, cells, xs, ys))
                    glyphs = [g for g in glyphs if g not in inner]
                    loose_h = [r for r in loose_h if r not in h]
                    loose_v = [r for r in loose_v if r not in v]
                    continue
            boxes.append(fitz.Rect(box))
            loose_h = [r for r in loose_h if r not in h]
            loose_v = [r for r in loose_v if r not in v]
        glyphs, used = collapse_structures(glyphs, loose_h, reasons)
        loose_h = [r for r in loose_h if r not in used]
        for r in loose_v:
            boxes.append(fitz.Rect(r))
        for r in sorted(loose_h, key=lambda r: min((abs(r.y0 - b.y0) for b in boxes), default=0)):
            near = [b for b in boxes if fitz.Rect(b.x0 - 16, b.y0 - 16, b.x1 + 16, b.y1 + 16).intersects(
                fitz.Rect(r.x0, r.y0 - .1, r.x1, r.y1 + .1))]
            if near:
                boxes[boxes.index(near[0])] = near[0] | r
            elif r.width < .5 * page.rect.width and any(0 < r.y0 - g.y < 3.2 and r.x0 - 1 < g.mid < r.x1 + 1 for g in glyphs):
                reasons['Underlined text'] += 1
            elif r.width < .3 * page.rect.width and r.y0 > .6 * page.rect.height and r.x0 < .25 * page.rect.width:
                reasons['Footnote'] += 1
        boxes = figure_boxes(page_stub(page), boxes, glyphs, body, reasons)
        around = build_lines(glyphs, page.number, Counter()) if boxes else []
        # Borders and separators are not artwork.
        boxes = [b for b in boxes if min(b.width, b.height) > 3 or max(b.width, b.height) < 60]
        boxes = [b for b in join_panels(boxes, glyphs) if not banner(b, page, around, pages)]
        for box in boxes:
            for l in [l for l in around if box.x0 - 30 < (l.x0 + l.x1) / 2 < box.x1 + 30 and box.y0 - 1.6 * l.size < l.y < box.y1 + 2 * l.size]:
                if len(re.findall(r'[A-Za-z]{3,}', l.text)) < 1 and l.x1 - l.x0 < box.width + 40 and box.width > 30 and box.height > 20:
                    box = box | fitz.Rect(l.x0, l.y - .7 * l.size, l.x1, l.y + .2 * l.size)
                elif not (box.y0 - 6 < l.y - .3 * l.size < box.y1 + 6) and len(l.text) < 25 and not re.match(
                        r'(fig|image|picture|illus|sample|input|output|note|example|expl|constraint|problem|task)', l.text, re.I) \
                        and l.size < 1.1 * body and not l.text.rstrip().endswith(('.', ':')):
                    reasons['Text beside a figure'] += 1
            joined_caption = False
            for l in around:         # a label or a pair of captions belongs to the artwork as a whole
                for run in segments(l.glyphs, .6 * l.size):
                    hit = any(box.x0 - 2 < g.mid < box.x1 + 2 and box.y0 - 2 < g.y - .3 * g.size < box.y1 + 2 for g in run)
                    if hit and run[-1].x1 - run[0].x0 < 160:
                        box = box | fitz.Rect(run[0].x0, l.y - .7 * l.size, run[-1].x1, l.y + .2 * l.size)
                if box.y1 - 2 < l.y < box.y1 + 2.4 * l.size and len(segments(l.glyphs, 2.2 * l.size)) > 1 and box.width > 150 \
                        and box.x0 - 40 < l.x0 and l.x1 < box.x1 + 40 and not label_pair(l):
                    box = box | fitz.Rect(l.x0, l.y - .7 * l.size, l.x1, l.y + .25 * l.size)
                    joined_caption = True
            level = [g for g in glyphs if box.y0 - 1 < g.y < box.y1 + 3 and not box.x0 - 2 < g.mid < box.x1 + 2]
            if box.height < 2.2 * body and len(level) > 6 or box.width < 12 or box.height < 12:
                reasons['Small artwork in the text'] += 1
            inside = [g for g in glyphs if box.x0 - 6 < g.mid < box.x1 + 6 and box.y0 - 6 < g.y - .3 * g.size < box.y1 + 6]
            if box.width < 12 and box.height < 12 and not inside:
                reasons['Small unexplained mark'] += 1
                continue
            text = plain(inside)
            prose = [w for w in re.findall(r'[A-Za-z]{3,}', text)]
            if len(prose) > 14:
                reasons['Artwork overlaps text'] += 1
            taken = {id(g) for g in inside}
            glyphs = [g for g in glyphs if id(g) not in taken]
            if any(abs(g.y - o.y) < .3 and min(abs(g.x0 - o.x1), abs(o.x0 - g.x1)) < .45 * g.size
                   for g in glyphs if box.y0 - 8 < g.y < box.y1 + 12 for o in inside):
                reasons['Figure cuts through text'] += 1
            under = [l for l in build_lines(glyphs, page.number, Counter()) if box.y1 < l.y < box.y1 + 1.6 * l.size]
            if joined_caption and any(l.text[:1].islower() or len(segments(l.glyphs, 2.2 * l.size)) > 1 for l in under):
                reasons['Figure cuts through text'] += 1
            result.in_figures += inside
            for g in inside:
                box |= fitz.Rect(g.x0, g.y - .8 * g.size, g.x1, g.y + .25 * g.size)
            beside, glyphs = side_text(box, glyphs, page.rect, body)
            items.append(Item('figure', page.number, box.y0, box.y1, (box, beside is not None, beside or [])))
        for box, cells, xs, ys in rulegrids:
            items.append(Item('table', page.number, box.y0, box.y1, (cells, xs, ys, page.number)))
        rotated = [g for g in glyphs if g.kind == 'rotated']
        if rotated:
            reasons['Rotated text outside a figure'] += 1
        for line in build_lines(glyphs, page.number, reasons):
            items.append(Item('line', page.number, line.y - .8 * line.size, line.y + .25 * line.size, line))
    items.sort(key=lambda i: (i.page, i.y0 if i.kind != 'line' else i.data.y - .7 * i.data.size))
    write_blocks(items, result, body, vocabulary, pages)
    account(every, result)
    check_shape(result)
    return result


def check_shape(result):
    """Queue output that shows a layout this converter read in the wrong order."""
    for number, text in result.dropped:
        if LABEL.match(text) and not re.search(r'\bpage\b', text, re.I):
            result.reasons['Header looks like content'] += 1
    for block in result.blocks:
        if re.search(r'[a-z]\*\*[a-z]{1,2}\*\*\s?[a-z]', block):
            result.reasons['Bold inside a word'] += 1
        if block.startswith('```'):
            if re.search(r'\S {8,}\S', block):
                result.reasons['Wide gap in a code block'] += 1
            continue
        formulas = ''.join(re.findall(r'(?<![\\`])\$((?:\\.|[^$\\])+)\$', block))
        if formulas.count(r'\{') != formulas.count(r'\}'):
            result.reasons['Brace without its pair'] += 1


NAMED_WORDS = re.compile(r'\\(max|min|gcd|log|ln|sin|cos|tan|exp|lim|det|deg|arg|dim|sup|inf)(?![A-Za-z])')


def account(every, result):
    """Check that each letter and digit of the PDF is written once, or knowingly left out."""
    def count(texts):
        return Counter(c for t in texts for c in t if c.isascii() and c.isalnum())
    written = re.sub(r'!\[Figure \d+\]\(figure:\d+\)', '', result.markdown)
    written = re.sub(r'(?m)^(`{3,})text$', r'\1', written)
    prose = re.split(r'((?<![\\`$])\$\$?(?:\\.|[^$\\])+\$\$?)', written)
    for i in range(1, len(prose), 2):
        t = NAMED_WORDS.sub(r'\1', prose[i].replace(r'\bmod', 'mod'))
        prose[i] = re.sub(r'\\[A-Za-z]+', '', t)
    if re.search(r'(?m)^(\d+)\. ', written):
        pass
    source = count(g.c for g in every if g.kind != 'rotated')
    target = count(prose) + count(t for _, t in result.dropped) + count(g.c for g in result.in_figures) \
        + count(a for a, _ in result.labels)
    target.subtract(count(b for _, b in result.labels))
    lost, extra = source - target, target - source
    # Letters such as "é" and script capitals are rewritten, not lost.
    if sum(lost.values()) or sum(extra.values()):
        result.reasons['Text lost or repeated'] += sum(lost.values()) + sum(extra.values())


class page_stub:
    """Figure merging without rereading the page's pictures."""
    def __init__(self, page):
        self.rect = page.rect

    def get_image_info(self):
        return []


def write_blocks(items, result, body, vocabulary, pages):
    reasons, blocks = result.reasons, result.blocks
    lines = [i.data for i in items if i.kind == 'line']
    if not lines:
        reasons['No text lines'] += 1
        return
    wide = [l for l in lines if abs(l.size - body) < .12 * body]
    lefts = Counter(round(l.x0) for l in wide)
    # Short paragraphs can start with an indent more often than they reach the margin.
    left = min(k for k, v in lefts.items() if v >= max(2, .3 * max(lefts.values())) or v == max(lefts.values())) \
        if wide else min(l.x0 for l in lines)
    right = max((l.x1 for l in wide), default=max(l.x1 for l in lines))
    rights = Counter(round(l.x1) for l in wide)
    if rights and rights.most_common(1)[0][1] > 2:
        right = max(k for k, v in rights.items() if v > 2)
    leads = Counter(round((b.y - a.y) * 2) / 2 for a, b in zip(wide, wide[1:]) if a.page == b.page and 0 < b.y - a.y < 2.2 * body)
    lead = leads.most_common(1)[0][0] if leads else 1.2 * body
    paragraph, last = None, None        # paragraph: dict(tokens, prefix, x, kind)
    lists, waiting, item_x = [], [], 0

    def close():
        nonlocal paragraph
        if paragraph:
            text = render(paragraph['tokens'])
            if paragraph['kind'] == 'item':
                text = paragraph['prefix'] + text
                if blocks and paragraph.get('tight'):
                    blocks[-1] += '\n' + text
                    paragraph = None
                    blocks.extend(waiting)
                    waiting.clear()
                    return
            elif paragraph.get('hang'):
                text = paragraph['hang'] + text
            blocks.append(text)
        paragraph = None
        blocks.extend(waiting)
        waiting.clear()

    def extend(tokens):
        """Continue a paragraph on a new line, resolving end-of-line hyphens."""
        old = paragraph['tokens']
        gap, text, style = old[-1]
        first = tokens[0]
        if text.endswith('-') and style == first[2] and style != 'math' and len(text) > 1 and text[-2].isalpha() and first[1][:1].islower():
            stem = re.search(r"[A-Za-z]+-$", text).group()[:-1]
            rest = re.match(r"[A-Za-z]+", first[1]).group()
            joined, hyphen = (stem + rest).lower(), (stem + '-' + rest).lower()
            vocab = vocabulary or {}
            if vocab.get(joined, 0) > vocab.get(hyphen, 0):
                old[-1] = (gap, text[:-1] + first[1], style)
            elif vocab.get(hyphen, 0):
                old[-1] = (gap, text + first[1], style)
            else:
                reasons['Unknown word split at a line end'] += 1
                old[-1] = (gap, text[:-1] + first[1], style)
            tokens = tokens[1:]
        elif tokens:
            joins = style == 'text' and re.search(r'[—/-]$', text) and not re.search(r'\s$', text) and len(text) > 1
            if style == first[2] == 'math':
                old[-1] = (gap, text[:-1] + ' ' + first[1][1:], 'math')
                tokens = tokens[1:]
            else:
                tokens = [(not joins, *first[1:])] + tokens[1:]
        old.extend(tokens)

    index = 0
    while index < len(items):
        item = items[index]
        if item.kind == 'figure':
            box, side, beside = item.data
            if not side:
                close()
            number = len(result.figures)
            result.figures.append({'page': item.page + 1, 'box': [round(v, 2) for v in box]})
            figure = [f'![Figure {number + 1}](figure:{number})']
            if beside:
                size = Counter(round(g.size, 1) for g in beside).most_common(1)[0][0]
                words = []
                for part in build_lines(beside, item.page, reasons):
                    more = inline(part, reasons, None)
                    if words and more:
                        more[0] = (True, *more[0][1:])
                        if words[-1][1].endswith('-'):
                            reasons['Unknown word split at a line end'] += 1
                    words += more
                figure.append(render(words))
            if side and paragraph:
                waiting.extend(figure)       # keep the paragraph whole; the figure follows it
            else:
                blocks.extend(figure)
                last = None if not side else last
            index += 1
            continue
        if item.kind == 'table':
            close()
            index = emit_table(items, index, result)
            last = None
            continue
        line = item.data
        if pair := label_pair(line):
            close()
            index = emit_pair(items, index + 1, result, *pair)
            last = None
            continue
        if all(g.kind == 'code' for g in line.glyphs) and len(line.glyphs) > 0:
            group = [line]
            j = index + 1
            while j < len(items) and items[j].kind == 'line' and all(g.kind == 'code' for g in items[j].data.glyphs) \
                    and items[j].page == line.page and items[j].data.y - group[-1].y < 2.6 * lead:
                group.append(items[j].data)
                j += 1
            starts = paragraph and last is not None and last.page == line.page and line.y - last.y < 1.3 * lead and last.x1 > right - .25 * (right - left) \
                and abs(line.x0 - left) < 3 and len(group) == 1
            if not starts and (len(group) > 1 or re.search(r'[\d;{}()=]', line.text) or paragraph is None):
                close()
                body_lines = code_lines([g for l in group for g in l.glyphs])
                label = heading_before(blocks)
                if len(group) > 1 or label:
                    blocks.append(fenced(body_lines))
                    if label:
                        result.samples.append((label, body_lines))
                else:
                    blocks.append(fenced(body_lines))
                last = None
                index = j
                continue
        tokens = inline(line, reasons, None)
        if not tokens:
            index += 1
            continue
        text = line.text.strip()
        pure = [g for g in line.glyphs if g.c.isalpha()]
        heavy = pure and all(g.bold for g in pure)
        large = line.size > 1.12 * body
        sans = pure and all(re.search(r'(CMSS|SFSS|SFSX|LMSans|Heros|NimbusSan|Helvetica|Arial)', g.font) for g in pure) and not all(
            re.search(r'(CMSS|SFSS|SFSX|LMSans|Heros|NimbusSan|Helvetica|Arial)', g.font) for g in wide[len(wide) // 2].glyphs) if wide else False
        if (large or heavy or sans) and len(text) < 90 and (large or HEADINGS.match(text) or (sans and heavy)):
            previous = last
            close()
            level = '###' if line.size > 1.35 * body and not HEADINGS.match(text) and line.page == items[0].page else '####'
            words = ''.join((' ' if gap and n else '') + (escape(t) if style != 'math' else t) for n, (gap, t, style) in enumerate(tokens))
            blocks.append(f'{level} {words}')
            last = None
            index += 1
            continue
        if line.size < .86 * body and len(re.findall(r'[A-Za-z]{2,}', text)) < 3:
            reasons['Unattached small text'] += 1
        same_page = last is not None and last.page == line.page
        gap = line.y - last.y if same_page else None
        # Limits such as "Time limit:   3 seconds" and aligned columns.
        columns = [t for t in range(1, len(tokens)) if tokens[t][0] and column_gap(line, tokens, t) > 2.2 * line.size]
        first_text = tokens[0][1]
        bullet = first_text[:1] in BULLETS and tokens[0][2] != 'math' and (len(first_text) == 1) and len(tokens) > 1
        if tokens[0][2] == 'math' and re.fullmatch(r'\$(\\circ|\\diamond|\*|-|\\cdot|\\bullet|\\star)\$', first_text) and len(tokens) > 1 \
                and tokens[1][0] and line.x0 > left + 3:
            bullet = True
        number = re.fullmatch(r'\(?(\d{1,2}|[a-z]|[ivx]{1,4})[.)]', first_text) if tokens[0][2] != 'code' and len(tokens) > 1 else None
        if number and not (line.x0 > left + 3 or paragraph is None or gap and gap > 1.15 * lead or last is None or last.x1 < right - .15 * (right - left)):
            number = None
        if columns and not bullet and not number:
            label = re.match(r'(input|output|time|memory|problem|source|author|program|score|limits?|cpu|resource|filename|standard)\b', text, re.I)
            if label and len(columns) == 1 and len(text) < 90:
                close()
                cut = columns[0]
                key = render(tokens[:cut])
                value = render([(False, *tokens[cut][1:])] + tokens[cut + 1:])
                row = f'**{key}** {value}' if tokens[0][2] == 'text' else f'{key} {value}'
                if blocks and blocks[-1].startswith('**') and blocks[-1].count('\n') < 8 and getattr(result, '_limits', False):
                    blocks[-1] += '  \n' + row
                else:
                    blocks.append(row)
                result._limits = True
                last = line
                index += 1
                continue
            if not all(g.kind in ('math', 'mathit', 'symbol', 'big') or not g.c.isalpha() for g in line.glyphs):
                reasons['Aligned columns'] += 1
        result._limits = False
        centered = abs((line.x0 + line.x1) / 2 - (left + right) / 2) < 5 and line.x0 > left + 18
        mostly = sum(t[2] == 'math' for t in tokens) >= 1 and not re.search(r'[A-Za-z]{4,}', ' '.join(t[1] for t in tokens if t[2] != 'math'))
        if bullet or number:
            close()
            x = line.x0
            while lists and lists[-1] > x + 3:
                lists.pop()
            if not lists or x > lists[-1] + 3:
                lists.append(x)
            indent = '    ' * (len(lists) - 1)
            mark = '- ' if bullet else (first_text if re.fullmatch(r'\d+\.', first_text) else '- ' + escape(first_text)) + ' '
            rest = [(False, *tokens[1][1:])] + tokens[2:]
            tight = bool(blocks) and re.match(r'\s*(-|\d+\.) ', blocks[-1].split('\n')[-1]) is not None
            paragraph = {'tokens': rest, 'prefix': indent + mark, 'kind': 'item', 'x': text_start(line, 1), 'tight': tight, 'depth': len(lists)}
            item_x = paragraph['x']
            last = line
            index += 1
            continue
        if centered and mostly and (gap is None or gap > 1.02 * lead or paragraph is None):
            close()
            latex = ' '.join(t[1][1:-1] if t[2] == 'math' else r'\text{' + t[1] + '}' if re.search('[A-Za-z]', t[1]) else t[1] for t in tokens)
            blocks.append('$$' + latex + '$$')
            last = None
            index += 1
            continue
        fresh = paragraph is None
        if not fresh and same_page:
            indent = line.x0 - (paragraph['x'] if paragraph['kind'] == 'item' else left)
            if gap > 1.22 * lead * max(1, line.size / body):
                fresh = True
            elif paragraph['kind'] == 'item' and indent < -4:
                fresh = True
            elif paragraph['kind'] != 'item' and 6 < indent < 40 and last.x0 < line.x0 - 5:
                fresh = True
            elif paragraph['kind'] != 'item' and 6 < indent < 40 and abs(last.x0 - line.x0) < 2 and not centered \
                    and abs(paragraph['x'] - line.x0) < 2 and re.search(r'[.:!?]$', last.text.strip()):
                fresh = True                 # two short paragraphs that both start with an indent
            elif paragraph['kind'] != 'item' and last.x1 < right - .22 * (right - left) and gap > 1.04 * lead:
                fresh = True
            elif centered and last.x1 < right - 10:
                fresh = False if paragraph.get('centered') else True
        elif not fresh:
            fresh = bool(re.search(r'[.:!?]$', render(paragraph['tokens'][-1:])))and (last.x1 < right - .1 * (right - left) or line.x0 > left + 6)
            if paragraph['kind'] == 'item' and line.x0 < paragraph['x'] - 4:
                # Facing pages can have different margins; a sentence still continues.
                fresh = not (text[:1].islower() and re.search(r'[A-Za-z,]$', last.text.strip()))
        if fresh:
            belongs = line.x0 > item_x - 4      # aligned with the text of the list item
            inside_item = lists and belongs and line.x0 > left + 6 and blocks and re.match(r'\s*(-|\d+\.) ', blocks[-1].split('\n')[-1] if blocks else '') and not centered
            close()
            if not inside_item and (line.x0 < left + 6 or not belongs):
                lists.clear()
            paragraph = {'tokens': tokens, 'kind': 'text', 'x': line.x0, 'centered': centered}
            if lists and belongs and line.x0 > left + 6 and not centered and blocks and re.search(r'(^|\n)\s*(-|\d+\.) ', blocks[-1]):
                paragraph['hang'] = '    ' * len(lists)
        else:
            extend(tokens)
        last = line
        index += 1
    close()


def text_start(line, skip):
    """The x position of the text after a list marker."""
    glyphs = sorted(line.glyphs, key=lambda g: g.x0)
    for a, b in zip(glyphs, glyphs[1:]):
        if b.x0 - a.x1 > .16 * line.size:
            return b.x0
    return line.x0


def column_gap(line, tokens, at):
    """The width of the space before one token."""
    glyphs = sorted((g for g in line.glyphs), key=lambda g: g.x0)
    gaps = [b.x0 - max(g.x1 for g in glyphs[:i + 1]) for i, (a, b) in enumerate(zip(glyphs, glyphs[1:]))]
    wide = [g for g in gaps if g > .155 * line.size]
    order = sum(1 for t in tokens[1:at + 1] if t[0])
    return wide[order - 1] if 0 < order <= len(wide) else 0


def heading_before(blocks):
    if blocks and (m := re.match(r'#+ (.*)$', blocks[-1])):
        if INPUT.match(m[1]):
            return 'input'
        if OUTPUT.match(m[1]):
            return 'output'
    return None


def sample_label(glyphs):
    """Split a cell or line that starts with a sample label from its content."""
    lines = build_lines(glyphs, 0, Counter())
    if not lines or all(g.kind == 'code' for g in lines[0].glyphs) and len(lines) > 1 and not re.match(
            r'(standard|sample|example)', lines[0].text, re.I):
        return None, None, glyphs
    text = lines[0].text.strip()
    kind = 'input' if INPUT.match(text) else 'output' if OUTPUT.match(text) else None
    if not kind or len(text) > 40:
        return None, None, glyphs
    own = {id(g) for g in lines[0].glyphs}
    return kind, text, [g for g in glyphs if id(g) not in own]


def add_sample(result, kind, label, glyphs):
    lines = code_lines(glyphs)
    printed = label
    if any(g.kind != 'code' for g in glyphs):
        result.reasons['Sample text is not monospaced'] += 1
    number = sum(1 for name, _ in result.samples if name == kind) + 1
    if not label or re.match(r'(standard|input|output|std)\b|\S+\.(in|out)$', label, re.I):
        label = f'Sample {kind.capitalize()} {number}'
    if label != printed:
        result.labels.append((printed or '', label))
    result.samples.append((kind, lines))
    result.blocks.append('#### ' + escape(label))
    result.blocks.append(fenced(lines))


def label_pair(line):
    """Recognise "Sample Input 1    Sample Output 1" and return both labels."""
    parts = segments(line.glyphs, 2.2 * line.size)
    if len(parts) != 2:
        return None
    texts = [Line(p, line.y, line.size).text.strip() for p in parts]
    if INPUT.match(texts[0]) and OUTPUT.match(texts[1]) and max(map(len, texts)) < 40:
        return texts, parts[1][0].x0
    return None


def emit_pair(items, index, result, labels, split):
    """Write the box or the two code columns that follow a pair of labels."""
    if index < len(items) and items[index].kind == 'table':
        cells, xs, ys, page = items[index].data
        if len(cells[0]) == 2 and len(cells) == 1:
            for kind, label, cell in zip(('input', 'output'), labels, cells[0]):
                add_sample(result, kind, label, cell)
            return index + 1
        if len(cells[0]) == 1 and len(cells) == 1 and index + 1 < len(items) and items[index + 1].kind == 'table' \
                and abs(items[index + 1].y0 - items[index].y0) < 4 and len(items[index + 1].data[0]) == 1:
            pair = sorted((items[index], items[index + 1]), key=lambda i: i.data[1][0])
            for kind, label, box in zip(('input', 'output'), labels, pair):
                add_sample(result, kind, label, box.data[0][0][0])
            return index + 2
        result.reasons['Sample labels without a sample'] += 1
        return index
    group, j = [], index
    while j < len(items) and items[j].kind == 'line' and all(g.kind == 'code' for g in items[j].data.glyphs):
        group.append(items[j].data)
        j += 1
    if not group or group[0].page != group[-1].page:
        result.reasons['Sample labels without a sample'] += 1
        return index
    glyphs = [g for l in group for g in l.glyphs]
    if any(g.x0 < split - 4 < g.x1 - 1 for g in glyphs):
        result.reasons['Sample columns overlap'] += 1
    for kind, label, side in (('input', labels[0], True), ('output', labels[1], False)):
        add_sample(result, kind, label, [g for g in glyphs if (g.mid < split - 4) == side])
    return j


def cell_markdown(glyphs, reasons):
    if not glyphs:
        return ''
    parts = [render(inline(l, reasons, None)) for l in build_lines(glyphs, 0, reasons)]
    return ' '.join(p.replace('|', r'\|') if '$' not in p else p.replace('|', r'\vert ') for p in parts)


def emit_table(items, index, result):
    """Write a ruled box as samples, code or a Markdown table."""
    reasons, blocks = result.reasons, result.blocks
    cells, xs, ys, page = items[index].data
    head = [plain(c) for c in cells[0]]
    rows = cells
    if len(head) == 2:
        inside = [[sample_label(c) for c in row] for row in rows]
        if all(a[0] == 'input' and b[0] == 'output' for a, b in inside) and any(a[2] for a, _ in inside):
            for row in inside:
                for kind, label, rest in row:
                    add_sample(result, kind, label, rest)
            return index + 1
    if len(head) == 1:
        found, label = [], None
        for (cell,) in rows:
            kind, text, rest = sample_label(cell)
            if kind and rest:
                found.append((kind, text, rest))
                label = None
            elif kind:
                label = kind, text
            elif label:
                found.append((*label, cell))
                label = None
            elif cell:
                found = []
                break
        if found and not label and len(found) % 2 == 0 and [f[0] for f in found] == ['input', 'output'] * (len(found) // 2):
            for sample in found:
                add_sample(result, *sample)
            return index + 1
    if len(head) == 2 and INPUT.match(head[0]) and OUTPUT.match(head[1]):
        body = rows[1:]
        follow = index + 1
        while follow < len(items) and items[follow].kind == 'table' and items[follow].page != page and len(items[follow].data[0][0]) == 2:
            more = items[follow].data[0]
            again = [plain(c) for c in more[0]]
            if INPUT.match(again[0]) and OUTPUT.match(again[1]):
                more = more[1:]
                result.labels += [(name, '') for name in again]
            elif body and not re.match(r'^$', plain(more[0][0]) or plain(more[0][1])):
                reasons['Sample continues on another page'] += 1
            body, page = body + more, items[follow].page
            follow += 1
        if not body:
            reasons['Sample table without samples'] += 1
        result.labels += [(name, '') for name in head]
        for row in body:
            for name, cell in zip(('input', 'output'), row):
                add_sample(result, name, None, cell)
        return follow
    flat = [g for row in cells for c in row for g in c]
    if len(cells) == 1 and len(cells[0]) <= 2 and all(g.kind == 'code' for g in flat):
        labels = [label for label in (heading_before(blocks),) if label]
        for n, cell in enumerate(cells[0]):
            if len(cells[0]) == 1 and labels:
                result.samples.append((labels[0], code_lines(cell)))
            elif len(cells[0]) == 2:
                reasons['Unlabelled sample boxes'] += 1
            blocks.append(fenced(code_lines(cell)))
        return index + 1
    if len(cells) < 2 or len(cells[0]) < 2:
        reasons['Boxed text'] += 1
    if any(not any(row) for row in cells):
        cells = [row for row in cells if any(row)]
    if any(len(build_lines(c, 0, Counter())) > 1 for row in cells for c in row if c):
        reasons['Table cell with several lines'] += 1
    if any(not c for row in cells for c in row):
        reasons['Table with empty or merged cells'] += 1
    table = [[cell_markdown(c, reasons) for c in row] for row in cells]
    if table:
        text = ['| ' + ' | '.join(table[0]) + ' |', '|' + ' --- |' * len(table[0])]
        blocks.append('\n'.join(text + ['| ' + ' | '.join(r) + ' |' for r in table[1:]]))
    return index + 1
