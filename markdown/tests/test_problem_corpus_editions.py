import unittest
from pathlib import Path
import tempfile

import fitz

from corpus.batches.problem_corpus_editions import checked_figure_box, compare_editions, stage
from corpus.problem_corpus_pipeline import save, sha


class EditionTests(unittest.TestCase):
    def documents(self, old='Task A. Example', new='Task A. Example'):
        a, b = fitz.open(), fitz.open()
        for document, text in ((a, old), (b, new)):
            page = document.new_page(width=300, height=300)
            page.insert_text((20, 30), text)
            page.insert_text((20, 260), 'Sample: 10 20')
        return a, b

    def test_identical_text_does_not_approve_graphics(self):
        a, b = self.documents()
        with a, b:
            b[0].draw_circle((100, 100), 20)
            result = compare_editions(a, b, {})
            self.assertFalse(result['text_equivalence_establishes_graphic_completeness'])

    def test_added_native_labels_need_an_explicit_figure_region(self):
        a, b = self.documents()
        with a, b:
            b[0].insert_text((90, 100), '1 2 3')
            with self.assertRaisesRegex(ValueError, 'Prose or sample'):
                compare_editions(a, b, {})
            self.assertEqual(compare_editions(a, b, {1: [[80, 80, 150, 110]]})['page_count'], 1)

    def test_changed_prose_is_rejected_even_with_a_reviewed_figure(self):
        a, b = self.documents(new='Task A. Different')
        with a, b, self.assertRaisesRegex(ValueError, 'Prose or sample'):
            compare_editions(a, b, {1: [[80, 80, 150, 110]]})

    def test_changed_sample_is_rejected(self):
        a, b = self.documents()
        with a, b:
            b[0].insert_text((100, 260), '30')
            with self.assertRaisesRegex(ValueError, 'Prose or sample'):
                compare_editions(a, b, {1: [[80, 80, 150, 110]]})

    def test_cut_word_and_out_of_page_regions_are_rejected(self):
        a, b = self.documents()
        with a, b:
            for box, message in (([20, 15, 25, 35], 'cuts through'), ([0, 0, 301, 300], 'escapes')):
                with self.assertRaisesRegex(ValueError, message):
                    compare_editions(a, b, {1: [box]})

    def test_missing_pages_and_source_actions_are_rejected(self):
        a, b = self.documents()
        with a, b:
            b.new_page(width=300, height=300)
            with self.assertRaisesRegex(ValueError, 'physical page count'):
                compare_editions(a, b, {})
            b.delete_page(1)
            b[0].add_text_annot((100, 100), 'Original note')
            with self.assertRaisesRegex(ValueError, 'annotations'):
                compare_editions(a, b, {})

    def test_page_rounding_is_retained_but_resizing_is_rejected(self):
        a, b = self.documents()
        with a, b:
            b[0].set_mediabox(fitz.Rect(0, 0, 300.28, 300))
            result = compare_editions(a, b, {})
            self.assertNotEqual(result['pages'][0]['original_page_box'],
                                result['pages'][0]['alternative_page_box'])
            b[0].set_mediabox(fitz.Rect(0, 0, 302, 300))
            with self.assertRaisesRegex(ValueError, 'geometry'):
                compare_editions(a, b, {})

    def test_real_native_stage_retains_both_editions_and_original_markdown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            corpus, output = root/'corpus', root/'stage'
            corpus.mkdir()
            paths = {}
            for name in ('original', 'alternative'):
                with fitz.open() as doc:
                    page = doc.new_page(width=300, height=300)
                    page.insert_text((20, 30), 'Problem A. Example')
                    page.insert_text((20, 260), 'Sample: 10 20')
                    if name == 'alternative':
                        page.draw_circle((100, 100), 20)
                        page.insert_text((90, 100), '1')
                    paths[name] = root/(name+'.pdf')
                    doc.save(paths[name])
            old_path = corpus/'old.pdf'
            old_path.write_bytes(paths['original'].read_bytes())
            source = {'url': 'https://example.org/original.pdf', 'contest_id': 'contest',
                      'scope': 'contest', 'source_sha256': sha(old_path),
                      'locator': {'pages': [1, 1], 'heading': 'Problem A. Example'}}
            pdf = {'kind': 'excerpt', 'path': 'old.pdf', 'sha256': sha(old_path), 'source': source}
            lineup = [{'problemId': 'problem', 'index': 'A'}]
            save(corpus/'manifest.json', {'problems': {'problem': {'materials': {
                'statement': {'pdf': pdf, 'markdown_status': 'partial', 'assets': []}}}},
                'contests': {'contest': {'problems': lineup, 'materials': {'statement': {'pdf': pdf}}}}})
            (corpus/'problems').mkdir()
            original_markdown = corpus/'problems/problem.md'
            original_markdown.write_bytes(b'Original editable content, retained exactly.\n')
            runtime = corpus/'inputs/renderers/mathjax-3.2.2-tex-svg-full.js'
            runtime.parent.mkdir(parents=True)
            runtime.write_bytes(b'test-only-runtime')
            profile = {'baseline_manifest_sha256': sha(corpus/'manifest.json'), 'contest_id': 'contest',
                       'role': 'statement', 'catalog_lineup': lineup,
                       'reviewed_figure_boxes': {'1': [[80, 80, 150, 125]]}}
            for name, path in paths.items():
                profile[name] = {'path': str(path), 'sha256': sha(path),
                                 'url': 'https://example.org/'+name+'.pdf'}
            save(root/'profile.json', profile)
            before = sha(corpus/'manifest.json')
            receipt = stage(corpus, root/'profile.json', output)
            self.assertEqual(receipt['problem_PDFs'], 1)
            self.assertTrue(receipt['records'][0]['native_page_content_preserved'])
            self.assertEqual(sha(output/'retained-markdown/problem.md'), sha(original_markdown))
            self.assertEqual(sha(output/'pdf/retained/contests/contest/statement.pdf'), sha(old_path))
            self.assertEqual(sha(output/'pdf/contests/contest/statement.pdf'), sha(paths['alternative']))
            self.assertEqual(sha(corpus/'manifest.json'), before)
            with self.assertRaisesRegex(ValueError, 'immutable'):
                stage(corpus, root/'profile.json', output)

    def test_figure_crop_cannot_clip_the_outer_table_border(self):
        with fitz.open() as document:
            page = document.new_page(width=300, height=300)
            page.draw_rect(fitz.Rect(80, 80, 150, 125), width=.4)
            with self.assertRaisesRegex(ValueError, 'native vector ink'):
                checked_figure_box(page, [79, 79, 150, 126])
            self.assertEqual(checked_figure_box(page, [78, 78, 152, 127]), [78, 78, 152, 127])


if __name__ == '__main__':
    unittest.main()
