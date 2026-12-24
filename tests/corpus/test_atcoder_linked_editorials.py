"""Regress source equivalence, separate credits and original mixed-language code grids."""

import copy
import json
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
import fitz
from playwright.sync_api import sync_playwright

from corpus.recorded import recorded_path
from corpus.sources.atcoder_linked_editorials import PROFILES, selected, import_editorial, validate_review, verify_pdf
from corpus.sources.classic_bzoj_corpus_statements import digest, visible
from corpus.export_problem_corpus import catalog_records, read_json, write_file
from corpus.sources.native_unicode_code import measure, verify as verify_code

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'outputs/problem-corpus/inputs/atcoder-linked-native-editorials'
RESEARCH = ROOT / 'outputs/problem-corpus/inputs/atcoder-fiber-linked-editorial-research'
OUTPUT = recorded_path(read_json(WORK / 'draft-preparation.json')['output'])
RENDERINGS = RESEARCH / 'first-print-v1'
PID = 'a25c8335-ee54-4c84-a573-6cbb0f297a5b'


class LinkedAtCoderEditorialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contests, cls.problems, cls.memberships = catalog_records(read_json(OUTPUT / 'inputs/catalog.json'), set())
        cls.source = read_json(WORK / 'draft-bindings.json')[0]
        cls.selection = selected(OUTPUT, cls.source, cls.problems[PID], cls.memberships[PID], cls.contests)

    def select(self, *, output=OUTPUT, source=None, problem=None, contests=None):
        return selected(output, source or self.source, problem or self.problems[PID],
                        self.memberships[PID], contests or self.contests)

    def fixture(self, output):
        def gather(value):
            if isinstance(value, dict):
                for child in value.values():
                    gather(child)
            elif isinstance(value, list):
                for child in value:
                    gather(child)
            elif isinstance(value, str) and value.startswith('inputs/') and (OUTPUT / value).is_file():
                target = output / value
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(OUTPUT / value, target)
        gather(self.source)

    def test_both_complete_original_source_parts_and_headings_match_the_reviewed_bundle(self):
        value = self.selection
        self.assertEqual(value['markdown'], (RENDERINGS / 'editorial.md').read_text())
        self.assertEqual(value['lowered_html'], (RENDERINGS / 'editorial.lowered.html').read_text())
        tree = BeautifulSoup(value['markdown'], 'html5lib')
        self.assertEqual(len(tree.select('h2')), 2)
        self.assertIn('Fiber', tree.h2.get_text())
        self.assertIn('Connect Cities', tree.select('h2')[1].get_text())
        self.assertEqual(len(value['source']['source_parts']), 2)
        self.assertEqual(len(value['binding']['separately_attributed_original_parts']), 2)
        self.assertNotEqual(value['body'], value['linked_original_body'])

    def test_original_task_version_and_its_diagram_remain_distinct_from_the_linked_task(self):
        source = self.source
        self.assertNotEqual(source['original_task']['url'], source['linked_task']['url'])
        self.assertEqual(source['original_task']['url'], self.problems[PID]['link']['atcoder'])
        original = read_json(OUTPUT / source['original_task']['receipt']['path'])
        diagram = (OUTPUT / source['original_task']['diagram']['path']).read_bytes()
        self.assertEqual(original['assets'][0]['sha256'], digest(diagram))
        self.assertTrue(self.selection['binding']['original_and_linked_tasks_remain_distinct_versions'])
        self.assertIsNone(self.selection['source']['editorial_kind'])

    def test_original_pointer_links_exactly_the_retained_task_and_complete_editorial(self):
        body = BeautifulSoup(self.selection['markdown'], 'html5lib').select_one('article').find_all('div', recursive=False)[0]
        self.assertEqual({a['href'] for a in body.select('a[href]')},
            {self.source['linked_task']['url'], self.source['parts'][1]['url']})

    def test_wrong_catalog_role_kind_language_or_source_part_order_is_rejected(self):
        for field, changed in [('role', 'statement'), ('kind', 'official'), ('language', 'en'),
                               ('judge_url', self.source['linked_task']['url']), ('contest_id', 'wrong')]:
            source = copy.deepcopy(self.source)
            source[field] = changed
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.select(source=source)
        source = copy.deepcopy(self.source)
        source['parts'].reverse()
        with self.assertRaises(ValueError):
            self.select(source=source)

    def test_incomplete_membership_cannot_rebind_the_original_problem(self):
        contests = copy.deepcopy(self.contests)
        contests[self.source['contest_id']]['problems'] = []
        with self.assertRaises(ValueError):
            self.select(contests=contests)

    def test_native_japanese_code_comments_and_blank_lines_are_unchanged(self):
        original = BeautifulSoup((OUTPUT / self.source['parts'][1]['snapshot']['path']).read_bytes(), 'html5lib')
        expected = original.select_one('#main-container pre').get_text()
        self.assertEqual(sum(ord(c) > 127 for c in expected), 35)
        for field in ('markdown', 'lowered_html'):
            self.assertEqual(BeautifulSoup(self.selection[field], 'html5lib').pre.get_text(), expected)
        with fitz.open(RENDERINGS / 'editorial.pdf') as document:
            proof = verify_pdf(document, self.selection)
        self.assertEqual(proof['native_code_characters_position_checked'], 272)
        self.assertEqual(proof['native_non_ASCII_code_characters_checked'], 35)

    def test_current_native_browser_coordinates_match_the_preprint_source_witness_without_reprinting(self):
        with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
            actual = measure(browser, self.selection)
        expected = copy.deepcopy(self.selection['code_grid'])
        expected['source_only_before_first_PDF_print'] = False
        self.assertEqual(actual, expected)
        self.assertFalse(actual['source_only_before_first_PDF_print'])

    def test_source_task_equivalence_math_grid_and_original_diagram_mutations_are_rejected(self):
        records = [self.source['equivalence_review'], self.source['native_math_proof'], self.source['code_grid'],
                   self.source['original_task']['snapshot'], self.source['original_task']['diagram'],
                   self.source['parts'][1]['snapshot']]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output)
            for record in records:
                path = output / record['path']
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b'changed')
                    with self.subTest(path=path.name), self.assertRaises(ValueError):
                        self.select(output=output)
                finally:
                    path.write_bytes(original)

    def test_source_paths_and_linked_task_replacements_are_rejected(self):
        for changed in ('escape', 'another-task'):
            source = copy.deepcopy(self.source)
            if changed == 'escape':
                source['parts'][1]['snapshot']['path'] = '../outside.html'
            else:
                source['linked_task']['url'] = source['original_task']['url']
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                self.select(source=source)

    def test_returned_source_metadata_cannot_mutate_the_authoritative_profile(self):
        before = copy.deepcopy(PROFILES[PID])
        value = self.select()
        value['binding']['retained_source']['parts'].clear()
        value['source']['source_context'].clear()
        self.assertEqual(PROFILES[PID], before)

    def test_same_extracted_code_text_with_shifted_columns_or_collapsed_row_gap_is_rejected(self):
        original = (RENDERINGS / 'editorial.pdf').read_bytes()
        for label, dx, dy in [('horizontal', 2, 0), ('row-gap', 0, 18)]:
            with fitz.open(stream=original) as document:
                xref = document[0].get_contents()[0]
                stream = document.xref_stream(xref)
                match = re.search(rb'(/F\d+ 13\.3299999 Tf\s+1 0 0 -1 )([-\d.]+) ([-\d.]+)( Tm)', stream)
                self.assertIsNotNone(match)
                changed = match[1] + str(float(match[2])+dx).encode() + b' ' + str(float(match[3])+dy).encode() + match[4]
                document.update_stream(xref, stream[:match.start()] + changed + stream[match.end():])
                body = document.tobytes()
            with self.subTest(label=label), fitz.open(stream=body) as document:
                self.assertEqual(visible(document[0].get_text()), visible(self.selection['visible_text']))
                with self.assertRaises(ValueError):
                    verify_pdf(document, self.selection)

    def test_preprint_provenance_and_positive_row_pitch_are_required(self):
        for field in ('history', 'pitch'):
            profile = copy.deepcopy(self.selection['code_grid'])
            if field == 'history':
                profile['source_only_before_first_PDF_print'] = False
            else:
                profile['blocks'][0]['style']['line_height_css_px'] = 0
            with self.subTest(field=field), fitz.open(RENDERINGS / 'editorial.pdf') as document, self.assertRaises(ValueError):
                verify_code(document, self.selection, profile)

    def test_unicode_code_profile_rejects_an_extra_pdf_page(self):
        with fitz.open(RENDERINGS / 'editorial.pdf') as document:
            document.new_page()
            with self.assertRaises(ValueError):
                verify_code(document, self.selection, self.selection['code_grid'])

    def test_actual_retained_pdf_import_preserves_both_raw_parts_with_printing_disabled(self):
        from corpus.sources.repository_corpus_editorials import validate_review as validate_registry

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output)
            registry = output / 'registry.json'
            write_file(registry, (json.dumps({'schema_version': 1, 'sources': [self.source]}) + '\n').encode())
            with patch('corpus.sources.import_qoj_corpus_statements.render_statement', side_effect=AssertionError('Do not print again')):
                result = import_editorial(output, self.source, self.problems[PID], self.memberships[PID],
                    self.contests, retained_renderings=RENDERINGS)
            self.assertTrue(result['adopted_identical_previously_completed_rendering'])
            review = validate_registry(output, self.problems[PID], self.memberships[PID], registry,
                                       contests=self.contests, problems=self.problems)
            self.assertEqual(review['pdf'], (RENDERINGS / 'editorial.pdf').read_bytes())
            prefix = output / 'inputs/repository-editorials' / PID / 'editorial'
            self.assertEqual(prefix.with_suffix('.html').read_bytes(), self.selection['body'])
            self.assertEqual(prefix.with_suffix('.linked.html').read_bytes(), self.selection['linked_original_body'])
            with self.assertRaises(ValueError):
                import_editorial(output, self.source, self.problems[PID], self.memberships[PID],
                    self.contests, retained_renderings=RENDERINGS)

    def test_no_missing_source_or_rendering_is_invented(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output)
            self.assertIsNone(validate_review(output, self.source, self.problems[PID], self.memberships[PID], self.contests))
            with self.assertRaises(ValueError):
                import_editorial(output, self.source, self.problems[PID], self.memberships[PID],
                    self.contests, retained_renderings=None)
            self.assertFalse((output / 'inputs/repository-editorials' / PID / 'editorial.json').exists())


if __name__ == '__main__':
    unittest.main()
