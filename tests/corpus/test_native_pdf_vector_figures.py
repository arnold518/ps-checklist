"""Exercise real original/excerpt coordinate changes, SVG colors and tampering."""
import copy
import base64
import hashlib
from io import BytesIO
from pathlib import Path
import re
import tempfile
import unittest
from xml.etree import ElementTree

import fitz
from PIL import Image
from playwright.sync_api import sync_playwright

from corpus.check_problem_corpus import check_pdf_figure
from corpus.export_problem_corpus import Pdf, PdfStore
from corpus.sources.native_pdf_figures import vector_svg


class NativePdfVectorFigures(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.native = self.root / 'inputs/native/full.pdf'
        self.native.parent.mkdir(parents=True)
        with fitz.open() as document:
            document.new_page(width=200, height=300).insert_text((20, 30), 'Unrelated first task')
            page = document.new_page(width=200, height=300)
            page.draw_rect(fitz.Rect(30, 120, 90, 180), color=(1, 0, 0), fill=(1, 0, 0), fill_opacity=.5)
            page.insert_text((32, 193), 'native caption')
            pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 6, 6), False)
            pixels.clear_with(30)
            self.xref = page.insert_image(fitz.Rect(100, 120, 160, 180), pixmap=pixels)
            body = document.tobytes()
        self.native.write_bytes(body)
        self.fingerprint = hashlib.sha256(body).hexdigest()
        self.source = {'url': 'https://example.org/solutions.pdf', 'source_sha256': self.fingerprint,
            'publication_original': {'path': 'inputs/native/full.pdf', 'sha256': self.fingerprint},
            'locator': {'regions': [{'page': 2, 'box': [20, 100, 180, 200]}]}}
        self.store = PdfStore(self.root, self.root / 'archive', {})
        self.pdf = self.store.selected_pdf(self.source, self.source['locator'],
            original=Pdf(self.fingerprint, self.native, 'published_pdf'))
        self.slot = self.store.slot('problems', 'fixture', 'editorial', self.pdf)
        self.slot['source'] = self.source

    def vector(self, **extra):
        return self.store.figure(self.pdf, self.source, self.source['locator'],
            {'page': 1, 'box': [30, 120, 90, 180], 'alt': 'Native red shape',
             'vector_copy_version': 1, **extra})

    def test_selected_publication_figure_uses_physical_original_page_and_xref(self):
        asset = self.store.figure(self.pdf, self.source, self.source['locator'],
            {'page': 1, 'box': [100, 120, 160, 180], 'xref': self.xref, 'alt': 'Original bitmap'})
        with fitz.open(self.native) as document:
            original = document.extract_image(self.xref)
        saved = (self.root / 'problems' / asset['path']).resolve()
        self.assertEqual(saved.read_bytes(), original['image'])
        self.assertEqual(asset['locator']['page'], 2)
        check_pdf_figure(self.store, self.slot, asset)

    def test_native_svg_keeps_vector_paths_color_and_translucency_on_white_paper(self):
        asset = self.vector()
        body = (self.root / 'problems' / asset['path']).resolve().read_bytes()
        tree = ElementTree.fromstring(body)
        self.assertTrue(tree.findall('.//{http://www.w3.org/2000/svg}path'))
        self.assertTrue(asset['path'].endswith('.svg'))
        self.assertEqual(asset['vector_copy_version'], 1)
        with fitz.open(stream=body, filetype='svg') as document:
            pixel = document[0].get_pixmap(alpha=False).pixel(30, 30)
        self.assertGreater(pixel[0], 245)
        self.assertTrue(115 <= pixel[1] <= 140 and 115 <= pixel[2] <= 140, pixel)
        check_pdf_figure(self.store, self.slot, asset)

    def test_dashed_native_outlines_remain_dashed_in_the_application_browser(self):
        with fitz.open() as document:
            page = document.new_page(width=100, height=100)
            page.draw_circle((50, 50), 30, color=(1, 0, 0), width=2, dashes='[5 3] 0')
            original = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).tobytes('png')
            svg = vector_svg(document, 1, page.rect)
        self.assertEqual(svg.count(b'stroke-dasharray='), 1)

        def red_pixels(png):
            pixels = Image.open(BytesIO(png)).convert('RGB').tobytes()
            return sum(r > 200 and g < 100 and b < 100 for r, g, b in zip(pixels[0::3], pixels[1::3], pixels[2::3]))

        with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
            page = browser.new_page(viewport={'width': 200, 'height': 200}, device_scale_factor=1)

            def render(body):
                uri = 'data:image/svg+xml;base64,' + base64.b64encode(body).decode()
                page.set_content('<body style="margin:0;background:white"><img id="figure" style="display:block;width:200px;height:200px" src="' + uri + '"></body>')
                page.eval_on_selector('#figure', 'image => image.decode()')
                return page.screenshot(type='png')

            dashed = red_pixels(render(svg))
            solid = red_pixels(render(re.sub(rb'\s+stroke-dasharray="[^"]+"', b'', svg, count=1)))
        native = red_pixels(original)
        self.assertGreater(native, 0)
        self.assertLess(abs(dashed - native), .2 * native)
        self.assertGreater(solid, 1.3 * dashed)

    def test_broken_pdf_unicode_metadata_preserves_native_glyph_outlines(self):
        with fitz.open() as document:
            page = document.new_page(width=100, height=100)
            glyph = document.get_new_xref()
            document.update_object(glyph, '<< >>')
            document.update_stream(glyph, b'600 0 0 0 600 700 d1 0 0 500 600 re f')
            font = document.get_new_xref()
            font_object = (f'<< /Type /Font /Subtype /Type3 /Name /F17 '
                f'/FontMatrix [.001 0 0 .001 0 0] /FontBBox [0 0 600 700] '
                f'/FirstChar 27 /LastChar 28 /Widths [600 600] '
                f'/Encoding << /Type /Encoding /Differences [27 /i /f] >> '
                f'/CharProcs << /i {glyph} 0 R /f {glyph} 0 R >> /Resources << >> >>')
            document.update_object(font, font_object)
            document.xref_set_key(page.xref, 'Resources', f'<< /Font << /F17 {font} 0 R >> >>')
            content = document.get_new_xref()
            document.update_object(content, '<< >>')
            document.update_stream(content, b'BT /F17 12 Tf 10 70 Td <1c1b> Tj ET')
            page.set_contents(content)
            expected_pixels = page.get_pixmap(alpha=False).samples
            expected_svg = vector_svg(document, 1, page.rect)
            # Anonymous TeX Type3 glyph names fall back to their control codes.
            document.update_object(font, font_object.replace('/i', '/a27').replace('/f', '/a28'))
            broken_pdf = document.tobytes()
        with fitz.open(stream=broken_pdf, filetype='pdf') as document:
            page = document[0]
            self.assertEqual(page.get_text().removesuffix('\n'), '\x1c\x1b')
            self.assertEqual(page.get_pixmap(alpha=False).samples, expected_pixels)
            with self.assertRaises(ElementTree.ParseError):
                ElementTree.fromstring(page.get_svg_image(text_as_path=True))
            actual = vector_svg(document, 1, page.rect)
        tree = ElementTree.fromstring(actual)
        metadata = [node.attrib['data-text'] for node in tree.iter() if 'data-text' in node.attrib]
        self.assertEqual(metadata, ['&#x001c;', '&#x001b;'])
        without_metadata = lambda body: re.sub(rb' data-text="[^"]*"', b'', body)
        self.assertEqual(without_metadata(actual), without_metadata(expected_svg))
        with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
            page = browser.new_page()
            uri = 'data:image/svg+xml;base64,' + base64.b64encode(actual).decode()
            page.set_content('<img id="figure" src="' + uri + '">')
            page.eval_on_selector('#figure', 'image => image.decode()')
            self.assertEqual(page.locator('#figure').evaluate('(image)=>image.naturalWidth'), 100)

    def test_mutated_svg_cannot_pass_a_source_figure_check(self):
        asset = self.vector()
        path = (self.root / 'problems' / asset['path']).resolve()
        path.write_bytes(path.read_bytes().replace(b'#ffffff', b'#000000'))
        # Even replacing the file's recorded hash cannot authenticate new pixels.
        changed = {**asset, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
        with self.assertRaisesRegex(ValueError, 'Figure|figure'):
            check_pdf_figure(self.store, self.slot, changed)

    def test_original_publication_tampering_and_path_escape_are_rejected(self):
        for record in [{'path': '../escape.pdf', 'sha256': self.fingerprint},
                       {'path': 'inputs/native/full.pdf', 'sha256': '0' * 64}]:
            original = copy.deepcopy(self.source)
            self.source['publication_original'] = record
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, 'original publication'):
                self.vector()
            self.source = original
        self.native.write_bytes(self.native.read_bytes() + b'changed')
        with self.assertRaisesRegex(ValueError, 'original publication'):
            self.vector()

    def test_vector_version_cannot_replace_native_bitmap_selection(self):
        for options in [{'vector_copy_version': 2}, {'xref': self.xref}, {'image_copy_version': 2}]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.vector(**options)

    def test_legacy_region_png_keeps_its_existing_bytes_and_metadata(self):
        asset = self.store.figure(self.pdf, self.source, self.source['locator'],
            {'page': 1, 'box': [30, 120, 90, 180], 'alt': 'Old PNG'})
        with fitz.open(self.native) as document:
            expected = document[1].get_pixmap(matrix=fitz.Matrix(2, 2), clip=fitz.Rect(30, 120, 90, 180)).tobytes('png')
        self.assertEqual((self.root / 'problems' / asset['path']).resolve().read_bytes(), expected)
        self.assertNotIn('vector_copy_version', asset)
        check_pdf_figure(self.store, self.slot, asset)


if __name__ == '__main__':
    unittest.main()
