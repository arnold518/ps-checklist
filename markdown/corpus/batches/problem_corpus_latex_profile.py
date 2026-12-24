"""Native TeX conversion with an explicit, protected source-profile hook.

Successor to problem_corpus_latex.convert: literal samples and listings are
protected before a contest-specific layout profile sees the source. The pinned
converter remains unchanged. No downloaded TeX is executed and no role is made
ready by this conversion.
"""
import hashlib
import json
import re

from corpus.sources.import_usaco_corpus_html import MARKDOWN, pandoc
from corpus.batches.problem_corpus_latex import Converter, group, validate_prose_commands


def validate_quotes(body, enabled):
    """Allow only balanced native quote environments, retaining their AST."""
    tokens = list(re.finditer(r'\\(begin|end)\{quote\}', body))
    if tokens and not enabled:
        raise ValueError('Native quote layout needs an explicit source profile.')
    depth = 0
    for token in tokens:
        depth += 1 if token[1] == 'begin' else -1
        if depth < 0:
            raise ValueError('Unbalanced native quote environment.')
    if depth:
        raise ValueError('Unbalanced native quote environment.')
    validate_prose_commands(re.sub(r'\\(?:begin|end)\{quote\}', '', body))


def convert(source, *, index, context, protected_profile, graphics=None,
            printed_fields=('time',), example_heading=None,
            sample_profile='literal', table_profile=None, allow_quotes=False):
    converter = Converter(graphics or {}, sample_profile, table_profile)
    protected = converter.protect(source)
    protected, notes = protected_profile(protected, converter)
    matches = list(re.finditer(r'\\begin\{problem\}', protected))
    if len(matches) != 1 or protected[:matches[0].start()].strip():
        raise ValueError('A source unit needs one isolated native problem environment.')
    position = matches[0].end()
    args = []
    for _ in range(4):
        value, position = group(protected, position)
        args.append(value)
    tail = protected[position:]
    end = re.search(r'\\end\{problem\}\s*$', tail)
    if not end:
        raise ValueError('The native problem environment is unclosed or has trailing content.')
    labels = (args[1] or 'input', args[2] or 'output')
    for blocks in converter.markers.values():
        for block in blocks:
            if block['t'] == 'Para' and block['c'][0].get('t') == 'Code':
                current = block['c'][0]['c'][1]
                if current in ('input', 'output'):
                    block['c'][0]['c'][1] = labels[current == 'output']
    body = converter.layout(tail[:end.start()])
    headings = {'InputFile': 'Input', 'OutputFile': 'Output',
                'Example': example_heading or 'Example',
                'Examples': example_heading or 'Examples', 'Note': 'Note',
                'Notes': 'Notes', 'Interaction': 'Interaction protocol'}
    body = re.sub(r'\\(InputFile|OutputFile|Examples|Example|Notes|Note|Interaction)\b',
                  lambda match: '\\paragraph{'+headings[match[1]]+'}\n', body)
    validate_quotes(body, allow_quotes)
    document = converter.replace_blocks(json.loads(pandoc(body, 'latex', 'json')))
    markdown = pandoc(json.dumps(document), 'json', MARKDOWN)
    title = pandoc(args[0], 'latex', 'plain').strip()
    fields = {'input': ('Input file', args[1]), 'output': ('Output file', args[2]),
              'time': ('Time limit', args[3])}
    prefix = context+f'### Problem {index}. {title}\n\n'
    prefix += '  \n'.join(label+': `'+value+'`' for field in printed_fields
                          for label, value in [fields[field]])+'\n\n'
    result = prefix+markdown
    if 'ICPCNATIVESOURCE' in result:
        raise ValueError('An internal native-source marker leaked into Markdown.')
    return result, {
        'status': 'deterministic-native-source-converted-awaiting-PDF-and-render-review',
        'native_title': title, 'native_header_arguments': args,
        'sample_cases': converter.samples, 'graphic_placements': converter.used,
        'code_listings': converter.code, 'native_tables': converter.tables,
        'sample_profile': sample_profile, 'table_profile': table_profile,
        'native_source_sha256': hashlib.sha256(source.encode()).hexdigest(),
        'source_profile_after_literal_protection': True,
        'native_source_transformations': notes, 'quote_layout_enabled': allow_quotes,
        'converter_model_calls': 0, 'converter_network_requests': 0,
        'new_ready_roles': 0,
    }
