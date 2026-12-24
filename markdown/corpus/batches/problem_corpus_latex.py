"""Convert the reviewed ICPC problem-source dialect without executing TeX.

Sample and listing bytes are protected before removing comments. Every graphic
needs an explicit PDF-bound asset; unsupported raw TeX remains an exception.
Conversion never grants readiness or installs into the global corpus.
"""
import hashlib
import json
import re

from corpus.sources.import_usaco_corpus_html import MARKDOWN, pandoc


def group(text, position, left='{', right='}'):
    while position < len(text):
        if text[position].isspace(): position += 1
        elif text[position] == '%':
            end = text.find('\n', position)
            position = len(text) if end < 0 else end+1
        else: break
    if position >= len(text) or text[position] != left:
        raise ValueError('Expected a balanced native TeX argument.')
    start = position+1; depth = 1; position += 1
    while position < len(text):
        if text[position] == '\\':
            position += 2
            continue
        if text[position] == '%':
            end = text.find('\n', position)
            position = len(text) if end < 0 else end+1
            continue
        if text[position] == left: depth += 1
        if text[position] == right:
            depth -= 1
            if depth == 0: return text[start:position], position+1
        position += 1
    raise ValueError('Unclosed native TeX argument.')


def strip_comments(text):
    result = []; i = 0
    while i < len(text):
        if text[i] == '\\' and i+1 < len(text):
            result.append(text[i:i+2]); i += 2
        elif text[i] == '%':
            end = text.find('\n', i)
            i = len(text) if end < 0 else end+1
        else:
            result.append(text[i]); i += 1
    return ''.join(result)


def literal(text):
    lines = text.split('\n')
    if lines and not lines[0].strip(): lines.pop(0)
    if lines and not lines[-1].strip(): lines.pop()
    return '\n'.join(lines)


def validate_prose_commands(text):
    # Pandoc can discard an unknown command while retaining its argument. A raw
    # node check alone therefore cannot establish lossless conversion.
    outside = []; i = 0
    while i < len(text):
        if text[i] == '\\' and i+1 < len(text):
            outside.append(text[i:i+2]); i += 2; continue
        if text[i] == '$':
            delimiter = '$$' if text.startswith('$$', i) else '$'
            i += len(delimiter)
            while i < len(text):
                if text[i] == '\\': i += 2; continue
                if text.startswith(delimiter, i):
                    i += len(delimiter); break
                i += 1
            else: raise ValueError('An original math delimiter is unclosed.')
            outside.append(' ')
        else:
            outside.append(text[i]); i += 1
    prose = ''.join(outside)
    allowed = {'par', 'paragraph', 'begin', 'end', 'item', 'emph', 'textit', 'textbf', 'texttt',
               'st', 'sout', 'ldots', 'dots', 'footnote', 'textsc'}
    unknown = set(re.findall(r'\\([A-Za-z]+)', prose))-allowed
    environments = set(re.findall(r'\\(?:begin|end)\{([^}]+)\}', prose))
    if unknown or environments-{'itemize', 'enumerate', 'description'}:
        raise ValueError('Unreviewed native prose command or environment: '+', '.join(sorted(unknown|environments-{'itemize', 'enumerate', 'description'})))


