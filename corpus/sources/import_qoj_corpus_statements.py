"""Import reviewed native QOJ HTML with exact legacy math and dependent assets."""

import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys
import time

from bs4 import BeautifulSoup
import fitz

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.sources.classic_bzoj_corpus_statements import signature
from corpus.sources.qoj_corpus_statements import CSS, FAMILY, RENDER_VERSION, SELECTOR, digest, statement, validate_review, verify_pdf
from corpus.sources.qoj_corpus_images import alpha_assets, preserve_alpha
from corpus.export_problem_corpus import catalog_records, json_text, read_json, write_file


PRE_GEOMETRY = '''() => [...document.querySelectorAll('.qoj-native-source pre')].map(pre => {
    const box=pre.getBoundingClientRect(),characters=[];
    const walker=document.createTreeWalker(pre,NodeFilter.SHOW_TEXT);
    let node;
    while(node=walker.nextNode()) {
        let offset=0;
        for(const character of node.data) {
            const range=document.createRange();
            range.setStart(node,offset);offset+=character.length;range.setEnd(node,offset);
            if(/\\s/u.test(character))continue;
            const r=range.getBoundingClientRect();
            characters.push([character,r.x-box.x,r.y-box.y,r.width,r.height]);
        }
    }
    return {text:pre.textContent,characters};
})'''


