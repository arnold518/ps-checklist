"""SVG review previews keep source vectors and validate raster references."""
import copy
from pathlib import Path
import tempfile
import unittest

import fitz
from playwright.sync_api import sync_playwright

from corpus.export_problem_corpus import read_json
from corpus.sources.import_usaco_corpus_html import render_pdf as legacy_render_pdf
from corpus.batches.problem_corpus_review_render import render_pdf


class SVGPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def fixture(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60"><path d="M 5 50 C 20 5 80 5 115 50" fill="none" stroke="blue"/><rect x="30" y="20" width="30" height="20" fill="red" fill-opacity=".5"/></svg>'
        return {'../assets/native.svg': {'data': svg}}

    def test_regression_old_raster_counter_rejects_a_valid_vector_figure(self):
        with self.assertRaisesRegex(ValueError, 'lost or resized a figure'):
            legacy_render_pdf(self.browser, 'Source', 'Text.\n\n![native](../assets/native.svg)',
                              self.fixture())

    def test_source_vectors_and_math_remain_unchanged_and_repeated_figures_render(self):
        assets = self.fixture()
        original = copy.deepcopy(assets)
        markdown = 'Native formula $x^2+1$.\n\n$$\nx^2+1\n$$\n\n![native](../assets/native.svg)\n\n![again](../assets/native.svg)'
        info = {}
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            folder = Path(temporary)
            pdf = render_pdf(self.browser, '', markdown, assets, include_title=False,
                             renderer_info=info, evidence_dir=folder)
            evidence = read_json(folder/'svg-preview-evidence.json')
            self.assertTrue(evidence['prose_math_code_and_figure_placement_AST_unchanged'])
            reference = evidence['references']['../assets/native.svg']
            self.assertEqual((reference['width'], reference['height'], reference['scale']), (120, 60, 4))
            with fitz.open(stream=pdf) as document:
                figures = [item for page in document for item in page.get_image_info()]
                self.assertEqual(len(figures), 2)
                self.assertTrue(all((f['width'], f['height']) == (480, 240) for f in figures))
                self.assertTrue(all(abs(fitz.Rect(f['bbox']).width-90) < 1 for f in figures))
            self.assertEqual(assets, original)
            self.assertEqual(len(list((folder/'svg-preview-rasters').glob('*.png'))), 1)

    def test_code_is_not_reinterpreted_as_an_image(self):
        markdown = 'Source text.\n\n~~~\n![literal](../assets/native.svg)\nkeep\tspaces\n~~~\n\n![native](../assets/native.svg)'
        pdf = render_pdf(self.browser, '', markdown, self.fixture(), include_title=False)
        with fitz.open(stream=pdf) as document:
            self.assertIn('![literal](../assets/native.svg)', ''.join(p.get_text() for p in document))

    def test_paired_table_figures_keep_left_right_order_and_both_captions(self):
        markdown='|  |  |\n|:---:|:---:|\n| ![left](../assets/native.svg) | ![right](../assets/native.svg) |\n| Existing landscape | Improved landscape |\n'
        original=markdown;info={}
        pdf=render_pdf(self.browser,'',markdown,self.fixture(),include_title=False,renderer_info=info)
        self.assertTrue(info['figure_preview']['prose_math_code_and_figure_placement_AST_unchanged'])
        with fitz.open(stream=pdf) as document:
            self.assertEqual(len(document),1)
            page=document[0];figures=page.get_image_info()
            self.assertEqual(len(figures),2)
            self.assertLess(figures[0]['bbox'][0],figures[1]['bbox'][0])
            self.assertAlmostEqual(figures[0]['bbox'][1],figures[1]['bbox'][1],delta=1)
            self.assertIn('Existing landscape',page.get_text())
            self.assertIn('Improved landscape',page.get_text())
        self.assertEqual(markdown,original)


if __name__ == '__main__':
    unittest.main()
