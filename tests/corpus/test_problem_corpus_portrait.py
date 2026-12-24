"""Native portrait splits retain summary tables, continuation text and artwork."""
import copy
import unittest

import fitz

from corpus.batches.problem_corpus_portrait import native_artwork_selection, propose


class PortraitBookTests(unittest.TestCase):
    def fixture(self):
        document = fitz.open()
        for number in range(1, 4):
            page = document.new_page(width=400, height=500)
            page.insert_text((25, 22), 'ICPC 2020 Finals publication context', fontsize=9)
            page.draw_line((20, 40), (380, 40))
            page.draw_line((20, 460), (380, 460))
            page.insert_text((160, 480), f'Page {number} of 3', fontsize=9)
        page = document[0]
        page.insert_text((25, 65), 'Problems summary', fontsize=14)
        page.insert_text((25, 88), 'All-task author and statistics table', fontsize=10)
        for y in (95, 105):
            page.draw_line((20, y), (380, y))
        page.insert_text((25, 145), 'Problem A. First task', fontsize=14)
        page.insert_text((25, 175), 'First native body.', fontsize=10)
        page = document[1]
        page.insert_text((25, 65), 'First task continuation.', fontsize=10)
        page.draw_circle((150, 105), 20)
        pixmap = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 2, 2), True)
        pixmap.clear_with(128)
        page.insert_image(fitz.Rect(220, 85, 250, 115), stream=pixmap.tobytes('png'))
        page.insert_text((25, 180), 'Problem B. Second task', fontsize=14)
        page.insert_text((25, 210), 'Second native body.', fontsize=10)
        page = document[2]
        page.insert_text((25, 65), 'Second task continuation.', fontsize=10)
        page.insert_text((25, 140), 'Problem C. Third task', fontsize=14)
        page.insert_text((25, 165), 'Third native body.', fontsize=10)
        members = [{'index': i, 'problemId': i} for i in 'ABC']
        titles = dict(zip('ABC', [['First task'], ['Second task'], ['Third task']]))
        return document, members, titles

    def test_summary_is_shared_and_vectors_images_and_continuations_stay_owned(self):
        document, members, titles = self.fixture()
        with document:
            regions, audits = propose(document, members, titles, 2020)
            self.assertEqual(set(regions), set('ABC'))
            for pid in 'ABC':
                summaries = [r for r in regions[pid] if r.get('context')
                             and 'Problems summary' in document[r['page']-1].get_text(clip=fitz.Rect(r['box']))]
                self.assertEqual(len(summaries), 1)
            self.assertEqual({r['page'] for r in regions['A']}, {1, 2})
            self.assertEqual({r['page'] for r in regions['B']}, {1, 2, 3})
            artwork = native_artwork_selection(document, regions['A'])
            self.assertTrue(any(p == 2 and kind == 'images' for p, kind, *_ in artwork))
            self.assertTrue(any(p == 2 and kind == 'drawings' for p, kind, *_ in artwork))
            for pid in 'BC':
                self.assertFalse(any(p == 2 and kind == 'images'
                                     for p, kind, *_ in native_artwork_selection(document, regions[pid])))
            self.assertTrue(all(p['all_native_ink_covered'] for p in audits))
            self.assertTrue(all(p['no_cuts_cross_native_ink'] for p in audits))

    def test_table_rules_are_not_misidentified_as_publication_borders(self):
        document, members, titles = self.fixture()
        with document:
            regions, _ = propose(document, members, titles, 2020)
            self.assertEqual(regions['A'][0]['box'][3], 42)
            self.assertEqual(regions['A'][-1]['box'][1], 458)

    def test_introductory_material_requires_an_explicit_shared_summary(self):
        document, members, titles = self.fixture()
        document[0].add_redact_annot(fitz.Rect(20, 47, 300, 70))
        document[0].apply_redactions()
        document[0].insert_text((25, 65), 'Unidentified preceding material', fontsize=14)
        with document, self.assertRaisesRegex(ValueError, 'shared-summary'):
            propose(document, members, titles, 2020)

    def test_title_or_complete_lineup_mismatch_is_rejected(self):
        for field in ('title', 'lineup'):
            document, members, titles = self.fixture()
            if field == 'title':
                titles['B'] = ['Different task']
            else:
                members = members[:-1]
            with document, self.subTest(field=field), self.assertRaises(ValueError):
                propose(document, members, titles, 2020)

    def test_missing_physical_footer_cannot_be_ignored(self):
        document, members, titles = self.fixture()
        document[1].add_redact_annot(fitz.Rect(150, 465, 300, 490))
        document[1].apply_redactions()
        with document, self.assertRaisesRegex(ValueError, 'pagination'):
            propose(document, members, titles, 2020)

    def test_publication_year_is_bound(self):
        document, members, titles = self.fixture()
        with document, self.assertRaisesRegex(ValueError, 'contest year'):
            propose(document, members, titles, 2021)

    def test_vector_spanning_two_tasks_cannot_be_cut_or_lost(self):
        document, members, titles = self.fixture()
        document[2].draw_line((350, 70), (350, 180))
        with document, self.assertRaisesRegex(ValueError, 'boundary crosses native'):
            propose(document, members, titles, 2020)

    def test_navigation_and_annotations_require_another_profile(self):
        for kind in ('annotation', 'toc'):
            document, members, titles = self.fixture()
            if kind == 'annotation':
                document[0].add_text_annot((300, 300), 'Must not disappear')
            else:
                document.set_toc([[1, 'Native navigation', 1]])
            with document, self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'annotations|navigation'):
                propose(document, members, titles, 2020)

    def test_inconsistent_publication_context_is_rejected(self):
        document, members, titles = self.fixture()
        document[1].insert_text((25, 33), 'Different reprint context', fontsize=8)
        with document, self.assertRaisesRegex(ValueError, 'publication context'):
            propose(document, members, titles, 2020)

    def test_ambiguous_lineup_is_rejected(self):
        document, members, titles = self.fixture()
        members.append(copy.deepcopy(members[0]))
        with document, self.assertRaisesRegex(ValueError, 'unambiguous'):
            propose(document, members, titles, 2020)


if __name__ == '__main__':
    unittest.main()
