import json
from pathlib import Path
import unittest

import fitz

from corpus import problem_corpus_linked_review as review
from corpus.export_problem_corpus import write_file
from tests.corpus import test_problem_corpus_linked_slides as fixtures


class LinkedReviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.LinkedSlideTests();self.fixture.setUp();self.addCleanup(self.fixture.tearDown)
        self.output=Path(self.fixture.temporary.name)/'corpus';digest=self.fixture.digest()
        locator={**self.fixture.locator,'navigation':review.native.linked.POLICY,'navigation_original_sha256':digest}
        with fitz.open(self.fixture.path) as source:
            data,_=review.native.linked.create_excerpt(source,locator,digest)
        write_file(self.output/'objects'/(digest+'.pdf'),self.fixture.path.read_bytes())
        self.original=self.output/'objects'/(digest+'.pdf')
        relative=Path('pdf/problems/a/editorial.pdf');write_file(self.output/relative,data)
        manifest={'problems':{'a':{'materials':{'editorial':{'pdf':{'path':str(relative),'source':{'locator':locator}}}}}}}
        write_file(self.output/'manifest.json',json.dumps(manifest).encode())

    def test_original_reference_closure_rejects_missing_or_changed_object(self):
        result=review.retained_originals(self.output)
        self.assertEqual(result['retained_linked_original_objects'],1)
        self.assertEqual(result['retained_linked_original_reference_checks'],1)
        self.assertEqual(result['retained_linked_original_named_redirects'],2)
        data=self.original.read_bytes();self.original.unlink()
        self.assertTrue(self.fixture.path.is_file())
        with self.assertRaises(ValueError):review.retained_originals(self.output)
        write_file(self.original,data+b' changed')
        with self.assertRaises(ValueError):review.retained_originals(self.output)

    def test_child_routing_is_explicit_and_preserves_all_arguments(self):
        command=['python','corpus/check_problem_corpus.py','--output','a path','--progress']
        self.assertEqual(review.routed_command(command),
            ['python','corpus/problem_corpus_linked_review.py','check','--output','a path','--progress'])
        self.assertEqual(command[1],'corpus/check_problem_corpus.py')
        with self.assertRaises(ValueError):review.routed_command(['python','unrecognized.py'])

    def test_runtime_bindings_restore_after_scope_failure(self):
        before=(review.native.checker.check_corpus,review.scope.check_corpus,review.integration.child)
        with self.assertRaisesRegex(RuntimeError,'probe'):
            with review.enabled():
                self.assertIsNot(review.integration.child,before[2]);raise RuntimeError('probe')
        self.assertEqual(before,(review.native.checker.check_corpus,review.scope.check_corpus,review.integration.child))


if __name__=='__main__':unittest.main()