def render_statement(browser, selected, *, preview=None, retained_pdf=None, renderer_css=None, pdf_verifier=None):
    css = CSS if renderer_css is None else renderer_css
    converted = subprocess.run(['pandoc', '--from', 'gfm-tex_math_gfm', '--to', 'html', '--preserve-tabs'],
        input=selected['markdown'], text=True, capture_output=True, check=True)
    expected = BeautifulSoup(selected['markdown'], 'html5lib').select_one('.qoj-native-source')
    actual = BeautifulSoup(converted.stdout, 'html5lib').select_one('.qoj-native-source')
    if converted.stderr or not actual or signature(actual) != signature(expected):
        raise ValueError('GFM changed native source text, TeX, attributes or literal sample whitespace.')
    source = browser.new_page(java_script_enabled=False, offline=True, viewport={'width': 680, 'height': 1000})
    rendered = browser.new_page(java_script_enabled=False, offline=True, viewport={'width': 680, 'height': 1000})
    envelope = '<!doctype html><html lang="en"><head><meta charset="utf-8"><style>' + css + '</style></head><body>'
    try:
        source.set_content(envelope + converted.stdout + '</body></html>', wait_until='domcontentloaded', timeout=15000)
        rendered.set_content(envelope + selected['lowered_html'] + '</body></html>', wait_until='domcontentloaded', timeout=15000)
        urls = ['data:image/' + a['native_format'].lower() + ';base64,'
                + base64.b64encode(selected['asset_bytes'][a['path']]).decode() for a in selected['assets']]
        for page in (source, rendered):
            images = page.locator('.qoj-native-source img')
            if images.count() != len(urls):
                raise ValueError('The source or derived native statement lost a figure placement.')
            images.evaluate_all('(images,urls)=>images.forEach((image,i)=>{image.src=urls[i]})', urls)
            deadline = time.monotonic() + 15
            while not page.evaluate('''() => document.fonts.status==='loaded' &&
                [...document.querySelectorAll('.qoj-native-source img')].every(i=>i.complete&&i.naturalWidth)'''):
                if time.monotonic() >= deadline:
                    raise ValueError('Native fonts or source image bytes did not finish loading offline.')
                time.sleep(.05)
        width = max(680, source.evaluate('document.documentElement.scrollWidth'),
                    rendered.evaluate('document.documentElement.scrollWidth')) + 2
        if width * 25.4 / 96 + 30 > 4000:
            raise ValueError('The native statement exceeds the bounded PDF width.')
        for page in (source, rendered):
            page.set_viewport_size({'width': width, 'height': 1000})
        before, after = source.evaluate(PRE_GEOMETRY), rendered.evaluate(PRE_GEOMETRY)
        if len(before) != len(after):
            raise ValueError('The native sample or code block count changed.')
        error, characters = 0, 0
        for original, current in zip(before, after, strict=True):
            if original['text'] != current['text'] or len(original['characters']) != len(current['characters']):
                raise ValueError('The derived statement changed source sample text, tabs or line breaks.')
            for a, b in zip(original['characters'], current['characters'], strict=True):
                if a[0] != b[0]:
                    raise ValueError('The derived statement changed a literal sample character.')
                error = max(error, *(abs(x-y) for x, y in zip(a[1:], b[1:], strict=True)))
                characters += 1
        if error > .02:
            raise ValueError('The derived statement changed native sample character positions or spacing.')
        dimensions = rendered.locator('.qoj-native-source img').evaluate_all('(images)=>images.map(i=>[i.naturalWidth,i.naturalHeight])')
        if dimensions != [[a['native_width'], a['native_height']] for a in selected['assets']]:
            raise ValueError('The source images did not decode at their native dimensions.')
        formulas = selected['binding']['native_formulas']
        math = rendered.locator('.qoj-native-source math')
        if math.count() != len(formulas) or math.evaluate_all('(nodes)=>nodes.some(n=>!n.getBoundingClientRect().width||!n.getBoundingClientRect().height)'):
            raise ValueError('A native reference math tree was lost or is invisible.')
        actual_math = math.evaluate_all('(nodes)=>nodes.map(n=>n.outerHTML)')
        expected_math = BeautifulSoup(selected['lowered_html'], 'html5lib').select('.qoj-native-source math')
        for actual, expected in zip(actual_math, expected_math, strict=True):
            parsed = BeautifulSoup(actual, 'html5lib').select_one('math')
            if signature(parsed) != signature(expected):
                raise ValueError('Browser parsing changed a legacy reference MathML tree or its attributes.')
        height = rendered.evaluate('document.documentElement.scrollHeight') + 2
        if height * 25.4 / 96 + 30 > 4000:
            raise ValueError('The native statement exceeds the bounded PDF height.')
        if retained_pdf is None:
            pdf = rendered.pdf(width=f'{width*25.4/96+30}mm', height=f'{height*25.4/96+30}mm',
                margin={side:'15mm' for side in ('top','right','bottom','left')}, print_background=True)
        else:
            # Reconstruct source/GFM layout evidence independently while
            # preserving the exact already printed PDF for the checks below.
            pdf = retained_pdf
        if preview and alpha_assets(selected):
            write_file(preview.with_suffix('.browser.pdf'), pdf)
        pdf, alpha_proof = preserve_alpha(pdf, selected)
        required_data_proof = {}
        if selected.get('binding', {}).get('attachments'):
            from corpus.sources.native_usaco_required_data import embed_required_data
            pdf, required_data_proof = embed_required_data(pdf, selected)
        if preview:
            write_file(preview.with_suffix('.html'), rendered.content().encode())
            write_file(preview.with_suffix('.pdf'), pdf)
            rendered.screenshot(path=str(preview.with_suffix('.png')), full_page=True)
        witness = {'source_DOM_sha256': selected['binding']['native_DOM_sha256'],
            'native_GFM_DOM_and_sample_geometry_match': True,
            'native_sample_blocks_checked': len(before), 'native_sample_characters_position_checked': characters,
            'maximum_native_sample_geometry_error_px': error,
            'reference_MathML_formulas_checked': len(formulas),
            'all_reference_MathML_nodes_and_attributes_unchanged_in_browser': True,
            'page_width_css_px': width, 'page_height_css_px': height,
            'browser_version': browser.version,
            'source_and_print_sample_font_environment_shared': True, **alpha_proof, **required_data_proof}
        if retained_pdf is not None:
            witness['retained_PDF_bytes_independently_verified_without_reprinting'] = True
        if renderer_css is not None:
            witness['family_renderer_CSS_sha256'] = digest(css)
    finally:
        source.close()
        rendered.close()
    with fitz.open(stream=pdf) as document:
        try:
            witness.update((verify_pdf if pdf_verifier is None else pdf_verifier)(document, selected))
        except ValueError as error:
            if preview:
                write_file(preview.with_suffix('.failure.json'), json_text({
                    'error': str(error),
                    'expected_native_links': [a['href'] for p in selected['native_parts'] for a in p.select('a[href]')],
                    'actual_PDF_links': [{'kind': link['kind'], 'uri': link.get('uri'),
                        'bbox': list(link['from'])} for p in document for link in p.get_links()],
                }).encode())
            raise
    return pdf, witness


