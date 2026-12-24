"""Original release provenance, full native context, diagrams and source identity."""

import copy
from io import BytesIO
from pathlib import Path
import sys
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from bs4 import BeautifulSoup
import fitz

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import catalog_records, read_json
from corpus.sources.usaco_release_zip import archive_contents, content, editorial, publication, PACKET
from corpus.sources.usaco_release_zip import verify_native_jpegs, verify_statement_grid


class NativeReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output = ROOT / 'storage/output/problem-corpus-oct08-drafts'
        work = ROOT / 'storage/output/problem-corpus/inputs/usaco-oct08-native-repair'
        cls.statements = read_json(work / 'statement-bindings.json')
        cls.editorials = read_json(work / 'draft-bindings.json')
        cls.contests, cls.problems, cls.memberships = catalog_records(
            read_json(cls.output / 'inputs/catalog.json'), set())
        cls.archive = (cls.output / cls.statements[0]['archive']['path']).read_bytes()

    def selected(self, spec):
        return content(self.output, spec, self.problems[spec['problem_id']],
                       self.contests[spec['contest_id']], self.problems)

    def test_all_six_exact_source_ranges_and_global_scoring(self):
        for spec in self.statements:
            selected = self.selected(spec)
            soup = BeautifulSoup(selected['markdown'], 'html5lib')
            text = soup.select_one('.qoj-native-source').get_text()
            self.assertIn('Your score is the sum of your three\nhighest-scoring submissions.', text)
            self.assertEqual(text, selected['visible_text'])
            self.assertEqual(len(selected['binding']['native_complete_lineup']), 6)

    def test_both_figures_only_belong_to_rotation(self):
        for spec in self.statements:
            selected = self.selected(spec)
            self.assertEqual(len(selected['assets']), 2 if selected['binding']['native_problem_id'] == 'rotation' else 0)

    def test_original_figure_order_positions_and_bytes(self):
        spec = self.statements[4]
        selected = self.selected(spec)
        soup = BeautifulSoup(selected['markdown'], 'html5lib')
        pre = soup.pre
        parts = list(pre.contents)
        images = [i for i, node in enumerate(parts) if getattr(node, 'name', None) == 'img']
        self.assertEqual(len(images), 2)
        self.assertIn('The diagram above', str(parts[images[0] + 1]))
        self.assertIn('crosswise belt reverses', str(parts[images[1] - 1]))
        self.assertIn('POINTS: 70', str(parts[images[1] + 1]))
        files = archive_contents(self.archive)
        for asset in selected['assets']:
            self.assertEqual(selected['asset_bytes'][asset['path']], files[asset['locator']['archive_member']])

    def test_changed_archive_bytes_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'explicitly reviewed original archive'):
            archive_contents(self.archive + b'changed')

    def test_repacked_archive_with_missing_figure_is_rejected(self):
        output = BytesIO()
        with ZipFile(BytesIO(self.archive)) as old, ZipFile(output, 'w', ZIP_DEFLATED) as new:
            for item in old.infolist():
                if not item.filename.endswith('/belts2.jpg'):
                    new.writestr(item, old.read(item))
        with self.assertRaises(ValueError):
            archive_contents(output.getvalue())

    def test_wrong_task_uuid_is_rejected(self):
        spec = copy.deepcopy(self.statements[0])
        spec['problem_id'] = self.statements[1]['problem_id']
        with self.assertRaisesRegex(ValueError, 'source review'):
            self.selected(spec)

    def test_wrong_native_role_is_rejected(self):
        spec = copy.deepcopy(self.statements[0])
        spec['file'] = '08oct/oct/Analysis/bones.htm'
        with self.assertRaises(ValueError):
            self.selected(spec)

    def test_wrong_edition_is_rejected(self):
        spec = self.statements[0]
        contest = copy.deepcopy(self.contests[spec['contest_id']])
        contest['title'] = contest['title'].replace('2008', '2009')
        with self.assertRaises(ValueError):
            content(self.output, spec, self.problems[spec['problem_id']], contest, self.problems)

    def test_complete_lineup_and_reviewed_korean_title_aliases(self):
        selected = self.selected(self.statements[0])
        self.assertEqual({m['native_task_code'] for m in selected['binding']['native_complete_lineup']},
                         {'bones', 'quad', 'water', 'pwalk', 'rotation', 'pwrfail'})
        self.assertEqual(len([m for m in self.statements[0]['identity_context']['members'] if m.get('source_title_alias')]), 2)
        spec = copy.deepcopy(self.statements[0])
        spec['identity_context']['members'].pop()
        with self.assertRaisesRegex(ValueError, 'index/source/aliases'):
            self.selected(spec)

    def test_lost_prefix_or_image_review_fails(self):
        for field, value in [('native_contest_scoring_instructions_preserved', False), ('native_figure_tags', [])]:
            spec = copy.deepcopy(self.statements[4])
            spec['archive_review']['context'][field] = value
            with self.assertRaisesRegex(ValueError, 'source review'):
                self.selected(spec)

    def test_six_native_authors_code_and_links_preserved(self):
        for spec in self.editorials:
            pid = spec['problem_id']
            selected = editorial(self.output, spec, self.problems[pid], self.memberships[pid], self.contests, self.problems)
            article = BeautifulSoup(selected['markdown'], 'html5lib')
            native = BeautifulSoup((self.output / spec['source_path']).read_bytes(), 'html5lib')
            self.assertEqual(article.h4.get_text(' ', strip=True), native.h4.get_text(' ', strip=True))
            self.assertGreater(len(article.select('pre')), 0)
            self.assertEqual([p.get_text() for p in article.select('pre')],
                             [p.get_text() for p in native.select('pre')])
            self.assertEqual([a['href'] for a in article.select('a[href]')],
                             [a['href'] for a in native.select('a[href]')])
            self.assertEqual(selected['assets'], [])
            self.assertIsNone(selected['source']['editorial_kind'])

    def test_wrong_analysis_code_is_rejected(self):
        spec = copy.deepcopy(self.editorials[0])
        spec['problem_id'] = self.editorials[1]['problem_id']
        pid = spec['problem_id']
        spec['judge_url'] = self.problems[pid]['link']['qoj']
        with self.assertRaisesRegex(ValueError, 'analysis filename'):
            editorial(self.output, spec, self.problems[pid], self.memberships[pid], self.contests, self.problems)

    def test_analysis_publication_classification_is_not_inferred(self):
        spec = copy.deepcopy(self.editorials[0])
        spec['kind'] = 'official'
        pid = spec['problem_id']
        with self.assertRaisesRegex(ValueError, 'publication classification'):
            editorial(self.output, spec, self.problems[pid], self.memberships[pid], self.contests, self.problems)

    def test_real_native_statement_PDF_grids(self):
        for spec in self.statements:
            selection = self.selected(spec)
            pdf = self.output / 'inputs/judge-statements' / spec['problem_id'] / 'statement.pdf'
            with fitz.open(pdf) as document:
                proof = verify_statement_grid(document, selection)
                self.assertGreater(proof['native_literal_statement_grid_characters_checked'], 1000)

    def test_real_original_JPEG_DCT_streams_and_pixels(self):
        spec = self.statements[4]
        selection = self.selected(spec)
        pdf = self.output / 'inputs/judge-statements' / spec['problem_id'] / 'statement.pdf'
        with fitz.open(pdf) as document:
            _, proof = verify_native_jpegs(document, selection)
            self.assertEqual(proof['original_JPEG_DCT_streams_byte_checked'], 2)
            self.assertTrue(proof['native_JPEG_same_decoder_RGB_pixels_exact'])

    def test_original_JPEG_pixel_transform_is_rejected(self):
        spec = self.statements[4]
        selection = self.selected(spec)
        pdf = self.output / 'inputs/judge-statements' / spec['problem_id'] / 'statement.pdf'
        with fitz.open(pdf) as document:
            xref = document[0].get_image_info(xrefs=True)[0]['xref']
            document.xref_set_key(xref, 'Decode', '[1 0 1 0 1 0]')
            with self.assertRaisesRegex(ValueError, 'pixel transformation'):
                verify_native_jpegs(document, selection)


if __name__ == '__main__':
    unittest.main()
