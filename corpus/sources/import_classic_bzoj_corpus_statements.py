"""Import separately reviewed historical statements from a pinned classic archive."""

import argparse
import base64
import hashlib
import html
import json
from pathlib import Path
import subprocess
import sys
import time

import fitz

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.sources.classic_bzoj_corpus_statements import (
    CSS, FAMILY, RENDER_VERSION, SELECTOR, digest, statement, validate_review, verify_pdf,
)
from corpus.export_problem_corpus import catalog_records, json_text, read_json, write_file


DOM_STATE = '''selectors => {
    const parts = selectors.map(s => document.querySelector(s));
    if (parts.some(p => !p)) throw new Error('Missing native source part');
    const signature = node => {
        if (node.nodeType === Node.TEXT_NODE) return node.data;
        if (node.nodeType !== Node.ELEMENT_NODE) return null;
        const attributes = [...node.attributes].map(a => [a.name,
            a.name === 'class' ? a.value.trim().split(/\\s+/).join(' ') : a.value]).sort((a,b) => a[0].localeCompare(b[0]));
        return [node.localName, attributes, [...node.childNodes].map(signature).filter(x => x !== null)];
    };
    const samples = parts.flatMap(part => [...part.querySelectorAll('pre, .classic-native-ascii')]).map(pre => {
        const box = pre.getBoundingClientRect(), characters = [];
        const walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT);
        let node;
        while (node = walker.nextNode()) {
            let offset = 0;
            for (const char of node.data) {
                const range = document.createRange();
                range.setStart(node, offset); offset += char.length; range.setEnd(node, offset);
                if (/\\s/u.test(char)) continue;
                const rect = range.getBoundingClientRect();
                characters.push([char, rect.x-box.x, rect.y-box.y, rect.width, rect.height]);
            }
        }
        return {kind: pre.matches('pre') ? 'sample' : 'literal-ascii', text: pre.textContent, characters};
    });
    return {parts: parts.map(signature), samples};
}'''


