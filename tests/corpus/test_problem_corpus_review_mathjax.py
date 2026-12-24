"""Explicit MathJax review keeps real display-math ink between prose lines."""
from pathlib import Path
import unittest
from unittest.mock import patch
import fitz
from playwright.sync_api import sync_playwright

from corpus.batches import problem_corpus_review_render as svg_review
from corpus.batches.problem_corpus_review_mathjax import render_with_mathjax


class ExplicitMathReviewTests(unittest.TestCase):
    def test_display_sum_keeps_its_limits_clear_of_surrounding_prose(self):
        markdown='Before sum.\n\n$$\\sum_{i=1}^{n}s_i\\cdot a_i$$\n\nAfter sum.\n'
        original=markdown;info={};regex=svg_review.legacy_render_pdf.__globals__['TEX_GRAPHICS']
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch()
            try:
                pdf=render_with_mathjax(browser,'',markdown,{},include_title=False,renderer_info=info,
                    mathjax=Path('storage/output/problem-corpus/inputs/renderers/mathjax-3.2.2-tex-svg-full.js'))
            finally:browser.close()
        self.assertEqual(info['engine'],'mathjax')
        self.assertEqual(markdown,original)
        self.assertIs(svg_review.legacy_render_pdf.__globals__['TEX_GRAPHICS'],regex)
        with fitz.open(stream=pdf) as document:
            self.assertEqual(len(document),1);page=document[0]
            before=page.search_for('Before sum.')[0];after=page.search_for('After sum.')[0]
            ink=[fitz.Rect(rect) for kind,rect in page.get_bboxlog() if kind in ('fill-path','stroke-path')]
            self.assertTrue(ink)
            self.assertGreater(min(rect.y0 for rect in ink),before.y1)
            self.assertLess(max(rect.y1 for rect in ink),after.y0)

    def test_renderer_configuration_is_restored_after_a_failure(self):
        regex=svg_review.legacy_render_pdf.__globals__['TEX_GRAPHICS']
        with patch.object(svg_review,'render_pdf',side_effect=ValueError('Source-fidelity failure')):
            with self.assertRaisesRegex(ValueError,'Source-fidelity'):
                render_with_mathjax(None,'','',{})
        self.assertIs(svg_review.legacy_render_pdf.__globals__['TEX_GRAPHICS'],regex)


if __name__=='__main__':unittest.main()
