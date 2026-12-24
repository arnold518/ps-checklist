"""Verify retained, preformatted historical USACO statements in BZOJ mirrors."""

import ast
import hashlib
import json
import re
from statistics import median
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import fitz

from corpus.sources.tjsct_corpus_statements import edition, literal_markdown, normalized

CONTEXT = re.compile(r'''window\.UiContextNew\s*=\s*('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")\s*;''', re.S)
PLACEHOLDER = 'Input\nOutput\nSample Input\nSample Output\nSource'
MONTHS = {'Oct': 'October', 'Nov': 'November', 'Dec': 'December', 'Jan': 'January',
          'Feb': 'February', 'Mar': 'March', 'Open': 'US Open'}


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode()).hexdigest()


def source_parts(body, url, problem, contest, review_note):
    parsed = urlsplit(url)
    match = re.fullmatch(r'/d/noip2/p/(P[1-9]\d*)', parsed.path)
    if (parsed.scheme != 'https' or parsed.netloc != 'bzoj.org' or not match
            or parsed.query or parsed.fragment or not review_note.strip()):
        raise ValueError('A historical BZOJ source needs its canonical public URL and identity review.')
    soup = BeautifulSoup(body, 'lxml')
    contexts = [m for script in soup.select('script:not([src])') for m in CONTEXT.finditer(script.get_text())]
    if len(contexts) != 1:
        raise ValueError('The BZOJ page does not expose one published problem payload.')
    # Decode a string literal only; never evaluate the source JavaScript.
    payload = json.loads(ast.literal_eval(contexts[0][1]))
    document = payload['pdoc']
    if (payload['problemId'] != match[1] or document['pid'] != match[1]
            or document['domainId'] != 'noip2' or document['hidden'] is not False
            or payload['problemNumId'] != document['docId']
            or type(document['docId']) is not int or document['docId'] <= 0):
        raise ValueError('The BZOJ page and its public statement identity disagree.')
    source_title = document['title']
    declared = re.fullmatch(r'\[usaco(20\d\d)\s+(Oct|Nov|Dec|Jan|Feb|Mar|Open)\](.+)', source_title, re.I)
    year, label, division = edition(contest)
    canonical_label = next((value for key, value in MONTHS.items() if declared and key.casefold() == declared[2].casefold()), None)
    if not declared or (declared[1], canonical_label) != (year, label):
        raise ValueError('The BZOJ statement names a different USACO year or contest.')
    title = declared[3].strip()
    # This mirror adds a Chinese translation to some English titles. Keep it in
    # the output and allow only a trailing parenthetical containing CJK text.
    english_title = re.sub(r'\([^()]*[\u3400-\u9fff][^()]*\)$', '', title).strip()
    if normalized(english_title) != normalized(problem['title']):
        raise ValueError('The BZOJ statement title differs from the catalog problem.')
    if not any(m['problemId'] == problem['id'] for m in contest['problems']):
        raise ValueError('The historical source has no matching catalog membership.')
    content = document['content']
    if not isinstance(content, str) or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffd]', content):
        raise ValueError('The historical payload contains invalid text.')
    content = re.sub(r'\r+\n', '\n', content)
    if '\r' in content:
        raise ValueError('The historical payload has an unsupported line ending.')
    sections = re.split(r'(?m)^## ', content)
    if sections[0].strip() != '# ' + source_title or len(sections) < 3:
        raise ValueError('The published Markdown has an unexpected title or section structure.')
    pairs = [part.partition('\n') for part in sections[1:]]
    if pairs[0][0] != 'Description':
        raise ValueError('The historical statement must be the complete Description section.')
    description = pairs[0][2].strip('\n')
    return soup, document, match[1], year, label, division, pairs, description


