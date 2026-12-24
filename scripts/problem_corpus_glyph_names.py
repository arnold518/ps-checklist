"""Read the real glyph names from the fonts embedded in a PDF.

A PDF can carry a wrong text map: some copies made on macOS report "→" for every
"≤". The embedded font still names the glyph that is drawn, so that name is used
when it is a known one.
"""
import io
import re

from fontTools import agl
from fontTools.cffLib import CFFFontSet
from fontTools.t1Lib import T1Font
from fontTools.ttLib import TTFont


# TeX glyph names missing from, or different in, the Adobe glyph list.
TEX_NAMES = {
    'ff': 'ff', 'ffi': 'ffi', 'ffl': 'ffl', 'fi': 'fi', 'fl': 'fl', 'dotlessj': 'ȷ', 'epsilon1': 'ε', 'epsilon': 'ϵ', 'theta1': 'ϑ',
    'phi1': 'φ', 'phi': 'ϕ', 'sigma1': 'ς', 'rho1': 'ϱ', 'pi1': 'ϖ', 'omega1': 'ϖ', 'lscript': 'ℓ', 'minus': '−', 'periodcentered': '·', 'multiply': '×',
    'asteriskmath': '∗', 'divide': '÷', 'diamondmath': '⋄', 'plusminus': '±', 'minusplus': '∓', 'circleplus': '⊕', 'circleminus': '⊖',
    'circlemultiply': '⊗', 'circledivide': '⊘', 'circledot': '⊙', 'circlecopyrt': '◯', 'openbullet': '◦', 'bullet': '•',
    'equivasymptotic': '≍', 'equivalence': '≡', 'reflexsubset': '⊆', 'reflexsuperset': '⊇', 'lessequal': '≤', 'greaterequal': '≥',
    'precedesequal': '≼', 'followsequal': '≽', 'similar': '∼', 'approxequal': '≈', 'propersubset': '⊂', 'propersuperset': '⊃',
    'lessmuch': '≪', 'greatermuch': '≫', 'precedes': '≺', 'follows': '≻', 'arrowleft': '←', 'arrowright': '→', 'arrowup': '↑',
    'arrowdown': '↓', 'arrowboth': '↔', 'arrownortheast': '↗', 'arrowsoutheast': '↘', 'arrownorthwest': '↖', 'arrowsouthwest': '↙',
    'similarequal': '≃', 'arrowdblleft': '⇐', 'arrowdblright': '⇒', 'arrowdblup': '⇑', 'arrowdbldown': '⇓', 'arrowdblboth': '⇔',
    'proportional': '∝', 'prime': '′', 'infinity': '∞', 'element': '∈', 'owner': '∋', 'triangle': '△', 'triangleinv': '▽',
    'negationslash': '\u0338', 'universal': '∀', 'existential': '∃', 'logicalnot': '¬', 'emptyset': '∅',
    'latticetop': '⊤', 'perpendicular': '⊥', 'aleph': 'ℵ', 'union': '∪', 'intersection': '∩', 'unionmulti': '⊎', 'logicaland': '∧',
    'logicalor': '∨', 'turnstileleft': '⊢', 'turnstileright': '⊣', 'floorleft': '⌊', 'floorright': '⌋', 'ceilingleft': '⌈',
    'ceilingright': '⌉', 'braceleft': '{', 'braceright': '}', 'angbracketleft': '⟨', 'angbracketright': '⟩', 'bar': '|',
    'bardbl': '‖', 'backslash': '\\', 'radical': '√', 'nabla': '∇', 'integral': '∫', 'unionsq': '⊔', 'intersectionsq': '⊓',
    'star': '⋆', 'partialdiff': '∂', 'lessorequalslant': '⩽', 'greaterorequalslant': '⩾', 'square': '□', 'squaresolid': '■',
    'check': '✓', 'visiblespace': '␣', 'quotedblleft': '“', 'quotedblright': '”', 'quoteright': '’', 'quoteleft': '‘',
    'endash': '–', 'emdash': '—', 'dotlessi': 'ı', 'slurabove': '⌢', 'slurbelow': '⌣', 'bigcircle': '◯', 'lessorequal': '≤',
    'greaterorequal': '≥', 'notequal': '≠', 'arrowdblbothv': '⇕', 'suppress': '\u0338', 'emptyset1': '∅', 'dividesnot': '∤',
    'blacksquare': '■', 'xlessequal': '≤', 'xgreaterequal': '≥', 'nequal': '≠', 'triangleright': '▷', 'triangleleft': '◁', 'natural': '♮', 'quotesingle': "'", 'quoteright1': "'", 'emptysetstress': '∅', 'lessdblequal': '≦', 'greaterdblequal': '≧',
}
BIG_NAMES = {'summation': '∑', 'product': '∏', 'integral': '∫', 'union': '⋃', 'intersection': '⋂', 'logicaland': '⋀', 'logicalor': '⋁',
             'circleplus': '⨁', 'circlemultiply': '⨂', 'circledot': '⨀', 'coproduct': '∐', 'unionsq': '⨆', 'unionmulti': '⨄',
             'parenleft': '(', 'parenright': ')', 'bracketleft': '[', 'bracketright': ']', 'braceleft': '{', 'braceright': '}',
             'floorleft': '⌊', 'floorright': '⌋', 'ceilingleft': '⌈', 'ceilingright': '⌉', 'angbracketleft': '⟨', 'angbracketright': '⟩',
             'radical': '√', 'slash': '/', 'vextendsingle': '|', 'bar': '|'}
