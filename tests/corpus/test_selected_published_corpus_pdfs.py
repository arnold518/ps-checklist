"""Shared publication excerpts keep their task boundary, original and provenance."""
from pathlib import Path
import sys
import tempfile
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from corpus.export_problem_corpus import PdfStore
from corpus.check_problem_corpus import same_region, same_region_links
from corpus.packet_corpus_equivalence import EXCERPT_NAVIGATION
from corpus.sources.published_corpus_pdfs import REVIEWED_FORMAT, SELECTED_FORMAT, digest, git_blob, materialize_pdf, validate_pdf


class SelectedPublicationPdfs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = {'binding_format':SELECTED_FORMAT, 'pages':1, 'navigation_policy':None,
            'selection':{'regions':[{'page':1, 'box':[0, 0, 200, 120]}]},
            'content_review':{'native_anchors':[
                {'page':1, 'box':[0, 0, 200, 40], 'text':'Task A'},
                {'page':1, 'box':[0, 40, 200, 90], 'text':'Native explanation'}]}}
        with fitz.open() as document:
            page = document.new_page(width=200, height=240)
            page.insert_text((20, 25), 'Task A')
            page.insert_text((20, 65), 'Native explanation')
            page.insert_text((20, 165), 'Task B: unrelated text')
            page.insert_link({'kind':fitz.LINK_GOTO, 'from':fitz.Rect(20, 70, 80, 85),
                'page':0, 'to':fitz.Point(20, 165)})
            self.body = document.tobytes()
        self.pin(self.body)

    def pin(self, body):
        self.body = body
        self.source.update(pdf_sha256=digest(body), git_blob_sha1=git_blob(body))
        self.native = self.root/'native.pdf'
        self.native.write_bytes(body)

    def published(self):
        locator, links = validate_pdf(self.body, self.source)
        return {'pdf':self.body, 'native_path':self.native,
            'source':{'url':'https://example.org/native.pdf', 'source_sha256':digest(self.body), 'locator':locator},
            'review':{'binding':self.source, 'pdf_sha256':digest(self.body)}, 'navigation_links':links}

    def test_crop_retains_native_marks_and_links_without_another_task(self):
        published = self.published()
        store = PdfStore(self.root/'corpus', self.root/'archive', {})
        selected = materialize_pdf(store, published)
        self.assertEqual(selected.kind, 'excerpt')
        self.assertEqual(self.native.read_bytes(), self.body)
        with fitz.open(selected.path) as excerpt, fitz.open(self.native) as original:
            self.assertIn('Native explanation', excerpt[0].get_text())
            self.assertNotIn('Task B', excerpt[0].get_text())
            self.assertTrue(same_region(excerpt[0], original, self.source['selection']['regions'][0]))
            self.assertTrue(same_region_links(excerpt[0], original[0], self.source['selection']['regions'][0], published['source']['url']))
            self.assertEqual(excerpt[0].get_links()[0]['uri'], 'https://example.org/native.pdf#page=1')

    def test_read_only_expected_hash_does_not_create_or_repair_objects(self):
        published = self.published()
        store = PdfStore(self.root/'corpus', self.root/'archive', {})
        expected = materialize_pdf(store, published, write=False)
        self.assertFalse(expected.path.exists())
        self.assertFalse((store.output/'objects').exists())
        actual = materialize_pdf(store, published)
        self.assertEqual((expected.digest, expected.kind), (actual.digest, actual.kind))
        actual.path.unlink()
        materialize_pdf(store, published, write=False)
        self.assertFalse(actual.path.exists())

    def test_anchor_from_another_task_cannot_validate_a_selected_task(self):
        self.source['content_review']['native_anchors'][1] = {
            'page':1, 'box':[0, 130, 200, 210], 'text':'Task B'}
        with self.assertRaisesRegex(ValueError, 'outside its task selection'):
            self.published()

    def test_missing_selection_cannot_silently_import_whole_booklet(self):
        self.source.pop('selection')
        with self.assertRaisesRegex(ValueError, 'reviewed task selection'):
            self.published()

    def test_old_format_cannot_silently_ignore_a_task_selection(self):
        self.source['binding_format'] = REVIEWED_FORMAT
        with self.assertRaisesRegex(ValueError, 'selected publication format'):
            self.published()

    def test_invalid_or_overlapping_regions_are_rejected(self):
        self.source['selection']['regions'].append({'page':1, 'box':[0, 100, 200, 150]})
        with self.assertRaisesRegex(ValueError, 'without overlap'):
            self.published()

    def test_region_selection_does_not_claim_full_page_navigation(self):
        self.source['navigation_policy'] = EXCERPT_NAVIGATION
        with self.assertRaisesRegex(ValueError, 'invalid task selection'):
            self.published()

    def test_a_source_image_cannot_be_cut_at_a_task_boundary(self):
        with fitz.open(stream=self.body) as document:
            pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 8, 8), False)
            pixels.clear_with(100)
            document[0].insert_image(fitz.Rect(90, 100, 130, 140), pixmap=pixels)
            self.pin(document.tobytes())
        with self.assertRaisesRegex(ValueError, 'clips a source image'):
            self.published()

    def test_visible_annotations_require_separate_review(self):
        with fitz.open(stream=self.body) as document:
            document[0].add_text_annot((80, 80), 'Review this annotation')
            self.pin(document.tobytes())
        with self.assertRaisesRegex(ValueError, 'annotations or form fields'):
            self.published()

    def test_whole_page_selection_keeps_closed_internal_navigation(self):
        self.source['navigation_policy'] = EXCERPT_NAVIGATION
        self.source['selection'] = {'pages':[1, 1], 'navigation':EXCERPT_NAVIGATION}
        published = self.published()
        selected = materialize_pdf(PdfStore(self.root/'corpus', self.root/'archive', {}), published)
        with fitz.open(selected.path) as excerpt:
            self.assertEqual(excerpt[0].get_links()[0]['kind'], fitz.LINK_GOTO)
            self.assertEqual(excerpt[0].get_links()[0]['page'], 0)


if __name__ == '__main__':
    unittest.main()
