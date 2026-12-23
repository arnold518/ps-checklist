"""Read the reviewed NWERC Beamer dialect as data, preserving source-native math.

This adapter never executes TeX. Literal blocks are protected by the pinned
converter before layout controls are interpreted. Every graphic, generated
statistic and frame credit requires an explicit source-PDF binding.
"""
import copy
import hashlib
import json
import re

from scripts.import_usaco_corpus_html import MARKDOWN, pandoc
from scripts.problem_corpus_latex import Converter, group, validate_prose_commands


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def image_block(asset):
    return {'t': 'Para', 'c': [{'t': 'Image', 'c': [['', [], []],
            [{'t': 'Str', 'c': asset['alt']}], [asset['path'], '']]}]}


def normalized_ast(value):
    if isinstance(value, dict):
        if value.get('t') in ('Space', 'SoftBreak'):
            return {'t': 'Space'}
        result = {key: normalized_ast(item) for key, item in value.items()}
        # Markdown chooses tight/loose list paragraph rendering. Both retain
        # the complete ordered sequence of separate paragraph blocks.
        if result.get('t') == 'Plain':result['t']='Para'
        if result.get('t') == 'Header':
            result['c'][1] = ['', [], []]
        if result.get('t') == 'Math':
            result['c'][1] = result['c'][1].strip()
        return result
    if isinstance(value, list):
        result = []; text = ''
        expanded = []
        for item in value:
            if isinstance(item,dict) and item.get('t')=='Quoted':
                kind,children = item['c']
                if kind['t'] not in ('DoubleQuote','SingleQuote'):
                    raise ValueError('An unknown native quotation type needs review.')
                left,right = ('“','”') if kind['t']=='DoubleQuote' else ('‘','’')
                expanded += [{'t':'Str','c':left},*children,{'t':'Str','c':right}]
            else:expanded.append(item)
        for item in expanded:
            node = normalized_ast(item)
            if isinstance(node, dict) and node.get('t') in ('Str', 'Space'):
                text += node.get('c', ' ')
            else:
                if text:
                    result.append({'t': 'Str', 'c': re.sub(r'\s+', ' ', text)})
                    text = ''
                result.append(node)
        if text:
            result.append({'t': 'Str', 'c': re.sub(r'\s+', ' ', text)})
        return result
    return value


def verify_markdown(body, reference):
    actual = json.loads(pandoc(body, MARKDOWN, 'json'))['blocks']
    if normalized_ast(actual) != normalized_ast(reference):
        raise ValueError('Markdown changed source prose, math, code, tables, assets or hierarchy.')


def protected_layout(text, converter, tikz_assets, notes):
    # TikZ is retained through its exact printed native vector region, including
    # overlay states. No drawing commands or downloaded macro definitions run.
    used_tikz = 0
    while match := re.search(r'\\begin\{tikzpicture\}', text):
        end = text.find(r'\end{tikzpicture}', match.end())
        if end < 0 or used_tikz >= len(tikz_assets):
            raise ValueError('An unbound native TikZ region needs review.')
        end += len(r'\end{tikzpicture}')
        native = text[match.start():end]
        notes.append({'native_TikZ_sha256': digest(native), 'asset': tikz_assets[used_tikz]})
        text = text[:match.start()] + converter.marker([image_block(tikz_assets[used_tikz])]) + text[end:]
        used_tikz += 1
    if used_tikz != len(tikz_assets):
        raise ValueError('A reviewed native graphic was not consumed.')
    # Unwrap only the final visible prose overlays of the reviewed web edition.
    for command in ('onslide', 'visible'):
        while match := re.search(r'\\' + command + r'<([+0-9-]+)>', text):
            if not re.fullmatch(r'(?:[0-9]+|\+)-', match[1]):
                raise ValueError('An unsupported visibility expression needs review.')
            value, end = group(text, match.end())
            text = text[:match.start()] + value + text[end:]
    text = re.sub(r'\\item<(?:[0-9]+|\+)->', lambda m:r'\item', text)
    if re.search(r'\\(?:item|onslide|visible|alt)\s*<', text):
        raise ValueError('An unsupported native overlay remains.')
    if re.search(r'\\item\s*\[', text):
        special = re.search(r'\\item\[\]\s*(\$\\Longrightarrow\$ Make each jib as large as possible\.)\s*\\end\{itemize\}', text)
        if not special or len(re.findall(r'\\item\s*\[', text)) != 1:
            raise ValueError('An unreviewed labelled list item needs review.')
        text = text[:special.start()] + r'\end{itemize}' + '\n\n' + special[1] + '\n\n' + text[special.end():]
    text = re.sub(r'\\pause\b', '\n', text)
    # Plain layout dimensions have no printed content. Unknown units/expressions
    # remain errors instead of being passed to a permissive TeX reader.
    while match := re.search(r'\\(?:vspace|hspace)\b', text):
        value, end = group(text, match.end())
        if not re.fullmatch(r'-?(?:[0-9]*\.)?[0-9]+(?:em|cm|mm|pt|ex)', value):
            raise ValueError('An unsupported native spacing expression needs review.')
        text = text[:match.start()] + '\n' + text[end:]
    text = re.sub(r'\\(?:bigskip|centering)\b', '\n', text)
    while match := re.search(r'\\begin\{(columns|column|minipage|table|subtable)\}', text):
        name = match[1]; end = match.end()
        if end < len(text) and text[end] == '[':
            option, end = group(text, end, '[', ']')
            if option not in ('onlytextwidth', 'b', 'T'):
                raise ValueError('An unsupported native column option needs review.')
        if name in ('column', 'minipage', 'subtable'):
            width, end = group(text, end)
            if not re.fullmatch(r'(?:[0-9]*\.?[0-9]+)?\\(?:textwidth|linewidth)', width):
                raise ValueError('An unsupported native column width needs review.')
        text = text[:match.start()] + '\n\n' + text[end:]
    text = re.sub(r'\\end\{(?:columns|column|minipage|table|subtable)\}', '\n\n', text)
    text = re.sub(r'\\begin\{block\}', lambda m:r'\paragraph', text)
    text = text.replace(r'\end{block}', '\n\n')
    text = re.sub(r'\\begin\{align\*\}(.*?)\\end\{align\*\}',
                  lambda m: '\n$$\\begin{aligned}' + re.sub(r'(?m)^[ \t]+', '', m[1]) + r'\end{aligned}$$' + '\n', text, flags=re.S)
    captions = 0
    while match := re.search(r'\\caption(?!\*)\b', text):
        value, end = group(text, match.end())
        captions += 1
        text = text[:match.start()] + r'\par\textbf{Figure 1:} ' + value + '\n\n' + text[end:]
    if captions > 1:
        raise ValueError('A new numbered caption needs review.')
    return converter.layout(text)


