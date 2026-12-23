import hashlib
from pathlib import Path
import tempfile
import unittest

import fitz

from scripts import problem_corpus_linked_slides as frozen
from scripts import problem_corpus_widget_slides as widget
from scripts import problem_corpus_widget_runtime as runtime
from scripts.presentation_corpus_navigation import append_annotation, presentation_state


class WidgetSlideTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / 'source.pdf'
        with fitz.open() as doc:
            for title in ['NWERC 2024', 'A: Example', 'B: Other']:
                page = doc.new_page(width=360, height=270)
                page.insert_text((30, 40), title)
            names = doc.get_new_xref()
            doc.update_object(names, '<< /Dests << /Names [(target) [' + str(doc.page_xref(2)) + ' 0 R /XYZ 20 250 0]] >> >>')
            doc.xref_set_key(doc.pdf_catalog(), 'Names', str(names) + ' 0 R')
            doc.xref_set_key(doc.pdf_catalog(), 'OpenAction', '<< /S /GoTo /D [' + str(doc.page_xref(0)) + ' 0 R /Fit] >>')
            doc.set_metadata({'title': 'Source edition', 'author': 'Native author'})
            for number in range(3):
                doc.xref_set_key(doc.page_xref(number), 'Trans', '<</S/R>>')
                append_annotation(doc, number, '<< /Type /Annot /Subtype /Widget /FT /Btn /Ff 65537 /Rect [1 260 4 263] /T (pbs@ARFix@' + str(number+1) + ') >>')
                append_annotation(doc, number, '<< /Type /Annot /Subtype /Link /Rect [10 10 20 20] /Border [0 0 0] /A << /S /GoTo /D (target) >> >>')
            doc.save(self.path)
        self.locator = {'context_pages': [[1, 1]], 'pages': [2, 2], 'navigation': widget.POLICY}

    def tearDown(self):
        self.temporary.cleanup()

    def digest(self):
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def rewrite(self, change):
        with fitz.open(self.path) as doc:
            change(doc)
            data = doc.tobytes()
        self.path.write_bytes(data)

    def test_native_widgets_transition_links_initial_view_pixels_and_metadata(self):
        before = self.path.read_bytes()
        with fitz.open(self.path) as source:
            data, proof = widget.create_excerpt(source, self.locator, self.digest())
            with fitz.open(stream=data, filetype='pdf') as derived:
                self.assertEqual(proof['whole_native_pages_pixel_identical'], 2)
                self.assertEqual(presentation_state(source[1]), presentation_state(derived[1]))
                self.assertEqual(derived.metadata, source.metadata)
                self.assertEqual(derived.xref_get_key(derived.pdf_catalog(), 'AcroForm')[0], 'null')
                self.assertEqual(widget.page_navigation(derived[0])[0]['target']['type'], 'uri')
        self.assertEqual(before, self.path.read_bytes())

    def test_frozen_policy_still_rejects_widgets(self):
        with fitz.open(self.path) as source, self.assertRaisesRegex(ValueError, 'widgets'):
            frozen.create_excerpt(source, self.locator, self.digest())

    def test_extra_widget_action_rejected(self):
        self.rewrite(lambda doc: doc.xref_set_key(widget.annotation_xrefs(doc[0])[0], 'A', '<< /S /JavaScript /JS (x) >>'))
        with fitz.open(self.path) as source, self.assertRaises(ValueError):
            widget.create_excerpt(source, self.locator, self.digest())

    def test_active_form_and_transition_rejected(self):
        for change in [lambda doc: doc.xref_set_key(doc.pdf_catalog(), 'AcroForm', '<< /Fields [] >>'),
                       lambda doc: doc.xref_set_key(doc.page_xref(0), 'Trans', '<</S/Dissolve>>')]:
            with self.subTest(change=change):
                with fitz.open(self.path) as source:
                    change(source)
                    with self.assertRaises(ValueError):
                        widget.inspect_source(source)

    def test_changed_widget_or_metadata_detected(self):
        with fitz.open(self.path) as source:
            data, _ = widget.create_excerpt(source, self.locator, self.digest())
            for change in [lambda doc: doc.xref_set_key(widget.annotation_xrefs(doc[0])[-1], 'T', '(pbs@ARFix@99)'),
                           lambda doc: doc.set_metadata({'title': 'Altered'})]:
                with fitz.open(stream=data, filetype='pdf') as derived, self.assertRaises(ValueError):
                    change(derived)
                    widget.verify_excerpt(source, derived, self.locator, self.digest())

    def test_runtime_restores_bindings_and_accepts_both_policies(self):
        before = runtime.exporter.PdfStore
        with runtime.enabled():
            self.assertIs(runtime.exporter.PdfStore, runtime.PdfStore)
            for policy in [widget.POLICY, frozen.POLICY]:
                runtime.check_navigation_locator({**self.locator, 'navigation': policy, 'navigation_original_sha256': self.digest()})
        self.assertIs(runtime.exporter.PdfStore, before)


if __name__ == '__main__':
    unittest.main()
