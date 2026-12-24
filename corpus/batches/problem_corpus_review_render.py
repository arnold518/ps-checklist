"""Render native SVG figures through pinned raster references for review only.

Original Markdown and SVG assets are untouched. Browser-native SVG dimensions
control preview layout; 4x reference PNGs pass the existing PDF figure checks.
"""
import base64
import copy
import hashlib
import json
from pathlib import Path

from corpus.export_problem_corpus import write_file
from corpus.sources.import_usaco_corpus_html import (
    HTML, MARKDOWN, comparable, expand_html_blocks, pandoc, render_pdf as legacy_render_pdf,
)
from corpus.problem_corpus_pipeline import save


def expand_preview_images(node):
    """Recover Pandoc's attributed inline images inside Markdown table cells."""
    if isinstance(node,list):return [expand_preview_images(child) for child in node]
    if not isinstance(node,dict):return node
    if node.get('t')=='RawInline' and node['c'][0]=='html' and node['c'][1].lstrip().startswith('<img '):
        blocks=json.loads(pandoc(node['c'][1],HTML,'json'))['blocks']
        if (len(blocks)==1 and blocks[0]['t'] in ('Plain','Para') and len(blocks[0]['c'])==1
                and blocks[0]['c'][0]['t']=='Image'):
            return blocks[0]['c'][0]
    return {key:expand_preview_images(child) for key,child in node.items()}


def render_pdf(browser, title, markdown, assets, language='en', *,
               evidence_dir=None, renderer_info=None, **kwargs):
    document = json.loads(pandoc(markdown, MARKDOWN, 'json'))
    updated, references, preview_assets = copy.deepcopy(document), {}, dict(assets)
    page = None

    def replace(node):
        nonlocal page
        if isinstance(node, list):
            for child in node:
                replace(child)
        elif isinstance(node, dict):
            if node.get('t') == 'Image' and node['c'][2][0].lower().endswith('.svg'):
                url = node['c'][2][0]
                if url not in references:
                    if page is None:
                        page = browser.new_page(offline=True)
                    source = assets[url]['data']
                    rendered = page.evaluate('''async ({src}) => {
                        const image = new Image();
                        const loaded = new Promise((resolve, reject) => {
                            image.onload = resolve; image.onerror = reject;
                        });
                        image.src = src; await loaded;
                        const width = image.naturalWidth, height = image.naturalHeight;
                        if (!width || !height || width * height * 16 > 40000000)
                            throw new Error("Unsupported SVG reference dimensions");
                        const canvas = document.createElement("canvas");
                        canvas.width = width * 4; canvas.height = height * 4;
                        const context = canvas.getContext("2d");
                        context.scale(4, 4);
                        context.drawImage(image, 0, 0, width, height);
                        return {width, height, png: canvas.toDataURL("image/png").split(",")[1]};
                    }''', {'src': 'data:image/svg+xml;base64,'+base64.b64encode(source).decode()})
                    png = base64.b64decode(rendered.pop('png'))
                    fingerprint = hashlib.sha256(png).hexdigest()
                    target = '__svg_preview__/'+fingerprint+'.png'
                    preview_assets[target] = {'data': png}
                    references[url] = {**rendered, 'source_svg_sha256': hashlib.sha256(source).hexdigest(),
                        'preview_png_sha256': fingerprint, 'target': target, 'scale': 4}
                    if evidence_dir is not None:
                        write_file(Path(evidence_dir)/'svg-preview-rasters'/(fingerprint+'.png'), png)
                reference = references[url]
                node['c'][2][0] = reference['target']
                attrs = node['c'][0][2]
                if not any(name == 'width' for name, value in attrs):
                    attrs.append(['width', str(reference['width'])+'px'])
            else:
                for child in node.values():
                    replace(child)

    try:
        replace(updated)
    finally:
        if page is not None:
            page.close()
    if not references:
        return legacy_render_pdf(browser, title, markdown, assets, language,
                                 renderer_info=renderer_info, **kwargs)
    preview = pandoc(json.dumps(updated), 'json', MARKDOWN)
    parsed = expand_preview_images(expand_html_blocks(json.loads(pandoc(preview, MARKDOWN, 'json'))))

    def without_image_rendering(value):
        if isinstance(value, list):
            return [without_image_rendering(child) for child in value]
        if not isinstance(value, dict):
            return value
        if value.get('t') == 'Image':
            return {'t': 'Image', 'c': [['', [], []], value['c'][1], ['preview-image', '']]}
        if value.get('t') == 'Math':
            # GFM's writer removes the outer newlines around display math.
            # Keep all interior TeX, including text-mode whitespace, exact.
            return {'t': 'Math', 'c': [value['c'][0], value['c'][1].strip()]}
        return {key: without_image_rendering(child) for key, child in value.items()}

    if comparable(without_image_rendering(document['blocks']), from_html=False) != comparable(
            without_image_rendering(parsed['blocks']), from_html=False):
        raise ValueError('SVG preview conversion changed prose, math, code or figure placement.')
    result = legacy_render_pdf(browser, title, preview, preview_assets, language,
                               renderer_info=renderer_info, **kwargs)
    proof = {'mode': 'native-SVG-to-4x-preview-PNG-at-native-layout-width',
             'original_Markdown_and_SVG_assets_unchanged': True,
             'prose_math_code_and_figure_placement_AST_unchanged': True,
             'AST_comparison_ignores_outer_math_whitespace_and_image_render_attributes': True,
             'references': references}
    if renderer_info is not None:
        renderer_info['figure_preview'] = proof
    if evidence_dir is not None:
        save(Path(evidence_dir)/'svg-preview-evidence.json', proof)
    return result
