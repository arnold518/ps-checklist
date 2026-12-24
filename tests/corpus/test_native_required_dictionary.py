"""Required native data remains byte exact and available in problem/contest PDFs."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

from bs4 import BeautifulSoup
import fitz

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.recorded import recorded_path
from corpus.sources.archived_usaco_editorials import selected
from corpus.sources.classic_bzoj_corpus_statements import digest
from corpus.export_problem_corpus import catalog_records, read_json
from corpus.sources.native_scrabble_data import (CARRIER, CARRIER_SHA, DICTIONARY_SHA, PDF_MARKER,
    URL, dictionary_source, copy_required_data, verify_required_data)
from corpus.sources.usaco_release_zip import archive_contents, content


class RequiredNativeDictionary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = ROOT / 'outputs/problem-corpus/inputs/usaco-three-release-29-editorials'
        cls.output = recorded_path(read_json(cls.work / 'draft-preparation.json')['output'])
        cls.pid = 'a2ac36fd-3f2e-4eda-97c8-8205808f3272'
        cls.contests, cls.problems, cls.memberships = catalog_records(read_json(cls.output / 'inputs/catalog.json'), set())
        cls.statement = next(s for s in read_json(cls.work / 'statement-bindings.json') if s['problem_id'] == cls.pid)
        cls.editorial = next(s for s in read_json(cls.work / 'draft-bindings.json') if s['problem_id'] == cls.pid)
        cls.files = archive_contents((cls.output / cls.statement['archive']['path']).read_bytes())

    def selection(self, role):
        s = self.statement if role == 'statement' else self.editorial
        if role == 'statement':
            return content(self.output, s, self.problems[self.pid], self.contests[s['contest_id']], self.problems)
        return selected(self.output, s, self.problems[self.pid], self.memberships[self.pid], self.contests, self.problems)

    def pdf(self, role):
        family = 'judge-statements' if role == 'statement' else 'repository-editorials'
        return self.output / 'inputs' / family / self.pid / (role + '.pdf')

    def test_original_dictionary_and_all_ten_case_answers(self):
        body, review, cases = dictionary_source(self.files[CARRIER])
        self.assertEqual(digest(body), DICTIONARY_SHA)
        self.assertEqual(digest(self.files[CARRIER]), CARRIER_SHA)
        self.assertEqual(len(body.decode('ascii').splitlines()), 24830)
        self.assertEqual(review['native_runtime_filename'], 'dict.txt')
        self.assertEqual(len(cases), 10)
        self.assertEqual(cases[0]['native_answer'], 'TAX')
        self.assertEqual(cases[-1]['native_answer'], 'UNCHARACTERISTICALLY')

    def test_changed_native_carrier_is_rejected(self):
        with self.assertRaises(ValueError):
            dictionary_source(self.files[CARRIER] + b'changed')

    def test_local_dictionary_link_preserves_original_printed_URL(self):
        selection = self.selection('statement')
        tree = BeautifulSoup(selection['markdown'], 'html5lib')
        link = tree.find('a', string=URL)
        self.assertIsNotNone(link)
        self.assertEqual(link['download'], 'dict.txt')
        self.assertEqual(link.get_text(), URL)
        path = (self.output / 'problems' / link['href']).resolve()
        self.assertEqual(digest(path.read_bytes()), DICTIONARY_SHA)
        self.assertTrue(link['href'].startswith('../attachments/'))

    def test_statement_and_native_data_blank_case_counts_agree(self):
        selection = self.selection('statement')
        words = ' '.join(selection['visible_text'].split())
        self.assertIn('Only three of the test data inputs will contain one or more blanks.', words)
        record = selection['binding']['attachments'][0]
        self.assertEqual(record['native_statement_blank_case_claim'], 3)
        self.assertEqual(record['native_carrier_blank_cases'], [8, 9, 10])
        self.assertEqual(record['original_native_filename_aliases'], ['scrab.dict.txt', 'dict.txt'])

    def test_both_problem_PDFs_embed_exact_dictionary_without_page_changes(self):
        for role, family in [('statement', 'judge-statements'), ('editorial', 'repository-editorials')]:
            old = self.work / 'before/scrabble-before-required-data' / family / (role + '.pdf')
            with fitz.open(self.pdf(role)) as current, fitz.open(old) as before:
                self.assertEqual(digest(current.embfile_get('dict.txt')), DICTIONARY_SHA)
                self.assertEqual(current[0].get_pixmap(alpha=False).samples, before[0].get_pixmap(alpha=False).samples)
                self.assertTrue(verify_required_data(current, self.selection(role))['native_required_dictionary_file_byte_checked'])

    def test_missing_embedded_dictionary_is_rejected(self):
        with fitz.open(self.pdf('statement')) as document:
            document.embfile_del('dict.txt')
            with self.assertRaises(ValueError):
                verify_required_data(document, self.selection('statement'))

    def test_contest_required_data_copy_and_collision_guard(self):
        with fitz.open(self.pdf('statement')) as source, fitz.open() as target:
            target.new_page()
            copy_required_data(target, source)
            self.assertEqual(digest(target.embfile_get('dict.txt')), DICTIONARY_SHA)
            copy_required_data(target, source)
            self.assertEqual(target.embfile_names(), ['dict.txt'])
        with fitz.open(self.pdf('statement')) as source, fitz.open() as target:
            target.new_page()
            target.embfile_add('dict.txt', b'wrong', desc=PDF_MARKER)
            with self.assertRaisesRegex(ValueError, 'Conflicting required source filenames'):
                copy_required_data(target, source)

    def test_legacy_image_embeds_do_not_change_contest_copy_behavior(self):
        with fitz.open() as source, fitz.open() as target:
            source.new_page(); target.new_page()
            source.embfile_add('old-native.gif', b'original-image-context', desc='Complete unchanged native image')
            copy_required_data(target, source)
            self.assertEqual(target.embfile_names(), [])

    def test_contest_copy_preserves_attachment_dates_and_is_independent_of_clock(self):
        from corpus.export_problem_corpus import copied_pdf_bytes
        results = []
        with fitz.open(self.pdf('statement')) as source:
            original = source.embfile_info('dict.txt')
            for clock in ('D:20000101000000Z', 'D:20991231235959Z'):
                clock_reader = Mock(return_value=clock)
                with patch.dict(fitz.Document.embfile_add.__globals__, {'get_pdf_now': clock_reader}), fitz.open() as target:
                    target.new_page()
                    copy_required_data(target, source)
                    copied = target.embfile_info('dict.txt')
                    for field in ('filename', 'ufilename', 'description', 'creationDate', 'modDate'):
                        self.assertEqual(copied[field], original[field])
                    results.append(copied_pdf_bytes(target))
                clock_reader.assert_called_once()
        self.assertEqual(results[0], results[1])


if __name__ == '__main__':
    unittest.main()
