"""Regress actual retained QOJ PDFs without printing replacement documents."""

import copy
from functools import lru_cache
import importlib.util
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import fitz
from playwright.sync_api import sync_playwright

from scripts.classic_bzoj_corpus_statements import digest, visible
from scripts.import_qoj_corpus_statements import render_statement
from scripts.native_inline_links import verify as verify_links
from scripts.native_math_frames import verify as verify_frames
from scripts.native_unicode_code import verify as verify_code

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'storage/output/problem-corpus/inputs/qoj-discussion-editorial-source-inventory'
RENDERINGS = WORK / 'first-native-PDF-probes-v1'
CODE = 'a5e8af81-7708-487d-9c11-e5a7016e0a73'
IMAGE = 'd264461a-9d5e-47c3-9078-734111dfcc3e'
SQRT = '97916cda-89b8-44ee-8e29-27fa64b53629'


class NativeQOJEditorialRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location('qoj_test_candidate', WORK / 'native-pdf-candidate-v1.py')
        cls.builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.builder)
        cls.css = cls.builder.RENDERER_CSS
        cls.rows = {r['problem_id']: r for r in json.loads((WORK / 'native-article-inventory-v2.json').read_text())['native_editorial_posts']}

    @lru_cache(maxsize=None)
    def selected(self, pid=CODE):
        return self.builder.selected(WORK, self.rows[pid])

    def profile(self, name, pid=CODE):
        return json.loads((RENDERINGS / pid / ('source-' + name + '.json')).read_text())

    def document(self, pid=CODE):
        return fitz.open(RENDERINGS / pid / 'editorial.pdf')

    def test_whitespace_only_zero_width_anchor_box_has_no_PDF_annotation(self):
        value, profile = self.selected(SQRT), self.profile('links', SQRT)
        self.assertEqual(len(profile['anchors'][0]['rects']), 2)
        self.assertEqual(profile['anchors'][0]['rects'][0][0], profile['anchors'][0]['rects'][0][2])
        with self.document(SQRT) as document:
            proof = verify_links(document, value, profile, renderer_css=self.css)
        self.assertEqual(proof['native_source_anchors_checked'], 1)
        self.assertEqual(proof['native_inline_link_fragments_checked'], 1)

    def test_family_CSS_binding_rejects_silently_using_default_CSS(self):
        with self.document(SQRT) as document, self.assertRaises(ValueError):
            verify_links(document, self.selected(SQRT), self.profile('links', SQRT))

    def test_native_full_width_code_punctuation_is_preserved_as_literal_PDF_characters(self):
        with self.document() as document:
            proof = verify_code(document, self.selected(), self.profile('code-grid'), renderer_css=self.css)
        self.assertEqual(proof['native_code_characters_position_checked'], 3769)
        self.assertEqual(proof['native_non_ASCII_code_characters_checked'], 168)

    def test_normalization_equivalent_PDF_code_character_substitution_is_rejected(self):
        with self.document() as document:
            original = visible(document[0].get_text())
            changed = 0
            for font in document[0].get_fonts():
                kind, reference = document.xref_get_key(font[0], 'ToUnicode')
                if kind != 'xref':
                    continue
                xref = int(reference.split()[0])
                stream = document.xref_stream(xref)
                replacement, count = re.subn(rb'<ff1a>', b'<003a>', stream, flags=re.I)
                if count:
                    document.update_stream(xref, replacement)
                    changed += count
            body = document.tobytes()
        # MuPDF caches an already loaded font's ToUnicode map in the current
        # document. Reopen the changed bytes to exercise the actual mutation.
        with fitz.open(stream=body) as document:
            self.assertGreater(changed, 0)
            self.assertEqual(visible(document[0].get_text()), original)
            with self.assertRaisesRegex(ValueError, 'original source code character'):
                verify_code(document, self.selected(), self.profile('code-grid'), renderer_css=self.css)

    def test_source_measured_native_boxes_have_complete_vector_and_pixel_borders(self):
        with self.document() as document:
            proof = verify_frames(document, self.selected(), self.profile('box-frames'), self.css)
        self.assertEqual(proof['native_MathML_boxes_checked'], 4)
        self.assertEqual(proof['minimum_native_box_edge_dark_coverage'], 1)

    def test_white_overlay_hiding_box_border_is_rejected_with_identical_extracted_text(self):
        with self.document() as document:
            original = visible(document[0].get_text())
            box = fitz.Rect(self.profile('box-frames')['frames'][0]['expected_PDF_rect_pt'])
            # Hide the top border without covering any source text, changing
            # its vector path, or changing any extracted character.
            document[0].draw_rect(fitz.Rect(box.x0-2, box.y0-2, box.x1+2, box.y0+2),
                                  color=None, fill=(1, 1, 1), overlay=True)
            self.assertEqual(visible(document[0].get_text()), original)
            with self.assertRaisesRegex(ValueError, 'box border'):
                verify_frames(document, self.selected(), self.profile('box-frames'), self.css)

    def test_box_proof_requires_original_preprint_chronology_and_exact_MathML(self):
        profile = self.profile('box-frames')
        profile['source_only_before_first_PDF_print'] = False
        with self.document() as document, self.assertRaises(ValueError):
            verify_frames(document, self.selected(), profile, self.css)
        value = copy.deepcopy(self.selected())
        value['lowered_html'] = value['lowered_html'].replace('notation="box"', 'notation="circle"', 1)
        with self.document() as document, self.assertRaises(ValueError):
            verify_frames(document, value, self.profile('box-frames'), self.css)

    def test_original_WebP_PDF_pixels_match_the_native_1920_by_1080_diagram(self):
        value = self.selected(IMAGE)
        self.assertEqual(value['assets'][0]['native_format'], 'WEBP')
        self.assertEqual([value['assets'][0]['native_width'], value['assets'][0]['native_height']], [1920, 1080])
        with self.document(IMAGE) as document:
            proof = verify_links(document, value, self.profile('links', IMAGE), renderer_css=self.css)
        self.assertEqual(proof['native_figure_placements_pixel_checked'], 1)

    def test_retained_PDF_rebuild_uses_family_hooks_without_printing(self):
        value = self.selected(SQRT)
        original = (RENDERINGS / SQRT / 'editorial.pdf').read_bytes()
        def verify(document, selected):
            return verify_links(document, selected, self.profile('links', SQRT), renderer_css=self.css)
        with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
            with patch('playwright.sync_api.Page.pdf', side_effect=AssertionError('Reprinting is forbidden.')):
                actual, witness = render_statement(browser, value, retained_pdf=original,
                    renderer_css=self.css, pdf_verifier=verify)
        self.assertEqual(actual, original)
        self.assertEqual(witness['family_renderer_CSS_sha256'], digest(self.css))
        self.assertTrue(witness['retained_PDF_bytes_independently_verified_without_reprinting'])


if __name__ == '__main__':
    unittest.main()
