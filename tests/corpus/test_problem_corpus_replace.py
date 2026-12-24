from argparse import Namespace
from contextlib import contextmanager
import gzip
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from corpus.batches import problem_corpus_replace as replacement
from corpus.problem_corpus_pipeline import save, sha


class ReplacementTransactionTests(unittest.TestCase):
    def test_preparation_rejects_an_unverified_dependency_before_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); corpus, previous, stage = root/'corpus', root/'previous', root/'stage'
            corpus.mkdir(); (corpus/'manifest.json').write_bytes(b'{}')
            save(previous/'batch-summary.json', {'status': 'passed', 'manifest_sha256': sha(corpus/'manifest.json')})
            save(stage/'scope-completed.json', {'dependency_expected_manifest_sha256': '0'*64})
            work = corpus/'inputs/repair'
            with self.assertRaisesRegex(ValueError, 'verified predecessor'):
                replacement.prepare(Namespace(corpus=corpus, previous_checkpoint=previous,
                                               stage=stage, work=work, name='repair'))
            self.assertFalse(work.exists())

    def test_freeze_rejects_a_corrupt_retained_manifest_before_creating_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); corpus, work = root/'corpus', root/'work'
            corpus.mkdir(); work.mkdir(); (corpus/'manifest.json').write_bytes(b'{}')
            (work/'expected-manifest.json.gz').write_bytes(gzip.compress(b'[]'))
            plan = {'corpus': str(corpus), 'previous_checkpoint': str(root/'previous'),
                    'checkpoint_name': 'repair', 'expected_manifest_sha256': sha(corpus/'manifest.json')}
            with self.assertRaisesRegex(ValueError, 'retained expected manifest'):
                replacement.freeze(work, plan, {})
            self.assertFalse((corpus/'checkpoints/repair').exists())
            self.assertFalse((corpus/'checkpoints/repair.staging').exists())

    def test_a_changed_sealed_input_stops_before_any_installation(self):
        @contextmanager
        def lock(*args):
            yield

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); work, corpus = root/'work', root/'corpus'
            work.mkdir(); corpus.mkdir()
            original = work/'before.json'; original.write_bytes(b'original source bytes')
            save(work/'plan.json', {'corpus': str(corpus)})
            save(work/'prepared-inputs.json', {'before.json': sha(original)})
            original.write_bytes(b'changed source bytes')
            sentinel = corpus/'source.json'; sentinel.write_bytes(b'untouched')
            with patch.object(replacement, 'global_writer', lock), self.assertRaisesRegex(ValueError, 'sealed preparation'):
                replacement.run(work)
            self.assertEqual(sentinel.read_bytes(), b'untouched')
            self.assertFalse((work/'installed.json').exists())


if __name__ == '__main__':
    unittest.main()