class Converter:
    def __init__(self, graphics, sample_profile='literal', table_profile=None):
        if sample_profile not in ('literal', 'olymp-2016'):
            raise ValueError('Unreviewed native sample profile.')
        self.graphics = graphics
        self.sample_profile = sample_profile
        if table_profile not in (None,'olymp-grid-v1'):
            raise ValueError('Unreviewed native table profile.')
        self.table_profile=table_profile;self.tables=[]
        self.markers = {}; self.used = {}; self.samples = []; self.code = []
        self.sample_labels = ('input', 'output')

    def marker(self, blocks):
        name = f'ICPCNATIVESOURCE{len(self.markers):04d}TOKEN'
        self.markers[name] = blocks
        return '\\par\n'+name+'\n\\par\n'

    def sample(self, source):
        if self.sample_profile == 'literal':
            result = literal(source)
            if re.search(r'[\\~$%&#_^{}]', result):
                raise ValueError('A macro-expanded sample needs a separate source profile.')
            return result
        # The pinned NEERC2016 statement style obeys spaces and lines but still
        # expands TeX commands. Only its reviewed ampersand, tilde and comment
        # cases are supported; arbitrary macros remain errors.
        result = []; i = 0
        while i < len(source):
            if source.startswith(r'\&', i):
                result.append('&'); i += 2
            elif source[i] == '~':
                result.append(' '); i += 1
            elif source[i] == '%':
                end = source.find('\n', i)
                i = len(source) if end < 0 else end+1
            elif source[i] in '\\$&#_^{}':
                raise ValueError('Unreviewed macro or active character in the native sample profile.')
            else:
                result.append(source[i]); i += 1
        return literal(''.join(result))

    def protect(self, text):
        result = []; i = 0; numbered = False
        while i < len(text):
            if text.startswith('\\lstset', i):
                settings, i = group(text, i+len('\\lstset'))
                numbered = bool(re.search(r'\bnumbers\s*=\s*left\b', settings))
                if numbered and not re.search(r'\bstepnumber\s*=\s*1\b', settings):
                    raise ValueError('Line numbering needs a reviewed native step of one.')
            elif text.startswith('\\begin{lstlisting}', i) or text.startswith('\\begin{verbatim}', i):
                name = 'lstlisting' if text.startswith('\\begin{lstlisting}', i) else 'verbatim'
                start = i+len('\\begin{'+name+'}'); end = text.find('\\end{'+name+'}', start)
                if end < 0: raise ValueError('An original code listing is unclosed.')
                raw = literal(text[start:end]); visible = raw
                if numbered and name == 'lstlisting':
                    visible = '\n'.join(f'{n}  {line}' for n, line in enumerate(raw.split('\n'), 1))
                result.append(self.marker([{'t': 'CodeBlock', 'c': [['', ['text'], []], visible]}]))
                self.code.append({'native_sha256': hashlib.sha256(raw.encode()).hexdigest(),
                                  'line_numbers_retained': numbered, 'lines': len(raw.split('\n'))})
                i = end+len('\\end{'+name+'}')
            elif any(text.startswith('\\begin{'+name+'}', i) for name in ('example', 'examplethree', 'examplewide')):
                name = next(name for name in ('example', 'examplethree', 'examplewide')
                            if text.startswith('\\begin{'+name+'}', i))
                i += len('\\begin{'+name+'}')
                while True:
                    if i >= len(text): raise ValueError('An original sample environment is unclosed.')
                    if text[i].isspace(): i += 1; continue
                    if text[i] == '%':
                        end = text.find('\n', i); i = len(text) if end < 0 else end+1; continue
                    if text.startswith('\\end{'+name+'}', i):
                        i += len('\\end{'+name+'}'); break
                    if not text.startswith('\\exmp', i):
                        raise ValueError('Unsupported content in a native sample environment.')
                    i += len('\\exmp'); args = []
                    for _ in range(3 if name == 'examplethree' else 2):
                        value, i = group(text, i); args.append(value)
                    first, second = self.sample(args[0]), self.sample(args[1])
                    self.samples.append({'input': first, 'output': second})
                    blocks = []
                    for label, value in zip(self.sample_labels, (first, second)):
                        blocks += [{'t': 'Para', 'c': [{'t': 'Code', 'c': [['', [], []], label]}]},
                                   {'t': 'CodeBlock', 'c': [['', ['text'], []], value]}]
                    result.append(self.marker(blocks))
                    if len(args) == 3:
                        result += ['\\par illustration\\par\n', args[2], '\\par\n']
            elif text[i] == '%':
                end = text.find('\n', i); i = len(text) if end < 0 else end+1
            elif text[i] == '\\' and i+1 < len(text):
                result.append(text[i:i+2]); i += 2
            else:
                result.append(text[i]); i += 1
        return strip_comments(''.join(result))

    def layout(self, text):
        if re.search(r'\\(?:input|include|write|openin|openout|read|catcode|csname)\b', text):
            raise ValueError('TeX file I/O or dynamic command execution requires another profile.')
        # Unnumbered display equations retain their exact inner TeX. Numbered
        # environments remain unsupported because their printed labels matter.
        text=re.sub(r'\\begin\{equation\*\}(.*?)\\end\{equation\*\}',
                    lambda match:'\n$$'+match[1]+'$$\n',text,flags=re.S)
        text=re.sub(r'(?m)^[ \t]*\\noindent\b','',text)
        if self.table_profile:
            while match:=re.search(r'\\begin\{tabular\}',text):
                columns,start=group(text,match.end())
                if not re.fullmatch(r'[rcl| ]+',columns) or not 1<=len(columns.replace('|','').replace(' ',''))<=8:
                    raise ValueError('Unreviewed native grid column specification.')
                end=re.search(r'\\end\{tabular\}',text[start:])
                if not end or r'\begin{tabular}' in text[start:start+end.start()]:
                    raise ValueError('Unclosed or nested native grid table.')
                contents=text[start:start+end.start()];width=len(columns.replace('|','').replace(' ',''))
                pieces=[];rows=[]
                for part in re.split(r'(\\hline|\\\\)',contents):
                    if part in (r'\hline',r'\\'):
                        pieces.append(part+'\n');continue
                    if not part.strip():continue
                    cells=[cell.strip() for cell in part.split('&')]
                    if len(cells)!=width:raise ValueError('Native grid row has the wrong number of cells.')
                    converted=[]
                    for cell in cells:
                        bold=re.fullmatch(r'([0-9]*)\{\\bf\s+([0-9]+)\}',cell)
                        if cell.startswith('$') and cell.endswith('$') and '$' not in cell[1:-1]:
                            value=cell[1:-1]
                        elif bold:value=bold[1]+r'\mathbf{'+bold[2]+'}'
                        elif re.fullmatch(r'-?[0-9]+',cell):value=cell
                        elif re.fullmatch(r'[A-Za-z0-9 .,():-]*',cell):value=r'\text{'+cell+'}'
                        else:raise ValueError('Unreviewed native grid cell command or syntax: '+cell)
                        converted.append(value)
                    rows.append(cells);pieces.append(' & '.join(converted))
                array='\n$$\\begin{array}{'+columns+'}\n'+''.join(pieces)+r'\end{array}$$'+'\n'
                self.tables.append({'columns':columns,'rows':rows,'horizontal_rules_retained':contents.count(r'\hline')})
                text=text[:match.start()]+array+text[start+end.end():]
        # Only this known column-label definition is layout metadata.
        pattern = r'\\def\s*\\kwExampleNotes\s*'
        while match := re.search(pattern, text):
            value, end = group(text, match.end())
            if value != 'illustration': raise ValueError('Unknown native sample-column label.')
            text = text[:match.start()]+text[end:]
        text = re.sub(r'(?m)^\\exmpthreewid(?:inf|ouf|note)\s*=\s*[0-9.]+\\thelinewidth\s*$', '', text)
        for command in ('vspace',):
            while match := re.search(r'\\'+command+r'\*?', text):
                value, end = group(text, match.end())
                if not re.fullmatch(r'\s*-?[0-9.]+(?:mm|cm|pt|ex)\s*', value):
                    raise ValueError('Unsupported native spacing expression.')
                text = text[:match.start()]+'\n'+text[end:]
        while match := re.search(r'\\begin\{(figure|subfigure|center)\}', text):
            name = match[1]; end = match.end()
            if end < len(text) and text[end] == '[': _, end = group(text, end, '[', ']')
            if name == 'subfigure': _, end = group(text, end)
            text = text[:match.start()]+'\n'+text[end:]
        text = re.sub(r'\\end\{(?:figure|subfigure|center)\}', '\n', text)
        while match := re.search(r'\\begin\{minipage\}', text):
            end = match.end()
            if end < len(text) and text[end] == '[':
                alignment, end = group(text, end, '[', ']')
                if alignment not in ('c', 't', 'b'):
                    raise ValueError('Unreviewed native minipage alignment.')
            width, end = group(text, end)
            if not re.fullmatch(r'(?:0\.[0-9]+|1(?:\.0+)?)\\textwidth', width):
                raise ValueError('Unreviewed native minipage width.')
            text = text[:match.start()]+'\\par\n'+text[end:]
        text = text.replace('\\end{minipage}', '\\par\n')
        text = re.sub(r'\\(?:centering|center|clearpage)\b', '\n', text)
        while match := re.search(r'\\caption\*', text):
            value, end = group(text, match.end())
            text = text[:match.start()]+'\\par\n'+value+'\n\\par\n'+text[end:]
        while match := re.search(r'\\includegraphics\b', text):
            end = match.end()
            if end < len(text) and text[end] == '[': _, end = group(text, end, '[', ']')
            name, end = group(text, end)
            if name not in self.graphics:
                raise ValueError('Unbound native PDF graphic: '+name)
            asset = self.graphics[name]
            self.used[name] = self.used.get(name, 0)+1
            block = {'t': 'Para', 'c': [{'t': 'Image', 'c': [['', [], []],
                     [{'t': 'Str', 'c': asset['alt']}], [asset['path'], '']]}]}
            if text.startswith('\\\\', end): end += 2
            text = text[:match.start()]+self.marker([block])+text[end:]
        text = text.replace('\\begin{shortitems}', '\\begin{itemize}').replace('\\end{shortitems}', '\\end{itemize}')
        text = re.sub(r'\\t\b', r'\\texttt', text)
        return text

    def replace_blocks(self, document):
        consumed = set()
        def visit(value):
            if isinstance(value, dict):
                if value.get('t') in ('RawInline', 'RawBlock'):
                    raise ValueError('Unsupported raw TeX would be lost during Markdown conversion.')
                return {key: visit(item) for key, item in value.items()}
            if isinstance(value, list):
                result = []
                for item in value:
                    if (isinstance(item, dict) and item.get('t') == 'Para' and len(item['c']) == 1
                            and item['c'][0].get('t') == 'Str' and item['c'][0]['c'] in self.markers):
                        name = item['c'][0]['c']
                        if name in consumed: raise ValueError('A protected native block was duplicated.')
                        consumed.add(name); result.extend(self.markers[name])
                    else: result.append(visit(item))
                return result
            return value
        result = visit(document)
        if consumed != self.markers.keys(): raise ValueError('A protected native block was lost or merged with prose.')
        return result


