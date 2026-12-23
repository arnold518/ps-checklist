"""Regressions for complete Beamer navigation and inert helper preservation."""
from pathlib import Path
import sys
import tempfile
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.export_problem_corpus import Pdf, PdfStore, copied_pdf_bytes, insert_pdf_pages
from scripts.packet_corpus_equivalence import (
    PRESENTATION_NAVIGATION, page_navigation, same_navigation, same_page, selected_page_navigation,
)
from scripts.presentation_corpus_navigation import (
    annotation_xrefs, append_annotation, copy_presentation_state, insert_navigation,
    presentation_state, same_presentation_state,
)


class PresentationNavigation(unittest.TestCase):
    def setUp(self):
        self.document = fitz.open()
        self.addCleanup(self.document.close)
        for index in range(2):
            page = self.document.new_page(width=200, height=150)
            page.insert_text((20, 35), 'Slide ' + str(index + 1))
            page.draw_rect(fitz.Rect(20, 60, 100, 100), fill=(index, .2, .4))
        names = self.document.get_new_xref()
        self.document.update_object(names, f'<< /Dests << /Names [ (Navigation2) [ {self.document.page_xref(1)} 0 R /XYZ 20 120 1.25 ] ] >> >>')
        self.document.xref_set_key(self.document.pdf_catalog(), 'Names', f'{names} 0 R')
        append_annotation(self.document, 0, '<< /Type /Annot /Subtype /Link /Rect [20 10 40 20] /A << /S /GoTo /D (Navigation2) >> /Border [0 0 1] /C [.5 .5 .5] /H /N >>')
        append_annotation(self.document, 0, '<< /Type /Annot /Subtype /Link /Rect [38 10 55 20] /A << /S /Named /N /Find >> /Border [0 0 0] /C [1 0 0] /H /N >>')
        append_annotation(self.document, 0, '<< /Type /Annot /Subtype /Widget /Rect [1 145 4 148] /FT /Btn /Ff 65537 /T (pbs@ARFix@1) >>')
        self.document.xref_set_key(self.document.page_xref(0), 'Trans', '<</S/R>>')

    def navigation(self):
        return page_navigation(self.document[0], appearance=True, policy=PRESENTATION_NAVIGATION)

    def test_native_objects_include_viewer_action_omitted_by_sdk(self):
        links = self.navigation()
        self.assertEqual(len(links), 2)
        self.assertLess(len(self.document[0].get_links()), len(links))
        self.assertEqual(links[1]['target'], {'type': 'named-action', 'name': 'Find'})
        self.assertEqual(links[0]['target']['page'], 1)
        self.assertEqual(links[0]['target']['zoom'], 1.25)

    def test_copy_keeps_pixels_offsets_zoom_appearance_widget_and_transition(self):
        nav = [page_navigation(p, appearance=True, policy=PRESENTATION_NAVIGATION) for p in self.document]
        with fitz.open() as destination:
            destination.new_page(width=200, height=150)
            insert_pdf_pages(destination, self.document, links=False)
            insert_navigation(destination, nav, offset=1)
            for index, page in enumerate(self.document):
                copy_presentation_state(destination, page, index + 1)
            with fitz.open(stream=copied_pdf_bytes(destination)) as saved:
                for index, page in enumerate(self.document):
                    self.assertTrue(same_page(page, saved[index + 1]))
                    self.assertTrue(same_presentation_state(page, saved[index + 1]))
                    self.assertTrue(same_navigation(
                        page_navigation(page, offset=1, appearance=True, policy=PRESENTATION_NAVIGATION),
                        page_navigation(saved[index + 1], appearance=True, policy=PRESENTATION_NAVIGATION)))
                self.assertEqual(len(annotation_xrefs(saved[1])), 3)

    def test_generic_navigation_still_rejects_widgets(self):
        with self.assertRaisesRegex(ValueError, 'form fields'):
            page_navigation(self.document[0])

    def test_link_leaving_closed_selection_rejected(self):
        with self.assertRaisesRegex(ValueError, 'leaves the selected'):
            selected_page_navigation(self.document, {'pages': [1, 1], 'navigation': PRESENTATION_NAVIGATION})

    def test_chained_action_rejected(self):
        self.document.xref_set_key(annotation_xrefs(self.document[0])[0], 'A/Next', '<</S/Named/N/Find>>')
        with self.assertRaisesRegex(ValueError, 'chained action'):
            self.navigation()

    def test_unknown_viewer_action_rejected(self):
        self.document.xref_set_key(annotation_xrefs(self.document[0])[1], 'A/N', '/Print')
        with self.assertRaisesRegex(ValueError, 'viewer action'):
            self.navigation()

    def test_unreviewed_link_property_rejected(self):
        self.document.xref_set_key(annotation_xrefs(self.document[0])[0], 'AA', '<</E<</S/Named/N/Find>>>>')
        with self.assertRaisesRegex(ValueError, 'unreviewed properties'):
            self.navigation()

    def test_editable_widget_rejected(self):
        self.document.xref_set_key(annotation_xrefs(self.document[0])[2], 'Ff', '65536')
        with self.assertRaisesRegex(ValueError, 'unreviewed annotation or widget'):
            self.navigation()

    def test_widget_appearance_or_actions_rejected(self):
        self.document.xref_set_key(annotation_xrefs(self.document[0])[2], 'A', '<</S/Named/N/Find>>')
        with self.assertRaisesRegex(ValueError, 'unreviewed annotation or widget'):
            self.navigation()

    def test_real_interactive_form_rejected(self):
        self.document.xref_set_key(self.document.pdf_catalog(), 'AcroForm', '<</Fields[]>>')
        with self.assertRaisesRegex(ValueError, 'interactive form'):
            self.navigation()

    def test_unreviewed_transition_rejected(self):
        self.document.xref_set_key(self.document.page_xref(0), 'Trans', '<</S/Dissolve>>')
        with self.assertRaisesRegex(ValueError, 'transition'):
            self.navigation()

    def test_duplicate_helper_names_across_members_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'source.pdf'
            path.write_bytes(self.document.tobytes())
            store = PdfStore(root, root, {})
            pdf = Pdf('a' * 64, path, 'published_pdf')
            with self.assertRaisesRegex(ValueError, 'collide'):
                store.combine([pdf, pdf], navigation_members={0: PRESENTATION_NAVIGATION, 1: PRESENTATION_NAVIGATION})


if __name__ == '__main__':
    unittest.main()
