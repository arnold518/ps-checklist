"""Behavioral checks for resumability and source-fidelity gates in the batch runner."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

import fitz

from corpus.problem_corpus_pipeline import (
    Cache, digest, save, sha, single_writer, verify_html_candidate, verify_reviewed_candidate,
)
from corpus.sources.import_usaco_corpus_html import HTML, checked_markdown, comparable, pandoc


class PipelineTests(unittest.TestCase):
    def test_warm_stage_does_not_execute_builder_and_source_change_invalidates(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            cache = Cache(Path(temporary), {'converter': 'v1'})
            builds = []

            def build(path):
                builds.append(path)
                (path / 'body').write_text('source-derived')
                return {'ok': True}

            first, _ = cache.step('convert', {'source': 'a'}, build)
            second, _ = cache.step('convert', {'source': 'a'}, build)
            third, _ = cache.step('convert', {'source': 'b'}, build)
            self.assertEqual(first, second)
            self.assertNotEqual(first, third)
            self.assertEqual(len(builds), 2)
            self.assertEqual([x['cached'] for x in cache.events], [False, True, False])

    def test_converter_change_invalidates_review_reuse(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root = Path(temporary)

            def build(path):
                (path / 'body').write_text('result')
                return {}

            first, _ = Cache(root, {'converter': 'v1'}).step('convert', {'source': 'a'}, build)
            second, _ = Cache(root, {'converter': 'v2'}).step('convert', {'source': 'a'}, build)
            self.assertNotEqual(first, second)

    def test_corrupted_cached_artifact_is_rebuilt(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            cache = Cache(Path(temporary), {})
            builds = []

            def build(path):
                builds.append(1)
                (path / 'body').write_text('correct')
                return {}

            path, _ = cache.step('convert', {}, build)
            (path / 'body').write_text('silently corrupted')
            again, _ = cache.step('convert', {}, build)
            self.assertEqual((again / 'body').read_text(), 'correct')
            self.assertEqual(len(builds), 2)
            self.assertFalse(cache.events[-1]['cached'])

    def test_failed_stage_does_not_poison_resume(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            cache = Cache(Path(temporary), {})

            def interrupted(path):
                (path / 'partial').write_text('incomplete')
                raise RuntimeError('simulated interruption')

            with self.assertRaisesRegex(RuntimeError, 'interruption'):
                cache.step('convert', {}, interrupted)
            self.assertFalse(list(Path(temporary).rglob('complete.json')))

            def complete(path):
                (path / 'body').write_text('complete')
                return {'complete': True}

            path, result = cache.step('convert', {}, complete)
            self.assertTrue(result['complete'])
            self.assertFalse((path / 'partial').exists())

    def test_damaged_completion_record_is_not_a_cache_hit(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            cache = Cache(Path(temporary), {})

            def build(path):
                (path / 'body').write_text('complete')
                return {'complete': True}

            path, _ = cache.step('convert', {}, build)
            for corrupted in ['{', '{}']:
                (path / 'complete.json').write_text(corrupted)
                path, result = cache.step('convert', {}, build)
                self.assertTrue(result['complete'])
                self.assertFalse(cache.events[-1]['cached'])

    def test_two_writers_cannot_share_an_output(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            with single_writer(Path(temporary)):
                with self.assertRaisesRegex(ValueError, 'Another pipeline'):
                    with single_writer(Path(temporary)):
                        self.fail('A second writer acquired the lock.')

    def html_fixture(self, folder):
        source = '<p>Keep every word.</p><p>$n^2+1$</p><pre>1  2\n3\t4\n\n</pre>'
        expected = comparable(json.loads(pandoc(source, HTML, 'json'))['blocks'], from_html=True)
        save(folder / 'source-AST.json', expected)
        save(folder / 'source-assets.json', [])
        path = folder / 'problems/candidate.md'
        path.parent.mkdir()
        path.write_text(checked_markdown(source, 'https://example.org/task'))
        return path

    def test_html_checks_content_not_just_its_own_digest(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            folder = Path(temporary)
            path = self.html_fixture(folder)
            verify_html_candidate(folder)
            original = path.read_text()
            for old, new in [('every word', 'word'), ('n^2+1', 'n^2-1'),
                             ('1  2', '1 2'), ('3\t4', '3 4')]:
                self.assertIn(old, original)
                path.write_text(original.replace(old, new))
                # Computing a new digest for bad output does not prove equivalence.
                self.assertEqual(sha(path), digest(path.read_bytes()))
                with self.assertRaisesRegex(ValueError, 'differs from native HTML'):
                    verify_html_candidate(folder)

    def test_pdf_review_requires_full_pages_and_same_binding(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            folder = Path(temporary)
            with fitz.open() as document:
                document.new_page().insert_text((40, 40), 'Native formula n^2')
                document.new_page().insert_text((40, 40), 'Full credits')
                document.save(folder / 'candidate.pdf')
            path = folder / 'problems/candidate.md'
            path.parent.mkdir()
            path.write_text('Native formula $n^2$\n\nFull credits\n')
            source = {'url': 'https://example.org/book.pdf', 'locator': {'pages': [1, 2]}}
            review = {'status': 'ready', 'issues': [], 'source': source,
                      'pdf_sha256': sha(folder / 'candidate.pdf'),
                      'markdown_sha256': sha(path), 'reviewed_pdf_pages': [1, 2], 'assets': []}
            save(folder / 'approved-review.json', review)
            verify_reviewed_candidate(folder, source, review['pdf_sha256'])
            for field, value in [('reviewed_pdf_pages', [1]), ('status', 'partial'),
                                 ('issues', ['unresolved source'])]:
                changed = {**review, field: value}
                save(folder / 'approved-review.json', changed)
                with self.assertRaises(ValueError):
                    verify_reviewed_candidate(folder, source, review['pdf_sha256'])
            save(folder / 'approved-review.json', review)
            changed_source = copy.deepcopy(source)
            changed_source['locator']['pages'] = [2, 3]
            with self.assertRaises(ValueError):
                verify_reviewed_candidate(folder, changed_source, review['pdf_sha256'])


if __name__ == '__main__':
    unittest.main()