def convert(source, *, index, context, graphics=None, printed_fields=('time',), example_heading=None,
            sample_profile='literal', table_profile=None):
    converter = Converter(graphics or {}, sample_profile,table_profile)
    protected = converter.protect(source)
    matches = list(re.finditer(r'\\begin\{problem\}', protected))
    if len(matches) != 1 or protected[:matches[0].start()].strip():
        raise ValueError('A source unit needs one isolated native problem environment.')
    position = matches[0].end(); args = []
    for _ in range(4):
        value, position = group(protected, position); args.append(value)
    tail = protected[position:]
    end = re.search(r'\\end\{problem\}\s*$', tail)
    if not end: raise ValueError('The native problem environment is unclosed or has trailing content.')
    # Samples were protected before the header was read: adapt their labels now.
    labels = (args[1] or 'input', args[2] or 'output')
    for blocks in converter.markers.values():
        for block in blocks:
            if block['t'] == 'Para' and block['c'][0].get('t') == 'Code':
                current = block['c'][0]['c'][1]
                if current in ('input', 'output'): block['c'][0]['c'][1] = labels[current == 'output']
    body = converter.layout(tail[:end.start()])
    headings = {'InputFile': 'Input', 'OutputFile': 'Output', 'Example': example_heading or 'Example',
                'Examples': example_heading or 'Examples', 'Note': 'Note', 'Notes': 'Notes', 'Interaction': 'Interaction Protocol'}
    body = re.sub(r'\\(InputFile|OutputFile|Examples|Example|Notes|Note|Interaction)\b',
                  lambda m: '\\paragraph{'+headings[m[1]]+'}\n', body)
    validate_prose_commands(body)
    document = json.loads(pandoc(body, 'latex', 'json'))
    document = converter.replace_blocks(document)
    markdown = pandoc(json.dumps(document), 'json', MARKDOWN)
    title = pandoc(args[0], 'latex', 'plain').strip()
    prefix = context+f'### Problem {index}. {title}\n\n'
    fields = {'input': ('Input file', args[1]), 'output': ('Output file', args[2]), 'time': ('Time limit', args[3])}
    prefix += '  \n'.join(label+': `'+value+'`' for field in printed_fields
                           for label, value in [fields[field]])+'\n\n'
    result = prefix+markdown
    if 'ICPCNATIVESOURCE' in result: raise ValueError('An internal native-source marker leaked into Markdown.')
    return result, {'status': 'deterministic-native-source-converted-awaiting-PDF-and-render-review',
                    'native_title': title, 'native_header_arguments': args,
                    'sample_cases': converter.samples, 'graphic_placements': converter.used,
                    'code_listings': converter.code, 'converter_model_calls': 0,
                    'sample_profile': sample_profile,
                    'table_profile':table_profile,'native_tables':converter.tables,
                    'converter_network_requests': 0, 'new_ready_roles': 0}
