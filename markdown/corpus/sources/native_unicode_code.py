"""Verify mixed-language code against native source glyph advances and literal rows."""

from statistics import median

from bs4 import Comment, NavigableString

from corpus.sources.classic_bzoj_corpus_statements import digest, visible
from corpus.sources.import_qoj_corpus_statements import PRE_GEOMETRY
from corpus.sources.qoj_corpus_statements import CSS
from corpus.sources.native_source_layout import pages as source_pages


def measure(browser, selection, *, before_first_print=False, renderer_css=None):
    css = CSS if renderer_css is None else renderer_css
    with source_pages(browser, selection, css) as (pages, width):
        before, after = [page.evaluate(PRE_GEOMETRY) for page in pages]
        if before != after:
            raise ValueError('Raw/MathML source code geometry differs before printing.')
        styles = pages[1].locator('.qoj-native-source pre').evaluate_all('''nodes=>nodes.map(n=>({
            box_x:n.getBoundingClientRect().x,box_y:n.getBoundingClientRect().y,
            line_height_css_px:parseFloat(getComputedStyle(n).lineHeight),
            font_size_css_px:parseFloat(getComputedStyle(n).fontSize),
            font_family:getComputedStyle(n).fontFamily,white_space:getComputedStyle(n).whiteSpace,
            tab_size:getComputedStyle(n).tabSize}))''')
        return {'source_Markdown_sha256': digest(selection['markdown']),
            'lowered_HTML_sha256': digest(selection['lowered_html']), 'renderer_CSS_sha256': digest(css),
            'browser_version': browser.version, 'width_css_px': width,
            'all_original_PRE_text_and_character_positions_identical': True,
            'blocks': [{'source': source, 'style': style} for source, style in zip(before, styles, strict=True)],
            'source_only_before_first_PDF_print': before_first_print}


def verify(document, selection, profile, *, renderer_css=None):
    css = CSS if renderer_css is None else renderer_css
    if len(document) != 1 or not document.is_pdf or document.needs_pass:
        raise ValueError('Native source code requires one bounded uninterrupted PDF page.')
    if (profile['source_Markdown_sha256'] != digest(selection['markdown'])
            or profile['lowered_HTML_sha256'] != digest(selection['lowered_html'])
            or profile['renderer_CSS_sha256'] != digest(css)
            or profile.get('all_original_PRE_text_and_character_positions_identical') is not True
            or profile.get('source_only_before_first_PDF_print') is not True):
        raise ValueError('The source-only Unicode code grid binding changed.')
    glyphs = []
    for block in document[0].get_text('rawdict')['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                for char in span['chars']:
                    glyphs.extend((c, char['origin'], span['size'], char['c']) for c in visible(char['c']))
    if ''.join(c for c, *_ in glyphs) != visible(selection['visible_text']):
        raise ValueError('The PDF changed original bundle text or its native paint order.')
    blocks, offset = [], 0
    for node in selection['code_projection'].descendants:
        if getattr(node, 'name', None) == 'pre':
            blocks.append((offset, node))
        if isinstance(node, NavigableString) and not isinstance(node, Comment):
            offset += len(visible(str(node)))
    checked, non_ascii, maximum_error = 0, 0, 0
    for (start, pre), original in zip(blocks, profile['blocks'], strict=True):
        source, style = original['source'], original['style']
        if (pre.get_text() != source['text'] or style['white_space'] != 'pre' or style['tab_size'] != '8'
                or style['line_height_css_px'] <= 0 or style['font_size_css_px'] <= 0):
            raise ValueError('The original source code text, tabs or line policy changed.')
        rows = [(r, c) for r, line in enumerate(source['text'].split('\n')) for c in line if visible(c)]
        positions = source['characters']
        if [c for _, c in rows] != [c for c, *_ in positions]:
            raise ValueError('The native source code character/row mapping changed.')
        units = [(row, normalized, position, original) for (row, original), position in zip(rows, positions, strict=True)
                 for normalized in visible(original)]
        actual = glyphs[start:start+len(units)]
        if (''.join(c for c, *_ in actual) != ''.join(c for _, c, _, _ in units)
                or any(source != original for (_, _, _, source), (*_, original) in zip(units, actual, strict=True))):
            raise ValueError('The PDF lost an original source code character.')
        left = median(xy[0] - position[1] * .75
                      for (_, xy, _, _), (_, _, position, _) in zip(actual, units, strict=True))
        if abs(left - (style['box_x'] + 56) * .75) > .395:
            raise ValueError('The PDF moved the source code horizontal origin.')
        by_row = {}
        for (row, c, position, original), (_, xy, size, _) in zip(units, actual, strict=True):
            error = abs(xy[0] - left - position[1] * .75)
            maximum_error = max(maximum_error, error)
            if error > .08 or abs(size - style['font_size_css_px'] * .75) > .03:
                raise ValueError('The PDF changed an independently measured source code advance or font size.')
            by_row.setdefault(row, []).append(xy[1])
            non_ascii += ord(original) > 127
        if any(max(ys)-min(ys) > .08 for ys in by_row.values()):
            raise ValueError('The PDF split one native code row across baselines.')
        baselines = sorted((r, median(ys)) for r, ys in by_row.items())
        pitch = style['line_height_css_px'] * .75
        for (ra, ya), (rb, yb) in zip(baselines, baselines[1:]):
            if round((yb-ya)/pitch) != rb-ra or abs((yb-ya)-pitch*(rb-ra)) > .7501:
                raise ValueError('The PDF changed native code rows or blank-line spacing.')
        checked += len(rows)
    return {'native_Unicode_code_blocks_checked': len(blocks), 'native_code_characters_position_checked': checked,
        'native_non_ASCII_code_characters_checked': non_ascii,
        'maximum_source_horizontal_advance_error_pt': maximum_error,
        'all_native_code_rows_and_blank_line_gaps_exact': True}