def convert(source, *, index, title, author, context_blocks, charts, graphics, tikz_assets, statistics):
    converter = Converter(graphics, table_profile='olymp-grid-v1')
    protected = converter.protect(source)
    notes = []
    if index == 'B':
        # Literal double-quote characters in this TeX font print as right quotes;
        # the publisher's visibly asymmetric punctuation is retained exactly.
        if protected.count('"folded"') != 1:
            raise ValueError('The reviewed native quote spelling changed.')
        protected = protected.replace('"folded"', '”folded”')
        notes.append({'native_literal_quote_printing':'"folded" -> ”folded”','occurrences':1})
    first = protected.find(r'\begin{frame}')
    if first < 0:
        raise ValueError('The native editorial has no Beamer frames.')
    preamble = protected[:first].strip()
    if preamble:
        if index != 'K' or digest(preamble) != 'b42b2d074c386f6aba85520bc250b6575056fee02b5aa8c1f86b68ebdf0fa59b':
            raise ValueError('An unreviewed native preamble needs review.')
        notes.append({'retained_nonexecuted_graphics_preamble_sha256': digest(preamble)})
    tail = protected[first:]
    frames = list(re.finditer(r'\\begin\{frame\}(.*?)\\end\{frame\}', tail, flags=re.S))
    if re.sub(r'\\begin\{frame\}.*?\\end\{frame\}', '', tail, flags=re.S).strip() or len(frames) != len(charts):
        raise ValueError('Native frame count or unowned trailing content changed.')
    document = None; all_blocks = copy.deepcopy(context_blocks); frame_proofs = []
    used_tikz = 0; used_statistics = 0
    for number, match in enumerate(frames):
        text = match[1].strip()
        if text.startswith(r'{\problemtitle}'):
            text = text[len(r'{\problemtitle}'):]
        else:
            heading = re.match(r'\\frametitle\{\\problemtitle\}', text)
            if not heading:
                raise ValueError('A native frame lost its title macro.')
            text = text[heading.end():]
        native_tikz_count = text.count(r'\begin{tikzpicture}')
        bound_tikz = tikz_assets[used_tikz:used_tikz+native_tikz_count]
        used_tikz += native_tikz_count
        stats_count = text.count(r'\solvestats')
        if stats_count:
            if stats_count != 1 or number not in statistics:
                raise ValueError('A generated statistic needs its exact source page.')
            text = text.replace(r'\solvestats', converter.marker([{'t': 'Para', 'c': [{'t': 'Str', 'c': statistics[number]}]}]))
            used_statistics += 1
        elif number in statistics:
            raise ValueError('A native printed statistic was not represented in source.')
        laid_out = protected_layout(text, converter, bound_tikz, notes)
        validate_prose_commands(laid_out)
        current = json.loads(pandoc(laid_out, 'latex', 'json'))
        document = current if document is None else document
        blocks = current['blocks']
        prefix = json.loads(pandoc(f'### {index}: {title}\n\nProblem author: {author}\n', MARKDOWN, 'json'))['blocks']
        prefix.append(image_block(charts[number]))
        all_blocks += prefix + blocks
        frame_proofs.append({'frame': number+1, 'protected_layout_sha256': digest(laid_out),
                             'native_generated_statistic': statistics.get(number), 'chart': charts[number]})
    if used_tikz != len(tikz_assets) or used_statistics != len(statistics):
        raise ValueError('A native graphic or statistic was omitted.')
    document['blocks'] = all_blocks
    document = converter.replace_blocks(document)
    markdown = pandoc(json.dumps(document), 'json', MARKDOWN)
    if 'ICPCNATIVESOURCE' in markdown:
        raise ValueError('A protected literal or figure marker leaked.')
    verify_markdown(markdown, document['blocks'])
    return markdown, document['blocks'], {
        'source_TeX_sha256': digest(source), 'frames': frame_proofs, 'transformations': notes,
        'native_grid_tables': converter.tables, 'native_graphic_placements': converter.used,
        'code_listings': converter.code, 'samples': converter.samples,
        'literal_protection_before_layout': True, 'TeX_executed': False,
        'model_API_calls': 0, 'new_ready_roles': 0,
    }