def legacy_statement(parts, body, url, problem, contest, review_note):
    soup, document, native_id, year, label, division, pairs, description = parts
    source_title = document['title']
    if any(label not in description for label in ('INPUT FORMAT:', 'OUTPUT FORMAT:', 'SAMPLE INPUT', 'SAMPLE OUTPUT')):
        # Two early imports retain their original unnumbered English labels.
        if any(not re.search(r'(?m)^' + label + r'[ \t]*$', description)
               for label in ('Input', 'Output', 'Sample Input', 'Sample Output')):
            raise ValueError('The historical description lacks complete input, output or sample sections.')
    if re.search(r'!\[|<(?:img|svg|canvas|iframe|object|table)\b|\$|\\(?:frac|begin)\b', description, re.I):
        raise ValueError('The historical description has figures, tables or TeX needing separate review.')
    remaining = {}
    for heading, _, text in pairs[1:]:
        if heading in remaining:
            raise ValueError('The mirror repeats a statement section.')
        remaining[heading] = text.strip()
    expected_sections = {'Input', 'Output', 'Sample Input', 'Sample Output', 'Hint'}
    if set(remaining) not in (expected_sections, expected_sections | {'Source'}):
        raise ValueError('The mirror has additional source sections requiring placement review.')
    source_label = remaining.get('Source')
    if source_label and source_label.casefold() != division:
        raise ValueError('The source names a different USACO division.')
    for heading, text in remaining.items():
        if heading == 'Source':
            continue
        allowed = {PLACEHOLDER}
        if source_label:
            allowed.add(PLACEHOLDER + '\n' + source_label)
        if heading == 'Hint':
            allowed.add('N/A')
        if text not in allowed:
            raise ValueError('The mirror has non-placeholder content outside Description.')
    fragment = soup.select('[data-fragment-id="problem-description"]')
    if len(fragment) != 1 or fragment[0].select('img, svg, canvas, iframe, object, table'):
        raise ValueError('The visible BZOJ statement has unsupported media or ambiguous content.')
    heading = fragment[0].find('h2')
    if not heading or heading.get_text() != 'Description':
        raise ValueError('The visible Description heading differs from the payload.')
    prose = []
    for node in heading.next_siblings:
        if getattr(node, 'name', None) == 'h2':
            break
        prose.append(node.get_text(' ') if hasattr(node, 'get_text') else str(node))
    if normalized(''.join(prose)) != normalized(description):
        raise ValueError('The visible statement differs from its embedded original text.')
    text = source_title + '\n\nDescription\n\n' + description + '\n'
    if source_label:
        text += '\nSource\n\n' + source_label + '\n'
    binding = {'version': 1, 'source_url': url, 'source_sha256': digest(body),
        'native_problem_id': native_id, 'native_document_id': document['docId'],
        'native_title': source_title, 'description_sha256': digest(description),
        'source_text_sha256': digest(text), 'catalog_problem_id': problem['id'],
        'contest_id': contest['id'], 'catalog_year': year, 'contest_label': label,
        'division': division, 'source_division': source_label,
        'omitted_mirror_placeholders': {name: digest(value) for name, value in remaining.items() if name != 'Source'},
        'source_representation': 'preformatted original text in the published Markdown payload',
        'review_note': review_note}
    return text, binding


