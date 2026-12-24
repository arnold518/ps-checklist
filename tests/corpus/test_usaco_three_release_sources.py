"""Exact original release lineups and native editorial layout artifacts."""

import copy
from pathlib import Path
import sys
import unittest

from bs4 import BeautifulSoup
import fitz

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.recorded import recorded_path
from corpus.sources.archived_usaco_editorials import selected, verify_code_grid
from corpus.sources.classic_bzoj_corpus_statements import visible
from corpus.export_problem_corpus import catalog_records, read_json
from corpus.sources.native_corpus_literals import profile, validate_structure, visible_text
from corpus.sources.usaco_release_zip import content, archive_contents, verify_statement_grid


class ThreeNativeReleases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = ROOT / 'outputs/problem-corpus/inputs/usaco-three-release-29-editorials'
        cls.output = recorded_path(read_json(cls.work / 'draft-preparation.json')['output'])
        cls.statements = read_json(cls.work / 'statement-bindings.json')
        cls.editorials = read_json(cls.work / 'draft-bindings.json')
        cls.contests, cls.problems, cls.memberships = catalog_records(
            read_json(cls.output / 'inputs/catalog.json'), set())

    def editorial(self, source):
        pid = source['problem_id']
        return selected(self.output, source, self.problems[pid], self.memberships[pid], self.contests, self.problems)

    def statement(self, source):
        return content(self.output, source, self.problems[source['problem_id']],
                       self.contests[source['contest_id']], self.problems)

    def source(self, code):
        return next(s for s in self.editorials if Path(s['file']).stem == code)

    def pdf(self, source, role='editorial'):
        family = 'repository-editorials' if role == 'editorial' else 'judge-statements'
        return self.output / 'inputs' / family / source['problem_id'] / (role + '.pdf')

    def test_all_29_native_original_task_sets(self):
        self.assertEqual(len(self.statements), 29)
        self.assertEqual(len({s['contest_id'] for s in self.statements}), 9)
        for source in self.statements:
            selection = self.statement(source)
            members = selection['binding']['native_complete_lineup']
            self.assertEqual({m['problem_id'] for m in members},
                             {m['problemId'] for m in self.contests[source['contest_id']]['problems']})
            self.assertIn(source['problem_id'], {m['problem_id'] for m in members})

    def test_native_numbering_stays_distinct_from_catalog_letters(self):
        for source in self.statements:
            members = self.statement(source)['binding']['native_complete_lineup']
            division = self.contests[source['contest_id']]['category'][-1]
            first = 11 if division == 'Bronze Division' else 6 if division == 'Silver Division' else 1
            self.assertEqual([m['native_number'] for m in members], list(range(first, first + len(members))))
            self.assertEqual([m['catalog_index'] for m in members], list('ABCD'[:len(members)]))

    def test_all_original_prefixes_retained_and_14_context_findings_covered(self):
        findings = read_json(ROOT / 'outputs/problem-corpus/inputs/usaco-next-native-release-inventory/native-vs-mirror-completeness-v1.json')
        missing = {r['problem_id'] for r in findings['findings']}
        self.assertEqual(len(missing), 14)
        self.assertTrue(missing <= {s['problem_id'] for s in self.statements})
        for source in self.statements:
            selection = self.statement(source)
            self.assertTrue(selection['binding']['native_source_context']['native_contest_scoring_instructions_preserved'])
            if source['archive']['url'].endswith('08nov.zip'):
                self.assertIn("ANNOUNCEMENT: If USACO's upgrade", selection['visible_text'])

    def test_all_29_original_header_images_available_and_not_article_figures(self):
        for source in self.editorials:
            selection = self.editorial(source)
            headers = selection['source']['source_context']['excluded_native_header_images']
            self.assertEqual(len(headers), 1)
            self.assertTrue(headers[0]['native_image_bytes_retained'])
            files = archive_contents((self.output / source['archive']['path']).read_bytes())
            self.assertIn(headers[0]['native_archive_member'], files)
            self.assertEqual(selection['assets'], [])

    def test_all_native_author_credits_and_code_preserved(self):
        for source in self.editorials:
            selection = self.editorial(source)
            actual = BeautifulSoup(selection['markdown'], 'html5lib')
            native = BeautifulSoup(selection['body'], 'html5lib')
            self.assertEqual(actual.h4.get_text(), native.h4.get_text())
            self.assertEqual([p.get_text() for p in actual.select('pre')],
                             [p.get_text() for p in native.select('pre')])
            self.assertIsNone(selection['source']['editorial_kind'])

    def test_auction_keeps_nested_empty_native_artifact(self):
        selection = self.editorial(self.source('auction'))
        tree = BeautifulSoup(selection['markdown'], 'html5lib')
        self.assertEqual(len(tree.select('pre')), 4)
        self.assertEqual(tree.select('pre')[3].get_text(), '')
        self.assertIsNotNone(tree.select('pre')[3].find_parent('pre'))
        validate_structure(tree, profile('auction'))

    def test_removing_empty_native_artifact_is_rejected(self):
        selection = self.editorial(self.source('auction'))
        tree = BeautifulSoup(selection['markdown'], 'html5lib')
        tree.select('pre')[3].decompose()
        with self.assertRaisesRegex(ValueError, 'explicit review'):
            validate_structure(tree, profile('auction'))

    def test_chkr_nested_native_list_numbers_are_visible_source_semantics(self):
        selection = self.editorial(self.source('chkr'))
        root = BeautifulSoup(selection['markdown'], 'html5lib').select_one('.qoj-native-source')
        self.assertEqual([len(o.find_all('li', recursive=False)) for o in root.select('ol')], [3, 2])
        self.assertEqual(len(visible(visible_text(root))) - len(visible(root.get_text())), 10)
        with fitz.open(self.pdf(self.source('chkr'))) as document:
            self.assertEqual(visible(document[0].get_text()), visible(visible_text(root)))
            proof = verify_code_grid(document, selection)
            self.assertEqual(proof['native_ordered_list_markers_checked'], 5)

    def test_changed_native_list_start_is_rejected(self):
        tree = BeautifulSoup(self.editorial(self.source('chkr'))['markdown'], 'html5lib')
        tree.ol['start'] = '9'
        with self.assertRaisesRegex(ValueError, 'numbering attributes'):
            validate_structure(tree, profile('chkr'))

    def test_toy_subscript_font_baseline_columns_and_line_box(self):
        source = self.source('toy')
        selection = self.editorial(source)
        tree = BeautifulSoup(selection['markdown'], 'html5lib')
        self.assertEqual(tree.select('pre')[1].sub.get_text(), 'i')
        self.assertTrue(selection['native_subscript_geometry']['source_only_measurement_no_PDF_coordinates_used'])
        with fitz.open(self.pdf(source)) as document:
            proof = verify_code_grid(document, selection)
            self.assertEqual(proof['native_inline_subscript_glyphs_grid_checked'], 1)

    def test_flattened_subscript_is_rejected(self):
        tree = BeautifulSoup(self.editorial(self.source('toy'))['markdown'], 'html5lib')
        tree.select('pre')[1].sub.unwrap()
        with self.assertRaisesRegex(ValueError, 'explicit review'):
            validate_structure(tree, profile('toy'))

    def test_unreviewed_uniform_font_geometry_cannot_pass_subscript_PDF(self):
        source = self.source('toy'); selection = self.editorial(source)
        selection['native_subscript_geometry'] = {**selection['native_subscript_geometry'], 'font_scale': 1.0}
        with fitz.open(self.pdf(source)) as document, self.assertRaises(ValueError):
            verify_code_grid(document, selection)

    def test_all_58_real_PDF_sources_and_literal_grids(self):
        for source in self.statements:
            with fitz.open(self.pdf(source, 'statement')) as document:
                self.assertGreater(verify_statement_grid(document, self.statement(source))['native_literal_statement_grid_characters_checked'], 0)
        for source in self.editorials:
            with fitz.open(self.pdf(source)) as document:
                verify_code_grid(document, self.editorial(source))

    def test_28_previously_printed_editorial_PDFs_reused(self):
        report = read_json(self.work / 'verified-editorial-renderings-v1/report.json')
        self.assertEqual(report['status'], 'passed')
        self.assertEqual(sum(r['mode'].startswith('unchanged') for r in report['completed']), 28)
        self.assertEqual(sum(r['mode'].startswith('first-print') for r in report['completed']), 1)

    def test_wrong_archive_edition_is_rejected(self):
        source = copy.deepcopy(self.source('auction'))
        other = self.source('chkr')
        source['archive']['url'] = other['archive']['url']
        source['archive']['sha256'] = other['archive']['sha256']
        with self.assertRaises(ValueError):
            self.editorial(source)

    def test_wrong_task_code_and_classification_are_rejected(self):
        for field, value in [('file', self.source('guard')['file']), ('kind', 'official')]:
            source = copy.deepcopy(self.source('auction')); source[field] = value
            with self.assertRaises(ValueError):
                self.editorial(source)


if __name__ == '__main__':
    unittest.main()