def render_statement(browser, selected, *, preview=None):
    """Compare original HTML and Markdown in Chromium before printing."""
    converted = subprocess.run(['pandoc', '--from', 'gfm-tex_math_gfm', '--to', 'html', '--preserve-tabs'],
                               input=selected['markdown'], text=True, capture_output=True, check=True)
    if converted.stderr:
        raise ValueError('Pandoc reported a native HTML Markdown conversion problem.')
    source = browser.new_page(java_script_enabled=False, offline=True, viewport={'width': 680, 'height': 1000})
    rendered = browser.new_page(java_script_enabled=False, offline=True, viewport={'width': 680, 'height': 1000})
    selectors = ['.content-header > .container', 'section.content-inner .card-inner']
    target_selectors = ['.classic-bzoj-source > .container', '.classic-bzoj-source > .card-inner']
    data_urls = [f'data:image/{a["native_format"].lower()};base64,' +
                 base64.b64encode(selected['asset_bytes'][a['path']]).decode() for a in selected['assets']]
    try:
        source.set_content(selected['body'].decode('utf-8-sig'), wait_until='domcontentloaded', timeout=15000)
        # add_style_tag waits for an onload callback, which does not run when
        # source JavaScript is disabled. Insert the local CSS synchronously.
        source.evaluate('''css => {
            const style = document.createElement('style');
            style.textContent = css; document.head.appendChild(style);
        }''', CSS)
        source.evaluate('''() => {
            for (const node of document.body.children) if (node.tagName !== 'MAIN') node.style.display = 'none';
        }''')
        source.evaluate('''({selectors, reviews}) => {
            for (const review of reviews) {
                const matches = [];
                for (const selector of selectors) {
                    const walker = document.createTreeWalker(document.querySelector(selector), NodeFilter.SHOW_TEXT);
                    let node;
                    while (node = walker.nextNode()) if (node.data.includes(review.text)) matches.push(node);
                }
                if (matches.length !== 1 || matches[0].data.split(review.text).length !== 2)
                    throw new Error('Ambiguous original literal ASCII range');
                const [before, after] = matches[0].data.split(review.text);
                const span = document.createElement('span'); span.className = 'classic-native-ascii';
                span.textContent = review.text;
                matches[0].replaceWith(...(before ? [document.createTextNode(before)] : []), span,
                    ...(after ? [document.createTextNode(after)] : []));
            }
        }''', {'selectors': selectors, 'reviews': selected['binding'].get('literal_layout_reviews', [])})
        rendered.set_content('<!doctype html><html lang="' + html.escape(selected['binding']['native_document_language'], quote=True) +
                             '"><meta charset="utf-8"><style>' + CSS + '</style><body>' + converted.stdout + '</body></html>',
                             wait_until='domcontentloaded', timeout=15000)
        for page, parts in [(source, selectors), (rendered, target_selectors)]:
            images = page.locator(','.join(parts)).locator('img')
            if images.count() != len(data_urls):
                raise ValueError('The original or Markdown source lost a native figure placement.')
            images.evaluate_all('(images, urls) => images.forEach((image, i) => {image.src = urls[i]})', data_urls)
            # Keep source scripts disabled and bound offline font/image waits.
            deadline = time.monotonic() + 15
            while not page.evaluate('''() => document.fonts.status === 'loaded' &&
                    [...document.querySelectorAll('.card-inner img')].every(i => i.complete && i.naturalWidth)'''):
                if time.monotonic() >= deadline:
                    raise ValueError('The native fonts or figures did not finish loading offline.')
                time.sleep(.05)
        width = max(680, source.evaluate('document.documentElement.scrollWidth'),
                    rendered.evaluate('document.documentElement.scrollWidth')) + 2
        if width * 25.4 / 96 + 30 > 4000:
            raise ValueError('The native statement exceeds the bounded PDF width.')
        for page in (source, rendered):
            page.set_viewport_size({'width': width, 'height': 1000})
        before = source.evaluate(DOM_STATE, selectors)
        after = rendered.evaluate(DOM_STATE, target_selectors)
        if before['parts'] != after['parts']:
            raise ValueError('The native and Markdown browser DOM differ, including styles or literal whitespace.')
        if len(before['samples']) != len(after['samples']):
            raise ValueError('The native and Markdown sample-block counts differ.')
        maximum_error, characters, ascii_characters = 0, 0, 0
        literal_columns = []
        for original, current in zip(before['samples'], after['samples'], strict=True):
            if original['text'] != current['text'] or len(original['characters']) != len(current['characters']):
                raise ValueError('A native sample changed its exact text, tabs or newlines.')
            for a, b in zip(original['characters'], current['characters'], strict=True):
                if a[0] != b[0]:
                    raise ValueError('A native sample changed its characters.')
                maximum_error = max(maximum_error, *(abs(x-y) for x, y in zip(a[1:], b[1:], strict=True)))
                if original['kind'] == 'sample':
                    characters += 1
                else:
                    ascii_characters += 1
            if original['kind'] == 'literal-ascii':
                positions = [(row, column, char) for row, line in enumerate(original['text'].expandtabs(8).split('\n'))
                             for column, char in enumerate(line) if not char.isspace()]
                actual = original['characters']
                if [p[2] for p in positions] != [p[0] for p in actual]:
                    raise ValueError('Literal ASCII characters differ from their source rows/columns.')
                # Range widths are rounded independently at 1/64 px. Fit the
                # cell advance from all source columns so that rounding does
                # not accumulate across a long, otherwise exact ASCII row.
                mean_column = sum(p[1] for p in positions) / len(positions)
                mean_row = sum(p[0] for p in positions) / len(positions)
                mean_x = sum(p[1] for p in actual) / len(actual)
                mean_y = sum(p[2] for p in actual) / len(actual)
                columns = sum((p[1]-mean_column)**2 for p in positions)
                rows = sum((p[0]-mean_row)**2 for p in positions)
                if not columns or not rows:
                    raise ValueError('The literal ASCII region lacks independently verifiable rows and columns.')
                advance = sum((position[1]-mean_column)*(point[1]-mean_x)
                              for position, point in zip(positions, actual, strict=True)) / columns
                height = sum((position[0]-mean_row)*(point[2]-mean_y)
                             for position, point in zip(positions, actual, strict=True)) / rows
                left, top = mean_x - mean_column*advance, mean_y - mean_row*height
                error = max(max(abs(p[1]-left-column*advance), abs(p[2]-top-row*height))
                            for (row, column, _), p in zip(positions, actual, strict=True))
                if advance <= 0 or height <= 0 or error > .03:
                    raise ValueError('The original literal ASCII columns or line spacing were not preserved.')
                literal_columns.append({'characters': len(actual), 'column_advance_px': advance,
                                        'line_height_px': height, 'maximum_column_error_px': error})
        if maximum_error > .02:
            raise ValueError('A native sample changed its relative character positions or spacing.')
        dimensions = rendered.locator('.classic-bzoj-source img').evaluate_all(
            '(images) => images.map(i => [i.naturalWidth,i.naturalHeight,i.complete])')
        if dimensions != [[a['native_width'], a['native_height'], True] for a in selected['assets']]:
            raise ValueError('A source figure did not decode at its native dimensions.')
        height = rendered.evaluate('document.documentElement.scrollHeight') + 2
        paper = {'width': f'{width * 25.4 / 96 + 30}mm', 'height': f'{height * 25.4 / 96 + 30}mm'}
        if height * 25.4 / 96 + 30 > 4000:
            raise ValueError('The native statement exceeds the bounded PDF height.')
        pdf = rendered.pdf(**paper, margin={side: '15mm' for side in ('top', 'right', 'bottom', 'left')},
                           print_background=True)
        if preview:
            preview.parent.mkdir(parents=True, exist_ok=True)
            write_file(preview.with_suffix('.html'), rendered.content().encode())
            rendered.screenshot(path=str(preview.with_suffix('.png')), full_page=True)
        witness = {'source_DOM_sha256': selected['binding']['native_DOM_sha256'],
            'browser_native_and_Markdown_DOM_sha256': digest(json.dumps(before['parts'], ensure_ascii=False)),
            'source_and_Markdown_DOM_and_preformatted_geometry_match': True,
            'native_sample_blocks_checked': sum(s['kind'] == 'sample' for s in before['samples']),
            'native_sample_characters_position_checked': characters,
            'literal_ASCII_characters_position_checked': ascii_characters,
            'literal_ASCII_column_geometry': literal_columns,
            'maximum_native_sample_geometry_error_px': maximum_error,
            'page_width_css_px': width, 'page_height_css_px': height,
            'source_and_Markdown_browser_font_environment_shared': True,
            'browser_version': browser.version,
            'source_references_and_native_styles_preserved': True}
    finally:
        source.close()
        rendered.close()
    with fitz.open(stream=pdf) as document:
        witness.update(verify_pdf(document, selected))
    return pdf, witness


