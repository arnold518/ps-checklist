import hashlib
from pathlib import Path
import tempfile
import unittest

import fitz

from corpus import problem_corpus_linked_runtime as runtime
from corpus import export_problem_corpus as exporter
from corpus import packet_corpus_equivalence as packets
from tests.corpus.test_problem_corpus_linked_slides import LinkedSlideTests


class LinkedRuntimeTests(LinkedSlideTests):
    def test_store_retains_original_and_readonly_check_writes_nothing(self):
        locator = {**self.locator, 'navigation': runtime.linked.POLICY,
                   'navigation_original_sha256': self.digest()}
        output = Path(self.temporary.name) / 'corpus'
        store = runtime.PdfStore(output, self.path.parent, {})
        original = exporter.Pdf(self.digest(), self.path, 'archived')
        derived = store.selected_pdf({}, locator, original=original)
        self.assertEqual(derived.kind, 'excerpt')
        retained = output / 'objects' / (self.digest() + '.pdf')
        self.assertEqual(retained.read_bytes(), self.path.read_bytes())
        before = {str(p): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                  for p in output.rglob('*') if p.is_file()}
        with runtime.enabled():
            same = store.selected_pdf({}, locator, original=original, write=False)
            with fitz.open(self.path) as source, fitz.open(derived.path) as target:
                self.assertEqual(runtime.checker.check_selected_navigation(target, source, locator), 4)
        self.assertEqual(same, derived)
        self.assertEqual(before, {str(p): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                                 for p in output.rglob('*') if p.is_file()})
        retained.unlink()
        with self.assertRaises(ValueError):
            store.selected_pdf({}, locator, original=original, write=False)

    def test_runtime_restores_frozen_bindings_even_after_failure(self):
        old_store, old_page = exporter.PdfStore, packets.page_navigation
        with self.assertRaisesRegex(RuntimeError, 'probe'):
            with runtime.enabled():
                self.assertIs(exporter.PdfStore, runtime.PdfStore)
                with runtime.enabled():
                    self.assertIs(packets.page_navigation, runtime.page_navigation)
                self.assertIs(packets.page_navigation, runtime.page_navigation)
                raise RuntimeError('probe')
        self.assertIs(exporter.PdfStore, old_store)
        self.assertIs(packets.page_navigation, old_page)
        with self.assertRaises(ValueError):
            packets.check_navigation_locator({**self.locator, 'navigation': runtime.linked.POLICY})

    def test_invalid_provenance_and_old_unknown_policy_remain_rejected(self):
        with runtime.enabled():
            for locator in ({**self.locator, 'navigation': runtime.linked.POLICY},
                            {**self.locator, 'navigation': 'invented-policy'}):
                with self.assertRaises(ValueError):
                    exporter.check_navigation_locator(locator)


if __name__ == '__main__':
    unittest.main()
