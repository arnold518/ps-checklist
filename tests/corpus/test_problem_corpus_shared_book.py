"""Safe heading proposals must preserve cross-page content and reject ambiguity."""
import unittest

import fitz

from corpus.batches.problem_corpus_shared_book import normalized, propose


class SharedBookTests(unittest.TestCase):
    def document(self):
        document = fitz.open()
        for _ in range(2):
            page = document.new_page(width=400, height=500)
            page.insert_text((25, 22), 'Original event/date context', fontsize=9)
            page.draw_line((20, 40), (380, 40))
            page.draw_line((20, 460), (380, 460))
            page.insert_text((160, 480), 'Original footer', fontsize=9)
        document[0].insert_text((25, 65), 'Problem A. First task', fontsize=14)
        document[0].insert_text((25, 88), 'First native body.', fontsize=10)
        document[0].insert_text((25, 140), 'Problem B. Second task', fontsize=14)
        document[0].insert_text((25, 165), 'Second native body.', fontsize=10)
        document[1].insert_text((25, 65), 'Second task continuation.', fontsize=10)
        document[1].insert_text((25, 140), 'Problem C. Third task', fontsize=14)
        document[1].insert_text((25, 165), 'Third native body.', fontsize=10)
        members = [{'index': i, 'problemId': i} for i in 'ABC']
        problems = {i: {'title': title} for i, title in zip('ABC', ['First task', 'Second task', 'Third task'])}
        return document, members, problems

    def test_complete_mapping_keeps_continuations_and_shared_context(self):
        document, members, problems = self.document()
        with document:
            regions, audits = propose(document, members, problems)
            self.assertEqual(set(regions), set('ABC'))
            self.assertEqual({r['page'] for r in regions['B']}, {1, 2})
            self.assertTrue(all(a['all_native_ink_covered'] for a in audits))
            self.assertTrue(all(a['no_cuts_cross_native_ink'] for a in audits))
            self.assertEqual(sum(r.get('context', False) for r in regions['B']), 4)

    def test_wrong_title_does_not_get_a_guess(self):
        document, members, problems = self.document()
        problems['B']['title'] = 'Different task'
        with document, self.assertRaisesRegex(ValueError, 'title differs'):
            propose(document, members, problems)

    def test_missing_task_heading_rejects_booklet(self):
        document, members, problems = self.document()
        members.append({'index': 'D', 'problemId': 'D'})
        problems['D'] = {'title': 'Absent'}
        with document, self.assertRaisesRegex(ValueError, 'complete ordered contest lineup'):
            propose(document, members, problems)

    def test_path_crossing_a_heading_boundary_rejects_split(self):
        document, members, problems = self.document()
        # A real visual component crossing the proposed split cannot be dropped.
        document[0].draw_line((350, 70), (350, 180))
        with document, self.assertRaisesRegex(ValueError, 'boundary crosses native'):
            propose(document, members, problems)

    def test_annotations_require_a_separate_profile(self):
        document, members, problems = self.document()
        document[0].add_text_annot((40, 105), 'Must not disappear')
        with document, self.assertRaisesRegex(ValueError, 'navigation/annotations'):
            propose(document, members, problems)

    def test_identity_normalization_does_not_edit_native_text(self):
        original = 'Deﬁnitely Kate’s task'
        self.assertEqual(normalized(original), "Definitely Kate's task")
        self.assertEqual(original, 'Deﬁnitely Kate’s task')


if __name__ == '__main__':
    unittest.main()
