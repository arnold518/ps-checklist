import copy
import unittest

from corpus.batches.problem_corpus_merge import counts, slots
from corpus.batches.problem_corpus_source_transition import compose, retained_slots


def fixture():
    old = {'url': 'https://example.org/original.pdf', 'source_sha256': 'a'*64,
           'contest_id': 'contest', 'locator': None}
    new = {**old, 'url': 'https://example.org/complete.pdf', 'source_sha256': 'c'*64}
    problem_pdf = {'kind': 'excerpt', 'sha256': 'd'*64, 'path': 'problem.pdf',
                   'source': {**old, 'locator': {'pages': [1, 1], 'heading': 'Problem A'}}}
    material = {'shared_candidates': [old], 'direct_sources': [], 'excluded_sources': [],
                'preferred_source': problem_pdf['source'], 'markdown_sources': [problem_pdf['source']],
                'markdown_status': 'partial', 'assets': [], 'pdf': problem_pdf}
    problems = {}
    for pid in ('p', 'q'):
        problems[pid] = {'memberships': [{'contest_id': 'contest'}], 'title': pid,
                         'materials': {'statement': copy.deepcopy(material),
                                       'editorial': copy.deepcopy(material)}}
    problems['q']['materials']['statement']['markdown_status'] = 'ready'
    contest_material = {'sources': [old], 'pdf': {'kind': 'archived', 'sha256': 'a'*64, 'path': 'contest.pdf'},
                        'order_status': 'verified', 'coverage_status': 'verified',
                        'original_order': {'source_sha256': 'a'*64},
                        'original_coverage': {'source_sha256': 'a'*64}, 'source_coverage_reviews': []}
    before = {'problems': problems, 'contests': {'contest': {'title': 'Example',
        'problems': [{'problemId': 'p'}, {'problemId': 'q'}],
        'materials': {'statement': contest_material, 'editorial': copy.deepcopy(contest_material)}}},
        'source_coverage_reviews': []}
    before['counts'] = counts(before)
    after = copy.deepcopy(before)
    for p in after['problems'].values():
        p['materials']['statement']['shared_candidates'].insert(0, new)
    target = after['problems']['p']['materials']['statement']
    target['pdf'] = {**target['pdf'], 'sha256': 'b'*64,
                     'source': {**target['pdf']['source'], **{k: new[k] for k in ('url', 'source_sha256')}}}
    target.update(markdown_status='ready', preferred_source=target['pdf']['source'],
                  markdown_sources=[target['pdf']['source']], source_figures=[])
    contest = after['contests']['contest']['materials']['statement']
    contest['sources'].insert(0, new)
    contest['pdf']['sha256'] = 'c'*64
    contest.update(original_order={'source_sha256': 'c'*64}, original_coverage={'source_sha256': 'c'*64},
                   source_coverage_reviews=['review'])
    after['source_coverage_reviews'] = [{'contest_id': 'contest', 'role': 'statement',
        'url': new['url'], 'source_sha256': 'c'*64}]
    after['counts'] = counts(after)
    return before, after, new


class SourceTransitionTests(unittest.TestCase):
    def compose(self, before, after, new):
        return compose(before, before, after, {'p'}, 'contest', 'statement', new['url'], new['source_sha256'])

    def test_only_explicit_defective_sources_are_replaced(self):
        before, after, new = fixture()
        result = self.compose(before, after, new)
        self.assertEqual(result['problems']['q']['materials']['statement']['pdf'],
                         before['problems']['q']['materials']['statement']['pdf'])
        self.assertEqual(result['problems']['p']['materials']['editorial'],
                         before['problems']['p']['materials']['editorial'])
        self.assertEqual(len(slots(result)), len(slots(before)))

    def test_intact_ready_statement_must_stay_ready_and_unchanged(self):
        before, after, new = fixture()
        after['problems']['q']['materials']['statement']['markdown_status'] = 'partial'
        with self.assertRaisesRegex(ValueError, 'intact selected source'):
            self.compose(before, after, new)

    def test_editorial_changes_are_rejected(self):
        before, after, new = fixture()
        after['problems']['p']['materials']['editorial']['assets'] = [{'sha256': 'e'*64}]
        with self.assertRaisesRegex(ValueError, 'unrelated role'):
            self.compose(before, after, new)

    def test_original_source_inventory_cannot_be_discarded(self):
        before, after, new = fixture()
        after['problems']['p']['materials']['statement']['shared_candidates'].pop()
        with self.assertRaisesRegex(ValueError, 'retained source inventory'):
            self.compose(before, after, new)

    def test_a_changed_source_edition_or_task_locator_is_rejected(self):
        for field, value in [('source_sha256', 'f'*64), ('locator', {'pages': [2, 2]})]:
            before, after, new = fixture()
            after['problems']['p']['materials']['statement']['pdf']['source'][field] = value
            with self.assertRaisesRegex(ValueError, 'exact new edition'):
                self.compose(before, after, new)

    def test_incomplete_contest_scope_is_rejected(self):
        before, after, new = fixture()
        after['problems'].pop('q')
        with self.assertRaisesRegex(ValueError, 'complete membership closure'):
            self.compose(before, after, new)

    def test_new_booklet_requires_a_checked_complete_coverage_review(self):
        before, after, new = fixture()
        after['source_coverage_reviews'] = []
        with self.assertRaisesRegex(ValueError, 'coverage review'):
            self.compose(before, after, new)

    def test_every_retired_slot_preserves_exact_original_provenance(self):
        before, after, new = fixture()
        result = self.compose(before, after, new)
        records = [{'slot': list(k), 'pdf': copy.deepcopy(pdf)} for k, pdf in slots(before).items()
                   if slots(result).get(k) != pdf]
        self.assertEqual(len(retained_slots(before, result, records)), 2)
        with self.assertRaisesRegex(ValueError, 'exact retired'):
            retained_slots(before, result, records[:-1])
        records[0]['pdf']['source']['url'] = new['url']
        with self.assertRaisesRegex(ValueError, 'exact retired'):
            retained_slots(before, result, records)


if __name__ == '__main__':
    unittest.main()
