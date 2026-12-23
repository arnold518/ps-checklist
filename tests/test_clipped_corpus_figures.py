"""Original embedded figures may cross a page edge without becoming page crops."""
import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.export_problem_corpus import Pdf, PdfStore


class ClippedFigures(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        pixels = fitz.Pixmap(fitz.csRGB, 2, 2, bytes([255, 0, 0] * 4), False)
        with fitz.open() as document:
            page = document.new_page(width=100, height=100)
            self.xref = page.insert_image(fitz.Rect(20, 30, 80, 110), stream=pixels.tobytes('png'), keep_proportion=False)
            page.insert_text((22, 90), 'Page controls')
            self.bounds = list(page.get_image_info(xrefs=True)[0]['bbox'])
            self.native = document.extract_image(self.xref)['image']
            self.raw = document.tobytes()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.path = self.root / 'native.pdf'
        self.path.write_bytes(self.raw)
        self.pdf = Pdf(self.digest, self.path, 'published_pdf')
        self.source = {'url': 'https://example.org/native.pdf', 'source_sha256': self.digest}
        self.store = PdfStore(self.root, self.root, {})

    def figure(self, **changes):
        selection = {'page': 1, 'box': self.bounds, 'xref': self.xref, 'alt': 'Native image'}
        selection.update(changes)
        return self.store.figure(self.pdf, self.source, {}, selection)

    def test_crossing_image_retains_native_bytes_and_complete_bounds(self):
        asset = self.figure()
        self.assertEqual(asset['locator']['box'], self.bounds)
        self.assertEqual(asset['locator']['xref'], self.xref)
        self.assertEqual((self.root / 'assets' / Path(asset['path']).name).read_bytes(), self.native)
        self.assertEqual(self.path.read_bytes(), self.raw)

    def test_page_region_cannot_cross_the_page_boundary(self):
        with self.assertRaisesRegex(ValueError, 'outside page'):
            self.figure(xref=None)

    def test_crossing_image_keeps_native_resolution_and_soft_alpha(self):
        from PIL import Image
        pixels = bytes([255, 0, 0, 255, 0, 0, 0, 0, 0, 255, 0, 255, 0, 0, 0, 0])
        original = fitz.Pixmap(fitz.csRGB, 2, 2, pixels, True)
        with fitz.open() as document:
            page = document.new_page(width=100, height=100)
            xref = page.insert_image(fitz.Rect(20, 30, 80, 110), stream=original.tobytes('png'), keep_proportion=False)
            bounds = list(page.get_image_info(xrefs=True)[0]['bbox'])
            self.assertGreater(document.extract_image(xref)['smask'], 0)
            raw = document.tobytes()
        self.path.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        asset = self.store.figure(Pdf(digest, self.path, 'published_pdf'), {**self.source, 'source_sha256': digest}, {},
            {'page': 1, 'box': bounds, 'xref': xref, 'alt': 'Native translucent image'})
        with Image.open(self.root / 'assets' / Path(asset['path']).name) as image:
            self.assertEqual(image.size, (2, 2))
            self.assertEqual(image.convert('RGBA').tobytes(), pixels)

    def test_changed_image_bounds_cannot_claim_the_original(self):
        with self.assertRaisesRegex(ValueError, 'reviewed bounds'):
            self.figure(box=[20, 30, 80, 109])

    def test_fully_off_page_image_is_not_a_visible_figure(self):
        with fitz.open() as document:
            page = document.new_page(width=100, height=100)
            page.insert_image(fitz.Rect(200, 200, 260, 280), stream=self.native, keep_proportion=False)
            raw = document.tobytes()
            bounds = list(page.get_image_info(xrefs=True)[0]['bbox'])
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'outside page'):
            self.figure(box=bounds)

    def test_image_still_cannot_leave_selected_problem_region(self):
        locator = {'regions': [{'page': 1, 'box': [0, 0, 100, 100]}]}
        with self.assertRaisesRegex(ValueError, 'outside its problem region'):
            self.store.figure(self.pdf, self.source, locator,
                {'page': 1, 'box': self.bounds, 'xref': self.xref, 'alt': 'Native image'})

    def test_version_two_preserves_fractional_alpha_and_hidden_rgb(self):
        from PIL import Image
        colors = [(27, 83, 149, 127), (255, 128, 64, 1), (9, 10, 11, 0),
                  (70, 80, 90, 254), (3, 7, 11, 85), (121, 133, 211, 255)]
        image = Image.new('RGBA', (3, 2))
        image.putdata(colors)
        incoming = io.BytesIO()
        image.save(incoming, format='PNG')
        with fitz.open() as document:
            page = document.new_page(width=100, height=100)
            xref = page.insert_image(fitz.Rect(20, 30, 80, 110), stream=incoming.getvalue(), keep_proportion=False)
            bounds = list(page.get_image_info(xrefs=True)[0]['bbox'])
            base = document.extract_image(xref)
            native_rgb = Image.open(io.BytesIO(base['image'])).convert('RGB')
            mask = fitz.Pixmap(document, base['smask'])
            expected = bytes(value for rgb, alpha in zip(native_rgb.getdata(), mask.samples)
                             for value in (*rgb, alpha))
            legacy = fitz.Pixmap(fitz.Pixmap(document, xref), mask).tobytes('png')
            raw = document.tobytes()
        self.path.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        source = {**self.source, 'source_sha256': digest}
        selection = {'page': 1, 'box': bounds, 'xref': xref, 'alt': 'Fractional alpha'}
        old = self.store.figure(Pdf(digest, self.path, 'published_pdf'), source, {}, selection)
        self.assertNotIn('image_copy_version', old)
        self.assertEqual((self.root / 'assets' / Path(old['path']).name).read_bytes(), legacy)
        asset = self.store.figure(Pdf(digest, self.path, 'published_pdf'), source, {},
                                  {**selection, 'image_copy_version': 2})
        self.assertEqual(asset['image_copy_version'], 2)
        with Image.open(self.root / 'assets' / Path(asset['path']).name) as result:
            self.assertEqual(result.size, (3, 2))
            self.assertEqual(result.convert('RGBA').tobytes(), expected)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_version_two_preserves_gray_samples_and_fractional_alpha(self):
        from PIL import Image
        from scripts.export_problem_corpus import straight_alpha_png
        pixels = fitz.Pixmap(fitz.csGRAY, 3, 1, bytes([17, 83, 219]), False)
        mask = fitz.Pixmap(fitz.csGRAY, 3, 1, bytes([0, 127, 255]), False)
        with Image.open(io.BytesIO(straight_alpha_png(pixels, mask))) as image:
            self.assertEqual(image.mode, 'LA')
            self.assertEqual(image.tobytes(), bytes([17, 0, 83, 127, 219, 255]))

    def test_version_two_accepts_opaque_decoded_rgb_alpha(self):
        from PIL import Image
        from scripts.export_problem_corpus import straight_alpha_png
        pixels = fitz.Pixmap(fitz.csRGB, 3, 1,
                             bytes([17, 83, 219, 255, 9, 10, 11, 255, 71, 97, 131, 255]), True)
        mask = fitz.Pixmap(fitz.csGRAY, 3, 1, bytes([127, 0, 255]), False)
        with Image.open(io.BytesIO(straight_alpha_png(pixels, mask))) as image:
            self.assertEqual(image.mode, 'RGBA')
            self.assertEqual(image.tobytes(), bytes([17, 83, 219, 127, 9, 10, 11, 0, 71, 97, 131, 255]))

    def test_version_two_accepts_opaque_decoded_gray_alpha(self):
        from PIL import Image
        from scripts.export_problem_corpus import straight_alpha_png
        pixels = fitz.Pixmap(fitz.csGRAY, 3, 1, bytes([17, 255, 83, 255, 219, 255]), True)
        mask = fitz.Pixmap(fitz.csGRAY, 3, 1, bytes([0, 127, 255]), False)
        with Image.open(io.BytesIO(straight_alpha_png(pixels, mask))) as image:
            self.assertEqual(image.mode, 'LA')
            self.assertEqual(image.tobytes(), bytes([17, 0, 83, 127, 219, 255]))

    def test_version_two_rejects_replacing_nonopaque_decoded_alpha(self):
        from scripts.export_problem_corpus import straight_alpha_png
        mask = fitz.Pixmap(fitz.csGRAY, 2, 1, bytes([127, 255]), False)
        for opacity in (0, 127, 254):
            pixels = fitz.Pixmap(fitz.csRGB, 2, 1,
                                 bytes([17, 83, 219, 255, 9, 10, 11, opacity]), True)
            with self.subTest(opacity=opacity), self.assertRaisesRegex(ValueError, 'nonopaque native alpha'):
                straight_alpha_png(pixels, mask)

    def test_version_two_preserves_matte_colors_and_original_mask(self):
        from PIL import Image
        image = Image.new('RGBA', (3, 2))
        image.putdata([(20, 40, 60, 85), (51, 76, 102, 127), (0, 0, 0, 0),
                       (31, 47, 61, 255), (1, 2, 3, 1), (43, 67, 89, 254)])
        incoming = io.BytesIO()
        image.save(incoming, format='PNG')
        with fitz.open() as document:
            page = document.new_page(width=100, height=100)
            xref = page.insert_image(fitz.Rect(20, 30, 80, 110), stream=incoming.getvalue(), keep_proportion=False)
            embedded = document.extract_image(xref)
            document.xref_set_key(embedded['smask'], 'Matte', '[0 0 0]')
            raw = document.tobytes()
        self.path.write_bytes(raw)
        with fitz.open(self.path) as document:
            pixels = fitz.Pixmap(document, xref)
            self.assertIn(pixels.n - bool(pixels.alpha), (1, 3))
            color = pixels.samples
            if pixels.alpha:
                self.assertEqual(color[pixels.n - 1::pixels.n], b'\xff' * 6)
            expected_rgb = bytes(value for i in range(6) for value in color[i * pixels.n:i * pixels.n + 3])
            mask = fitz.Pixmap(document, embedded['smask']).samples
            bounds = list(document[0].get_image_info(xrefs=True)[0]['bbox'])
            expected = bytes(value for i, alpha in enumerate(mask)
                             for value in (*expected_rgb[i * 3:i * 3 + 3], alpha))
        digest = hashlib.sha256(raw).hexdigest()
        asset = self.store.figure(Pdf(digest, self.path, 'published_pdf'),
                                  {**self.source, 'source_sha256': digest}, {},
                                  {'page': 1, 'box': bounds, 'xref': xref, 'alt': 'Matte-backed figure', 'image_copy_version': 2})
        with Image.open(self.root / 'assets' / Path(asset['path']).name) as result:
            self.assertEqual(result.convert('RGBA').tobytes(), expected)
        self.assertEqual(self.path.read_bytes(), raw)

    def test_unknown_image_copy_version_is_rejected(self):
        for version in (1, 3, 2.0, True, '2'):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, 'copy version'):
                self.figure(image_copy_version=version)

    def test_image_copy_version_cannot_apply_to_a_page_crop(self):
        with self.assertRaisesRegex(ValueError, 'native image xref'):
            self.figure(xref=None, image_copy_version=2)

    def test_straight_alpha_rejects_incompatible_native_components(self):
        from scripts.export_problem_corpus import straight_alpha_png
        pixels = fitz.Pixmap(fitz.csRGB, 2, 1, bytes([17, 83, 219] * 2), False)
        masks = [fitz.Pixmap(fitz.csGRAY, 1, 1, bytes([127]), False),
                 fitz.Pixmap(fitz.csRGB, 2, 1, bytes([127, 127, 127] * 2), False)]
        for mask in masks:
            with self.subTest(channels=mask.n, width=mask.width), self.assertRaisesRegex(ValueError, 'matching native'):
                straight_alpha_png(pixels, mask)


if __name__ == '__main__':
    unittest.main()
