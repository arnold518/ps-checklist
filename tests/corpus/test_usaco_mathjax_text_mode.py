"""Regressions for literal labels in the publisher's MathJax 2 text mode."""
import hashlib
from pathlib import Path
import shutil
import tempfile
import unittest

import fitz

from corpus.sources.import_usaco_corpus_html import legacy_mathjax_text, render_pdf, same_html_review


ROOT = Path(__file__).resolve().parents[2]
MATHJAX = ROOT / 'storage/output/problem-corpus/inputs/renderers/mathjax-3.2.2-tex-svg-full.js'
LEGACY_SCRIPT = '<script src="https://cdn.mathjax.org/mathjax/latest/MathJax.js?config=TeX-AMS-MML_HTMLorMML"></script>'
MODERN_SCRIPT = '<script src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-svg.js"></script>'


class UsacoMathjaxTextModeTests(unittest.TestCase):
    def test_legacy_text_requires_the_published_runtime_declaration(self):
        self.assertTrue(legacy_mathjax_text(LEGACY_SCRIPT))
        self.assertTrue(legacy_mathjax_text(
            '<script src="https://cdnjs.cloudflare.com/ajax/libs/mathjax/2.7.9/MathJax.js"></script>'))
        for source in (MODERN_SCRIPT, '<p>MathJax.js is mentioned here.</p>',
                       '<script src="https://example.org/mathjax/latest/MathJax.js"></script>'):
            self.assertFalse(legacy_mathjax_text(source))

    def test_cache_refresh_targets_legacy_text_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            prefix = Path(directory) / 'editorial'
            for script, issue, expected in (
                (LEGACY_SCRIPT, "'_' allowed only in math mode", False),
                (MODERN_SCRIPT, "'_' allowed only in math mode", True),
                (LEGACY_SCRIPT, "You can't use 'macro parameter character #' in math mode", True),
                (LEGACY_SCRIPT, 'Undefined control sequence', True),
            ):
                parts = {'html': script.encode(), 'md': b'A retained source.\n', 'pdf': b'old PDF bytes'}
                previous = {'render_version': 8, 'assets': [], 'math_renderer': {'sha256': 'retained'},
                            'issues': [issue]}
                for extension, content in parts.items():
                    prefix.with_suffix('.' + extension).write_bytes(content)
                    previous[extension + '_sha256'] = hashlib.sha256(content).hexdigest()
                self.assertEqual(same_html_review(prefix, previous, {}), expected)

    @unittest.skipUnless(shutil.which('pandoc') and MATHJAX.is_file(),
                         'Pandoc and the retained MathJax bundle are required.')
    def test_legacy_labels_render_without_hiding_real_math_errors(self):
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                # One graphical formula selects the MathJax path for the entire
                # document, as happens with mixed prose and TeX in publications.
                formula = r'Label $\text{pos_over_half}_i$ ends here. $\boxed{1}$'
                modern_issues, modern_info = [], {}
                render_pdf(browser, 'Modern text', formula, {}, mathjax=MATHJAX,
                           source_issues=modern_issues, renderer_info=modern_info)
                self.assertEqual(modern_info['engine'], 'mathjax')
                self.assertTrue(any("'_' allowed only in math mode" in issue for issue in modern_issues))
                legacy_issues, legacy_info = [], {}
                body = render_pdf(browser, 'Legacy text', formula, {}, mathjax=MATHJAX,
                                  source_issues=legacy_issues, renderer_info=legacy_info, legacy_text=True)
                self.assertEqual(legacy_issues, [])
                self.assertEqual(legacy_info['text_mode'], 'legacy-literal')
                with fitz.open(stream=body) as document:
                    self.assertGreater(sum(len(page.get_drawings()) for page in document), 0)
                for invalid in (r'$...##x##...$', r'$\undefinedPublisherMacro{x}$'):
                    issues = []
                    render_pdf(browser, 'Published error', invalid, {}, mathjax=MATHJAX,
                               source_issues=issues, legacy_text=True)
                    self.assertTrue(issues)
            finally:
                browser.close()


if __name__ == '__main__':
    unittest.main()