def source_statement(body, url, problem, contest, review_note):
    parts = source_parts(body, url, problem, contest, review_note)
    try:
        # Keep already published version-one bindings and native files stable.
        return legacy_statement(parts, body, url, problem, contest, review_note)
    except ValueError as error:
        if str(error) not in {
                'The historical description lacks complete input, output or sample sections.',
                'The source names a different USACO division.',
                'The visible statement differs from its embedded original text.'}:
            raise
    soup, document, native_id, year, label, division, pairs, description = parts
    sections = [(heading, value.strip('\n')) for heading, _, value in pairs]
    names = [name for name, _ in sections]
    expected = ['Description', 'Input', 'Output', 'Sample Input', 'Sample Output', 'Hint']
    if names not in (expected, expected + ['Source']):
        raise ValueError('The mirror has additional source sections requiring placement review.')
    values = dict(sections)
    source_label = values.get('Source', '').strip()
    source_division = source_label.casefold() if source_label.casefold() in {'bronze', 'silver', 'gold'} else None
    if source_division and source_division != division:
        raise ValueError('The source names a different USACO division.')
    placeholder_values = {'', PLACEHOLDER, PLACEHOLDER + '\n' + source_label}
    complete_description = (all(label in description for label in
        ('INPUT FORMAT:', 'OUTPUT FORMAT:', 'SAMPLE INPUT', 'SAMPLE OUTPUT')) or all(
            re.search(r'(?m)^' + label + r'[ \t]*$', description)
            for label in ('Input', 'Output', 'Sample Input', 'Sample Output')))
    omitted = {}
    if complete_description:
        for name, value in sections[1:]:
            if name == 'Source':
                continue
            if value.strip() not in placeholder_values | ({'N/A'} if name == 'Hint' else set()):
                raise ValueError('The mirror has non-placeholder content outside Description.')
            omitted[name] = digest(value.strip())
        selected = [sections[0]] + [pair for pair in sections if pair[0] == 'Source']
        profile = 'complete-description'
    else:
        if any(values[name].strip() in placeholder_values for name in expected[:-1]):
            raise ValueError('The historical statement lacks complete native input, output or samples.')
        selected = sections
        profile = 'native-sections'
    # These two profiles contain literal text, with no unhandled inline markup,
    # links, mathematics, images, or rich tables. Such sources need another adapter.
    for _, value in sections:
        if re.search(r'!\[|\[[^\]\n]+\]\(|<[/!a-z]|\$|\\(?:frac|begin)\b|```|~~~', value, re.I):
            raise ValueError('The historical statement has markup or media needing separate review.')
    fragments = soup.select('[data-fragment-id="problem-description"]')
    if len(fragments) != 1 or fragments[0].select('img, svg, canvas, iframe, object, table, a, math'):
        raise ValueError('The visible BZOJ statement has unsupported media or ambiguous content.')
    fragment = fragments[0]
    if [h.get_text() for h in fragment.find_all('h2')] != names:
        raise ValueError('The visible statement section order differs from the payload.')
    for heading, (name, value) in zip(fragment.find_all('h2'), sections, strict=True):
        nodes = []
        for node in heading.next_siblings:
            if getattr(node, 'name', None) == 'h2':
                break
            if hasattr(node, 'get_text'):
                # Markdown parses an original line such as "137. Count ..."
                # as a numbered list. Include the visible list marker when
                # comparing with the retained original payload, without
                # altering the literal source used for Markdown and PDF.
                node = BeautifulSoup(str(node), 'lxml')
                for ordered in node.select('ol'):
                    counter = int(ordered.get('start', 1))
                    for item in ordered.find_all('li', recursive=False):
                        counter = int(item.get('value', counter))
                        item.insert(0, str(counter) + '. ')
                        counter += 1
                nodes.append(node.get_text(' '))
            else:
                nodes.append(str(node))
        if normalized(''.join(nodes)) != normalized(value):
            raise ValueError('The visible statement differs from its embedded original text.')
    text = document['title'] + '\n' + ''.join('\n' + name + '\n\n' + value + '\n' for name, value in selected)
    language = 'zh' if len(re.findall(r'[\u3400-\u9fff]', description)) > len(re.findall('[A-Za-z]', description)) else 'en'
    binding = {'version': 2, 'source_url': url, 'source_sha256': digest(body),
        'native_problem_id': native_id, 'native_document_id': document['docId'],
        'native_title': document['title'], 'description_sha256': digest(description),
        'source_text_sha256': digest(text), 'catalog_problem_id': problem['id'],
        'contest_id': contest['id'], 'catalog_year': year, 'contest_label': label,
        'division': division, 'source_division': source_division, 'source_label': source_label,
        'source_section_sha256': {name: digest(value) for name, value in sections},
        'omitted_mirror_placeholders': omitted, 'language': language, 'profile': profile,
        'source_representation': 'preformatted original text in the published Markdown payload',
        'review_note': review_note}
    return text, binding


