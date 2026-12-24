"""Verify every PDF link fragment against independently measured native line boxes."""

import json
import math

from bs4 import BeautifulSoup

from corpus.sources.classic_bzoj_corpus_statements import digest, signature
from corpus.sources.qoj_corpus_statements import CSS, verify_pdf as verify_native_pdf
from corpus.sources.native_source_layout import pages as source_pages


def measure(browser, selected, *, renderer_css=None, before_first_print=False, print_page_width_pt=None,
            math_link_fragments=False):
    css = CSS if renderer_css is None else renderer_css
    with source_pages(browser, selected, css) as (pages, width):
        context = {}
        if print_page_width_pt is not None:
            nominal = width * .75 + 30 * 72 / 25.4
            if not math.isfinite(print_page_width_pt) or abs(print_page_width_pt - nominal) > .75:
                raise ValueError('The print layout context changed the independently bounded source paper width.')
            content_width = print_page_width_pt / .75 - 112
            pages[1].set_viewport_size({'width': math.ceil(content_width), 'height': 1000})
            pages[1].evaluate('width=>document.documentElement.style.width=width+"px"', content_width)
            context = {'print_page_width_pt': print_page_width_pt,
                'print_content_width_css_px': content_width,
                'layout_context': 'source-reflow-at-print-content-width',
                'paper_format_rounding_tolerance_pt': .75}
        anchors = pages[1].locator('.qoj-native-source a[href]').evaluate_all('''nodes =>
            nodes.map(a=>({href:a.getAttribute('href'),text:a.textContent,
                rects:[...a.getClientRects()].map(r=>[r.left,r.top,r.right,r.bottom])}))''')
        native = [(a['href'], a.get_text()) for part in selected['native_parts'] for a in part.select('a[href]')]
        if [(a['href'], a['text']) for a in anchors] != native:
            raise ValueError('The browser changed a native source link or its original text.')
        if any(not a['rects'] or not a['href'].startswith(('https://', 'http://')) for a in anchors):
            raise ValueError('A native source link lacks visible HTTP/HTTPS line boxes.')
        if math_link_fragments:
            extra = pages[1].locator('.qoj-native-source a[href]').evaluate_all('''anchors=>anchors.map(a=>{
                const maths=[...a.querySelectorAll('math')];
                if(maths.length>1)throw Error('Multiple linked math roots require another profile');
                if(!maths.length)return [];
                const math=maths[0],tokens=[...math.children];
                if(tokens.some(n=>!['mi','mo','mn'].includes(n.localName)||n.children.length))
                    throw Error('Linked non-token MathML requires another profile');
                const rect=r=>[r.left,r.top,r.right,r.bottom];
                const result=[{tag:'math',kind:'node-box',text:math.textContent,rect:rect(math.getBoundingClientRect())}];
                for(const n of tokens){
                    result.push({tag:n.localName,kind:'node-box',text:n.textContent,rect:rect(n.getBoundingClientRect())});
                    const range=document.createRange();range.selectNodeContents(n);
                    result.push({tag:n.localName,kind:'text-box',text:n.textContent,rect:rect(range.getBoundingClientRect())});
                }
                return result;
            })''')
            source_anchors = [a for part in selected['native_parts'] for a in part.select('a[href]')]
            for anchor, fragments, original in zip(anchors, extra, source_anchors, strict=True):
                if fragments:
                    anchor['math_link_fragments'] = fragments
                    anchor['native_math_link_tree_sha256'] = digest(json.dumps(signature(original.select_one('math')), ensure_ascii=False))
                    anchor['expected_math_PDF_rects_pt'] = [[(v+56)*.75 for v in f['rect']] for f in fragments]
        for anchor in anchors:
            anchor['expected_PDF_rects_pt'] = [[(v + 56) * .75 for v in rect] for rect in anchor['rects']]
        return {'lowered_HTML_sha256': digest(selected['lowered_html']),
            'Markdown_sha256': digest(selected['markdown']), 'renderer_CSS_sha256': digest(css),
            'browser_version': browser.version, 'width_css_px': width,
            'height_css_px': pages[1].evaluate('document.documentElement.scrollHeight') + 2,
            'print_margin_mm': 15, 'quantized_print_margin_css_px': 56,
            'edge_tolerance_pt': .395, 'anchors': anchors,
            'source_only_before_first_PDF_print': before_first_print, **context}