PIECE = '\ue000'                    # a part of a bracket that spans several lines


def named(name):
    """Return the character for a glyph name, or None when the name is not informative."""
    if match := re.fullmatch(r'([a-z]+?)(text|display|big|Big|bigg|Bigg|v|bigdisplay)', name):
        if match[2] in ('text', 'display', 'big', 'Big', 'bigg', 'Bigg') and match[1] in BIG_NAMES:
            return BIG_NAMES[match[1]]
    if re.fullmatch(r'(paren|bracket|brace|floor|ceiling|vextend|radical|bracehtip|arrow|hatwide|tildewide)\w*'
                    r'(tp|bt|ex|mid|btm|top|vertex|bottom|up|down|left|right|wide|wider|widest|extender|double)', name) \
            and name not in TEX_NAMES and name not in agl.AGL2UV or name in ('mapsto', 'vector'):
        return PIECE
    name = name.removesuffix('.cyr')
    if name in TEX_NAMES:
        return TEX_NAMES[name]
    if re.fullmatch(r'(g|G|C|c|cid|glyph|index|a|char|H|F|T|x|MM|ch)[_]?\d+(\.\w+)?', name):
        return None
    if re.fullmatch(r'[A-Za-z]|(uni[0-9A-F]{4}|u[0-9A-F]{4,6})', name) or name in agl.AGL2UV:
        text = agl.toUnicode(name)
        return text or None
    return None


def glyph_order(kind, data):
    if kind in ('pfa', 'pfb', 't1'):
        font = T1Font.__new__(T1Font)
        font.data, font.encoding = data, 'ascii'
        try:
            font.parse()
        except (KeyError, AttributeError):       # subset fonts may omit subroutines; names are read first
            if not isinstance(getattr(font, 'font', None), dict) or 'CharStrings' not in font.font:
                raise
        names = list(font.font['CharStrings'])
        if '.notdef' in names and names[0] != '.notdef':       # FreeType keeps .notdef first
            other = names.index('.notdef')
            names[0], names[other] = names[other], names[0]
        return names
    if kind in ('cff', 'otf') and data[:4] != b'OTTO':
        fonts = CFFFontSet()
        fonts.decompile(io.BytesIO(data), None)
        top = fonts[fonts.fontNames[0]]
        return None if hasattr(top, 'ROS') else list(top.charset)
    font = TTFont(io.BytesIO(data), lazy=True)
    if 'CFF ' not in font and ('post' not in font or font['post'].formatType not in (1.0, 2.0)):
        return None
    return font.getGlyphOrder()


class GlyphNames:
    def __init__(self, document):
        self.document, self.orders, self.failed = document, {}, set()

    def order(self, xref):
        if xref not in self.orders:
            try:
                _, kind, _, data = self.document.extract_font(xref)
                self.orders[xref] = glyph_order(kind, data) if data else None
            except Exception as error:      # damaged fonts simply have no usable names
                self.orders[xref] = None
                self.failed.add(type(error).__name__)
        return self.orders[xref]

    def page(self, page):
        """Map each glyph origin to its named character, or to None when names disagree."""
        fonts = {}
        for font in page.get_fonts(full=True):
            fonts.setdefault(font[3].split('+')[-1], set()).add(font[0])
        found = {}
        for span in page.get_texttrace():
            orders = [o for o in map(self.order, fonts.get(span['font'].split('+')[-1], ())) if o]
            for code, glyph, origin, _ in span['chars']:
                names = {o[glyph] for o in orders if 0 <= glyph < len(o)}
                text = named(names.pop()) if len(names) == 1 else None
                place, code = (round(origin[0], 1), round(origin[1], 1)), chr(code) if code > 0 else '\ufffd'
                found[place + (code,)] = text
                found[place] = text if found.get(place, text) == text else None
        return found