def verify_literal_pdf(document, text):
    """Check all characters and the original ASCII row and column geometry."""
    if len(document) != 1:
        raise ValueError('The literal historical statement must occupy one uninterrupted PDF page.')
    expected = [(row, [(column, char) for column, char in enumerate(line.expandtabs(8)) if not char.isspace()])
                for row, line in enumerate(text.splitlines()) if line.strip()]
    glyphs = []
    for block in document[0].get_text('rawdict')['blocks']:
        for line in block.get('lines', []):
            glyphs.extend(c for span in line['spans'] for c in span['chars'] if not c['c'].isspace())
    # PDF extraction can split one source row into several text blocks at a
    # tab or wide column gap. Group by baseline, then verify each ASCII glyph's
    # exact grid position below. CJK fallback fonts can have a shifted baseline.
    grouped = []
    for char in sorted(glyphs, key=lambda c: (c['origin'][1], c['origin'][0])):
        if not grouped or abs(grouped[-1][0] - char['origin'][1]) > 2:
            grouped.append((char['origin'][1], []))
        grouped[-1][1].append(char)
    actual = [sorted(chars, key=lambda c: c['origin'][0]) for _, chars in grouped]
    if len(actual) != len(expected):
        raise ValueError('The historical PDF changed the source line layout.')
    points, widths = [], []
    for chars, (row, source) in zip(actual, expected, strict=True):
        if ''.join(c['c'] for c in chars) != ''.join(c for _, c in source):
            raise ValueError('The historical PDF changed source characters or their line placement.')
        if any(not (document[0].rect + (-.1, -.1, .1, .1)).contains(fitz.Rect(c['bbox'])) for c in chars):
            raise ValueError('The historical PDF clipped a source character.')
        if any(ord(c) > 127 for _, c in source):
            continue
        for (column, _), char in zip(source, chars, strict=True):
            points.append((column, row, *char['origin']))
        widths.extend((b['origin'][0] - a['origin'][0]) / (cb[0] - ca[0])
                      for a, b, ca, cb in zip(chars, chars[1:], source, source[1:]))
    if not points or not widths:
        raise ValueError('The historical PDF lacks a verifiable ASCII grid.')
    width = median(widths)
    by_row = {}
    for column, row, x, y in points:
        by_row.setdefault(row, y)
    rows = sorted(by_row.items())
    height = median((b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(rows, rows[1:]))
    left = median(x - column * width for column, _, x, _ in points)
    top = median(y - row * height for _, row, _, y in points)
    if width <= 0 or height <= 0 or any(abs(x - left - column * width) > .08 or abs(y - top - row * height) > .08
                                       for column, row, x, y in points):
        raise ValueError('The historical PDF changed ASCII spaces, sample columns or line spacing.')
    return {'source_rows': len(text.splitlines()), 'ascii_character_width_pt': width, 'line_height_pt': height,
            'all_source_characters_and_line_breaks_verified': True}


def validate_review(output, prefix, review, problem, contests, problems):
    from corpus.sources.import_usaco_corpus_html import MARKDOWN, pandoc

    binding = review.get('source_binding') or {}
    if (review.get('source_family') != 'usaco-bzoj' or review.get('method') != 'markdown'
            or review.get('judge') != 'qoj' or review.get('assets') != []
            or review.get('issues') or review.get('contest_id') not in contests
            or review.get('judge_url') != problem['link'].get('qoj')):
        raise ValueError('The historical BZOJ statement has no valid catalog/source binding.')
    text, expected = source_statement(prefix.with_suffix('.html').read_bytes(), review['url'], problem,
                                      contests[review['contest_id']], binding.get('review_note', ''))
    if review.get('language') != expected.get('language', 'en'):
        raise ValueError('The historical statement language differs from its retained native text.')
    if binding != expected or review.get('locator') != {'selector': 'window.UiContextNew.pdoc.content',
            'description_sha256': expected['description_sha256'], 'source_text_sha256': expected['source_text_sha256']}:
        raise ValueError('The historical source payload or its selected statement changed.')
    markdown = prefix.with_suffix('.md').read_text()
    if markdown != literal_markdown(text):
        raise ValueError('The historical Markdown changed native text, samples or whitespace.')
    blocks = json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks']
    if len(blocks) != 1 or blocks[0]['t'] != 'CodeBlock' or blocks[0]['c'][1] != text.removesuffix('\n'):
        raise ValueError('The native statement is not retained as one literal Markdown block.')
    options = review.get('render_options')
    if options not in ({'include_title': False, 'preserve_preformatted': True},
                       {'include_title': False, 'preserve_preformatted': True, 'allow_wide_preformatted': True}):
        raise ValueError('The native historical source needs a literal PDF rendering.')
    with fitz.open(prefix.with_suffix('.pdf')) as document:
        return verify_literal_pdf(document, text)