def import_task(output, browser, spec, contests, problems, *, preview=None):
    problem, contest = problems[spec['problem_id']], contests[spec['contest_id']]
    selected = statement(output, spec, problem, contest, contests, problems)
    prefix = output / 'inputs/judge-statements' / problem['id'] / 'statement'
    if prefix.with_suffix('.json').exists():
        raise ValueError('A native statement already exists; reconcile the retained review before another import.')
    issues = spec.get('issues')
    if not isinstance(issues, list) or any(not isinstance(i, str) or not i for i in issues):
        raise ValueError('An import needs its explicit completeness issues, including an empty list only after review.')
    if selected['binding'].get('raster_text_sections') and not issues:
        raise ValueError('Native raster text still needs an editable Markdown transcription review.')
    pdf, witness = render_statement(browser, selected, preview=preview)
    parts = {'html': selected['body'], 'md': selected['markdown'].encode(), 'pdf': pdf}
    binding = selected['binding']
    review = {'contest_id': contest['id'], 'url': selected['url'], 'judge': 'qoj',
        'judge_url': problem['link']['qoj'], 'method': 'html', 'language': binding['language'],
        'source_family': FAMILY, 'source_binding': binding,
        'locator': {'selector': SELECTOR, 'native_problem_id': binding['native_problem_id'],
                    'revision': binding['repository']['revision'], 'file': binding['file']},
        'assets': selected['assets'], 'issues': issues, 'render_version': RENDER_VERSION,
        'renderer_CSS_sha256': digest(CSS),
        'visual_review': witness,
        **{extension + '_sha256': digest(body) for extension, body in parts.items()}}
    for asset in selected['assets']:
        write_file(output / 'assets' / Path(asset['path']).name, selected['asset_bytes'][asset['path']], keep=True)
    for extension, body in parts.items():
        write_file(prefix.with_suffix('.' + extension), body)
    write_file(prefix.with_suffix('.json'), json_text(review).encode())
    checked = validate_review(output, prefix, review, problem, contests, problems)
    return {'status': 'partial' if issues else 'checked', 'geometry': checked,
            'sample_characters_position_checked': witness['native_sample_characters_position_checked'],
            'literal_ASCII_characters_position_checked': witness['literal_ASCII_characters_position_checked'],
            'pdf_sha256': review['pdf_sha256'], 'native_image_placements': len(selected['assets'])}


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--bindings', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--previews', type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    contests, problems, _ = catalog_records(read_json(args.catalog), set())
    results = []
    with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
        for spec in read_json(args.bindings):
            result = import_task(output, browser, spec, contests, problems,
                preview=args.previews / spec['problem_id'] if args.previews else None)
            results.append({'problem_id': spec['problem_id'], **result})
            print(spec['problem_id'], result, flush=True)
    print(json.dumps({'processed': len(results), 'results': results}, ensure_ascii=False, indent=4))


if __name__ == '__main__':
    main()