def import_task(output, browser, spec, contests, problems, *, preview=None, retained_pdf=None):
    problem, contest = problems[spec['problem_id']], contests[spec['contest_id']]
    selected = statement(output, spec, problem, contest, contests, problems)
    prefix = output / 'inputs/judge-statements' / problem['id'] / 'statement'
    if prefix.with_suffix('.json').exists():
        raise ValueError('A reviewed source receipt already exists; reconcile its retained evidence before another import.')
    if not isinstance(spec.get('issues'), list) or any(not isinstance(i,str) or not i for i in spec['issues']):
        raise ValueError('Each import requires an explicit completeness issues list.')
    if selected['binding'].get('source_status') == 'publisher-reconstruction' and not spec['issues']:
        raise ValueError('A reconstructed source retains its missing-original-statement completeness issue.')
    pdf, witness = render_statement(browser, selected, preview=preview, retained_pdf=retained_pdf)
    binding = selected['binding']
    parts = {'html': selected['body'], 'md': selected['markdown'].encode(), 'pdf': pdf}
    review = {'contest_id': contest['id'], 'url': spec['url'], 'judge': 'qoj',
        'judge_url': problem['link']['qoj'], 'method': 'html', 'language': 'en',
        'source_family': selected.get('source_family', FAMILY), 'source_binding': binding,
        'locator': selected.get('locator', {'selector': SELECTOR, 'native_problem_id': binding['native_problem_id']}),
        'assets': selected['assets'], 'issues': spec['issues'], 'render_version': binding['version'],
        'renderer_CSS_sha256': digest(CSS), 'visual_review': witness,
        **{ext+'_sha256':digest(body) for ext,body in parts.items()}}
    for family, contents in [('assets', selected['asset_bytes']), ('attachments', selected['attachment_bytes'])]:
        for relative, body in contents.items():
            target = (output / 'problems' / relative).resolve()
            if not target.is_relative_to((output / family).resolve()):
                raise ValueError('A native source asset escapes its corpus directory.')
            write_file(target, body, keep=True)
    for extension, body in parts.items():
        write_file(prefix.with_suffix('.'+extension), body)
    write_file(prefix.with_suffix('.json'), json_text(review).encode())
    checked = validate_review(output, prefix, review, problem, contests, problems)
    return {'status': 'partial' if spec['issues'] else 'checked', 'geometry': checked,
        'reference_MathML_formulas_checked': len(binding['native_formulas']),
        'native_image_placements': len(selected['assets']), 'dependent_archives': len(binding['attachments']),
        'pdf_sha256': review['pdf_sha256']}


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', type=Path, required=True)
    parser.add_argument('--bindings', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--previews', type=Path)
    args = parser.parse_args()
    contests, problems, _ = catalog_records(read_json(args.catalog), set())
    results = []
    with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
        for spec in read_json(args.bindings):
            result = import_task(args.output.resolve(), browser, spec, contests, problems,
                preview=args.previews / spec['problem_id'] if args.previews else None)
            results.append({'problem_id':spec['problem_id'], **result})
            print(spec['problem_id'], result, flush=True)
    print(json.dumps({'processed':len(results),'results':results},ensure_ascii=False,indent=4))


if __name__ == '__main__':
    main()
