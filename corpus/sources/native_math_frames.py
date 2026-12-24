"""Keep native boxed MathML visible and verify its source-measured PDF borders."""

import json
import math

from bs4 import BeautifulSoup
import fitz

from corpus.sources.classic_bzoj_corpus_statements import digest, signature
from corpus.sources.native_source_layout import pages as source_pages

BOX_CSS = '''
.qoj-native-source menclose[notation="box"] { border: .06em solid currentColor; padding: .2em .3em; }
'''


def measure(browser, selected, renderer_css, *, before_first_print=False):
    native = BeautifulSoup(selected['lowered_html'], 'html5lib').select('menclose')
    if any(n.get('notation') != 'box' for n in native):
        raise ValueError('A different native enclosure notation needs a separate rendering profile.')
    with source_pages(browser, selected, renderer_css) as (pages, width):
        frames = pages[1].locator('.qoj-native-source menclose').evaluate_all('''nodes=>nodes.map(n=>{
            const r=n.getBoundingClientRect(),s=getComputedStyle(n);
            return {rect:[r.left,r.top,r.right,r.bottom],color:s.color,
                border_widths:[s.borderTopWidth,s.borderRightWidth,s.borderBottomWidth,s.borderLeftWidth].map(parseFloat),
                border_styles:[s.borderTopStyle,s.borderRightStyle,s.borderBottomStyle,s.borderLeftStyle],
                transform:s.transform,border_radius:s.borderRadius};})''')
        for node, frame in zip(native, frames, strict=True):
            if (frame['color'] != 'rgb(17, 17, 17)' or frame['border_styles'] != ['solid'] * 4
                    or frame['transform'] != 'none' or frame['border_radius'] != '0px'
                    or min(frame['border_widths']) <= 0):
                raise ValueError('The native box lacks a visible independently measurable border.')
            frame['MathML_node_sha256'] = digest(json.dumps(signature(node), ensure_ascii=False))
            frame['expected_PDF_rect_pt'] = [(v + 56) * .75 for v in frame['rect']]
        return {'lowered_HTML_sha256': digest(selected['lowered_html']),
            'Markdown_sha256': digest(selected['markdown']), 'renderer_CSS_sha256': digest(renderer_css),
            'browser_version': browser.version, 'width_css_px': width,
            'frames': frames, 'source_only_before_first_PDF_print': before_first_print,
            'print_margin_mm': 15, 'quantized_print_margin_css_px': 56}


def verify(document, selected, profile, renderer_css):
    if (len(document) != 1 or profile.get('source_only_before_first_PDF_print') is not True
            or profile['lowered_HTML_sha256'] != digest(selected['lowered_html'])
            or profile['Markdown_sha256'] != digest(selected['markdown'])
            or profile['renderer_CSS_sha256'] != digest(renderer_css)
            or profile['print_margin_mm'] != 15 or profile['quantized_print_margin_css_px'] != 56):
        raise ValueError('The source-only native box geometry binding changed.')
    native = BeautifulSoup(selected['lowered_html'], 'html5lib').select('menclose')
    if len(native) != len(profile['frames']):
        raise ValueError('A source-measured native formula box was lost or added.')
    fractions, samples, maximum_error, used = [], 0, 0, set()
    drawings = document[0].get_drawings()
    for node, frame in zip(native, profile['frames'], strict=True):
        if (node.get('notation') != 'box'
                or frame['MathML_node_sha256'] != digest(json.dumps(signature(node), ensure_ascii=False))
                or frame['expected_PDF_rect_pt'] != [(v + 56) * .75 for v in frame['rect']]
                or frame['border_styles'] != ['solid'] * 4 or frame['color'] != 'rgb(17, 17, 17)'
                or min(frame['border_widths']) <= 0):
            raise ValueError('An original MathML enclosure or its source-derived frame changed.')
        box = fitz.Rect(frame['expected_PDF_rect_pt'])
        if not document[0].rect.contains(box):
            raise ValueError('The PDF clips an original native formula box.')
        top, right, bottom, left = [v * .75 for v in frame['border_widths']]
        # MathML's border painting rounds both font metrics and device edges.
        # Permit two CSS pixels for that rounding, then require a complete
        # native-color vector rectangle with the independently known width.
        candidates = []
        for index, drawing in enumerate(drawings):
            if (index in used or drawing['type'] != 's' or len(drawing['items']) != 1
                    or drawing['items'][0][0] != 're' or drawing.get('stroke_opacity') != 1
                    or not drawing.get('color') or max(abs(c-17/255) for c in drawing['color']) > .001
                    or any(abs(drawing['width'] - v) > .02 for v in (top, right, bottom, left))):
                continue
            error = max(abs(a-b) for a, b in zip(box, drawing['rect'], strict=True))
            if error <= 1.5:
                candidates.append((index, drawing, error))
        if len(candidates) != 1:
            raise ValueError('The PDF lost, moved or duplicated a source-measured native formula box.')
        index, drawing, error = candidates[0]
        used.add(index)
        maximum_error = max(maximum_error, error)
        painted = drawing['rect']
        raster = document[0].get_pixmap(matrix=fitz.Matrix(4, 4), clip=painted + (-1, -1, 1, 1),
                                      colorspace=fitz.csRGB, alpha=False)
        data = raster.samples

        def dark(x, y):
            px, py = math.floor(x * 4) - raster.x, math.floor(y * 4) - raster.y
            if not (0 <= px < raster.width and 0 <= py < raster.height):
                return False
            index = py * raster.stride + px * raster.n
            return max(data[index:index + 3]) <= 64

        horizontal = max(2, math.ceil((painted.width - left - right) * 2))
        vertical = max(2, math.ceil((painted.height - top - bottom) * 2))
        edges = [
            [(painted.x0 + left + (painted.width-left-right) * (i+.5) / horizontal, painted.y0) for i in range(horizontal)],
            [(painted.x0 + left + (painted.width-left-right) * (i+.5) / horizontal, painted.y1) for i in range(horizontal)],
            [(painted.x0, painted.y0 + top + (painted.height-top-bottom) * (i+.5) / vertical) for i in range(vertical)],
            [(painted.x1, painted.y0 + top + (painted.height-top-bottom) * (i+.5) / vertical) for i in range(vertical)],
        ]
        for edge in edges:
            coverage = sum(dark(x, y) for x, y in edge) / len(edge)
            samples += len(edge)
            fractions.append(coverage)
            if coverage < .95:
                raise ValueError('The PDF lost or moved a source-measured native formula box border.')
    return {'native_MathML_boxes_checked': len(native), 'native_box_border_samples_checked': samples,
        'minimum_native_box_edge_dark_coverage': min(fractions, default=1),
        'maximum_source_box_vector_edge_error_pt': maximum_error,
        'native_box_vector_edge_tolerance_pt': 1.5,
        'original_MathML_enclosure_nodes_and_attributes_unchanged': True}