def verify(document, selected, profile, *, renderer_css=None):
    css = CSS if renderer_css is None else renderer_css
    if (profile['lowered_HTML_sha256'] != digest(selected['lowered_html'])
            or profile['Markdown_sha256'] != digest(selected['markdown'])
            or profile['renderer_CSS_sha256'] != digest(css)
            or profile['edge_tolerance_pt'] != .395
            or profile['quantized_print_margin_css_px'] != 56
            or profile['print_margin_mm'] != 15):
        raise ValueError('The independently measured native link geometry binding changed.')
    if profile.get('layout_context') == 'source-reflow-at-print-content-width':
        page_width = profile['print_page_width_pt']
        nominal = profile['width_css_px'] * .75 + 30 * 72 / 25.4
        if (len(document) != 1 or document[0].rect.width != page_width
                or not math.isfinite(page_width) or abs(page_width-nominal) > .75
                or profile['paper_format_rounding_tolerance_pt'] != .75
                or profile['print_content_width_css_px'] != page_width / .75 - 112):
            raise ValueError('The native link proof changed its bounded print-page layout context.')
    native = [(a['href'], a.get_text()) for part in selected['native_parts']
              for a in part.select('a[href]')]
    if native != [(a['href'], a['text']) for a in profile['anchors']]:
        raise ValueError('A native source link or its text changed after geometry measurement.')
    expected = []
    native_anchors = [a for part in selected['native_parts'] for a in part.select('a[href]')]
    extra_math = 0
    for anchor, native_anchor in zip(profile['anchors'], native_anchors, strict=True):
        boxes = [[(value + 56) * .75 for value in rect] for rect in anchor['rects']]
        if not boxes or boxes != anchor['expected_PDF_rects_pt']:
            raise ValueError('The native link boxes no longer derive from source CSS coordinates.')
        # Whitespace before an inline child can create a zero-width DOM line
        # box. It has no clickable area and Chromium emits no PDF annotation.
        painted = [box for box in boxes if box[2] > box[0] and box[3] > box[1]]
        if not painted:
            raise ValueError('A native source anchor has no positive-area line box.')
        expected.extend((anchor['href'], box) for box in painted)
        if fragments := anchor.get('math_link_fragments'):
            maths = native_anchor.select('math')
            if (len(maths) != 1 or anchor['native_math_link_tree_sha256'] != digest(json.dumps(signature(maths[0]), ensure_ascii=False))
                    or any(n.name not in ('mi', 'mo', 'mn') or n.find(recursive=False)
                           for n in maths[0].find_all(recursive=False))):
                raise ValueError('The original linked token-only MathML tree changed.')
            shape = [('math', 'node-box', maths[0].get_text())]
            for token in maths[0].find_all(recursive=False):
                shape.extend((token.name, kind, token.get_text()) for kind in ('node-box', 'text-box'))
            if shape != [(f['tag'], f['kind'], f['text']) for f in fragments]:
                raise ValueError('A linked MathML node or text annotation fragment changed.')
            boxes = [[(v+56)*.75 for v in f['rect']] for f in fragments]
            if boxes != anchor['expected_math_PDF_rects_pt'] or any(b[2] <= b[0] or b[3] <= b[1] for b in boxes):
                raise ValueError('A linked MathML annotation is not derived from positive source geometry.')
            expected.extend((anchor['href'], box) for box in boxes)
            extra_math += len(boxes)
    if len(document) != 1:
        raise ValueError('Native inline links require one bounded uninterrupted PDF page.')
    actual = document[0].get_links()
    if len(expected) != len(actual):
        raise ValueError('The PDF lost or added a native inline link fragment.')
    error = 0
    for (uri, box), link in zip(expected, actual, strict=True):
        if link['kind'] != 2 or link.get('uri') != uri:
            raise ValueError('The PDF changed a native link fragment URL or its order.')
        error = max(error, *(abs(a-b) for a, b in zip(box, link['from'], strict=True)))
    if error > profile['edge_tolerance_pt']:
        raise ValueError('The PDF moved a native link fragment outside its source line box.')
    # Adapt only the old one-anchor/one-annotation count assumption after the
    # stricter URL and geometry audit. Original source DOM/MathML stay intact.
    proxy = BeautifulSoup('<div></div>', 'html5lib').div
    for uri, _ in expected:
        link = BeautifulSoup('<a></a>', 'html5lib').a
        link['href'] = uri
        proxy.append(link)
    proof = verify_native_pdf(document, {**selected, 'native_parts': [proxy]})
    proof.update({'native_source_anchors_checked': len(native),
                  'native_inline_link_fragments_checked': len(expected),
                  'maximum_native_link_edge_error_pt': error,
                  'source_link_geometry_sha256': digest(json.dumps(profile, sort_keys=True))})
    if extra_math:
        proof['native_linked_MathML_annotation_fragments_checked'] = extra_math
    return proof
