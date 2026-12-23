"""Protect exact native attribution, incomplete-source status and original assets."""

import copy
from argparse import Namespace
from io import BytesIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from unittest.mock import MagicMock

from bs4 import BeautifulSoup
import fitz
from PIL import Image
from playwright.sync_api import sync_playwright

from scripts.classic_bzoj_corpus_statements import digest, visible
from scripts.export_problem_corpus import catalog_records, export, split_problem
from scripts.native_inline_links import measure as measure_links, verify as verify_links
from scripts.qoj_discussion_editorials import (PROFILES, RUNTIME_FILES, RENDERER_CSS,
    selected, validate_review, import_editorial, verify_pdf)

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'storage/output/problem-corpus/inputs/qoj-discussion-native-editorials'
RESEARCH = ROOT / 'storage/output/problem-corpus/inputs/qoj-discussion-editorial-source-inventory'
PREPARATION = json.loads((WORK / 'draft-preparation-fifty-current.json').read_text())
OUTPUT = ROOT / PREPARATION['output']
REGISTRY = ROOT / PREPARATION['registry']
SQRT = '97916cda-89b8-44ee-8e29-27fa64b53629'
IMAGE = 'd264461a-9d5e-47c3-9078-734111dfcc3e'
BROKEN = 'f3195acd-b71d-4c09-a0c0-e1bdf5b7e1f0'
ARCHAEOLOGY = '94e876b8-d2f5-4327-b8a6-f5ff1c5d1645'
WORLD = 'ac0d1e40-cfbd-4046-9b10-66a35147fda5'
IMPLEMENTATION = '2f5d76f7-7bd4-4fe2-ac36-dca9a03020eb'


class QOJDiscussionEditorialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contests, cls.problems, cls.memberships = catalog_records(json.loads((OUTPUT / 'inputs/catalog.json').read_text()), set())
        cls.sources = {s['problem_id']: s for s in json.loads(REGISTRY.read_text())['sources']}

    def select(self, pid=SQRT, *, output=OUTPUT, source=None):
        return selected(output, source or self.sources[pid], self.problems[pid], self.memberships[pid], self.contests)

    def fixture(self, output, pid):
        def copy_records(value):
            if isinstance(value, dict):
                for child in value.values():
                    copy_records(child)
            elif isinstance(value, list):
                for child in value:
                    copy_records(child)
            elif isinstance(value, str) and value.startswith('inputs/') and (OUTPUT / value).is_file():
                target = output / value
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(OUTPUT / value, target)
        copy_records(self.sources[pid])
        copy_records(RUNTIME_FILES)

    def test_native_task_post_title_author_times_and_original_type_are_retained(self):
        value = self.select()
        tree = BeautifulSoup(value['markdown'], 'html5lib')
        self.assertIn('Discussion #1050 for Problem #17151. Bitwise Beach', tree.h1.get_text())
        self.assertIn('Posted by:', tree.get_text())
        self.assertIn('jiangly', tree.get_text())
        self.assertIn('2026-02-19', tree.get_text())
        self.assertIn('Type:', tree.get_text())
        self.assertIn('Editorial', tree.get_text())
        self.assertIsNone(value['source']['editorial_kind'])

    def test_all_fifty_sources_keep_complete_GFM_browser_and_native_PDF_witnesses(self):
        self.assertEqual(len(self.sources), 50)
        formulas = 0
        for pid in self.sources:
            with self.subTest(problem_id=pid):
                value = self.select(pid)
                witness = value['completed_rendering']['witness']
                self.assertTrue(witness['native_GFM_DOM_and_sample_geometry_match'])
                self.assertTrue(witness['all_reference_MathML_nodes_and_attributes_unchanged_in_browser'])
                self.assertEqual(witness['source_DOM_sha256'], value['binding']['native_DOM_sha256'])
                self.assertEqual(witness['family_renderer_CSS_sha256'], digest(RENDERER_CSS))
                self.assertEqual(witness['reference_MathML_formulas_checked'], len(value['binding']['native_formulas']))
                formulas += len(value['binding']['native_formulas'])
        self.assertEqual(formulas, 1958)

    def test_source_roles_language_task_identity_or_completeness_cannot_be_rebound(self):
        for field, value in [('role', 'statement'), ('kind', 'official'), ('language', 'en'),
                             ('judge_url', 'https://qoj.ac/problem/1'), ('issues', ['changed'])]:
            source = copy.deepcopy(self.sources[SQRT])
            source[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.select(source=source)

    def test_native_original_capture_runtime_math_and_preprint_witness_mutations_are_rejected(self):
        source = self.sources[SQRT]
        records = [source['snapshot'], source['response'], source['native_math_proof'],
                   source['native_lowered'], source['preprint_geometry']['links'], RUNTIME_FILES['LICENSE']]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output, SQRT)
            for record in records:
                path = output / record['path']
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b'changed')
                    with self.subTest(path=path.name), self.assertRaises(ValueError):
                        self.select(output=output)
                finally:
                    path.write_bytes(original)

    def test_incomplete_mathematical_source_and_native_model_credit_remain_explicit(self):
        value = self.select(BROKEN)
        self.assertIn('GPT6 Pro', BeautifulSoup(value['markdown'], 'html5lib').get_text())
        self.assertTrue(any('truncates' in issue for issue in value['issues']))
        self.assertEqual(value['issues'], self.sources[BROKEN]['issues'])
        source = copy.deepcopy(self.sources[BROKEN])
        source['issues'] = []
        with self.assertRaises(ValueError):
            self.select(BROKEN, source=source)

    def test_implementation_only_native_post_is_retained_with_an_explicit_partial_issue(self):
        value = self.select(IMPLEMENTATION)
        self.assertEqual(value['binding']['original_source_role_review']['source_role'], 'implementation-only')
        self.assertTrue(any('implementation' in issue for issue in value['issues']))
        self.assertIn('class ProfileTree', BeautifulSoup(value['markdown'], 'html5lib').pre.get_text())
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output, IMPLEMENTATION)
            source = self.sources[IMPLEMENTATION]
            result = import_editorial(output, source, self.problems[IMPLEMENTATION], self.memberships[IMPLEMENTATION], self.contests)
            self.assertEqual(result['status'], 'partial')

    def test_returned_issues_and_provenance_cannot_mutate_the_registered_source(self):
        before = copy.deepcopy(self.sources[BROKEN])
        profiles = copy.deepcopy(PROFILES)
        value = self.select(BROKEN)
        value['issues'].clear()
        value['binding']['retained_source']['issues'].clear()
        self.assertEqual(self.sources[BROKEN], before)
        self.assertEqual(PROFILES, profiles)

    def test_partial_source_import_preserves_its_PDF_and_cannot_be_counted_as_checked(self):
        source = self.sources[IMAGE]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output, IMAGE)
            with patch('playwright.sync_api.Page.pdf', side_effect=AssertionError('Reprinting is forbidden.')):
                result = import_editorial(output, source, self.problems[IMAGE], self.memberships[IMAGE], self.contests)
            self.assertEqual(result['status'], 'partial')
            review = validate_review(output, source, self.problems[IMAGE], self.memberships[IMAGE], self.contests)
            self.assertEqual(review['review']['issues'], source['issues'])
            self.assertEqual(digest(review['pdf']), source['reviewed_PDF']['sha256'])
            self.assertIn('K>=6', review['review']['issues'][0])

    def test_receipt_cannot_silently_drop_a_partial_score_completeness_issue(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output, IMAGE)
            source = self.sources[IMAGE]
            import_editorial(output, source, self.problems[IMAGE], self.memberships[IMAGE], self.contests)
            receipt = output / 'inputs/repository-editorials' / IMAGE / 'editorial.json'
            value = json.loads(receipt.read_text())
            value['issues'] = []
            receipt.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                validate_review(output, source, self.problems[IMAGE], self.memberships[IMAGE], self.contests)

    def test_export_and_corpus_check_preserve_partial_editorial_issues_and_original_image(self):
        from scripts.check_problem_corpus import check_corpus

        source = self.sources[IMAGE]
        cid = source['contest_id']
        contest = copy.deepcopy(self.contests[cid])
        contest['problems'] = [m for m in contest['problems'] if m['problemId'] == IMAGE]
        contest.pop('materials', None)
        contest.pop('problemMaterials', None)
        catalog = {'contests': [contest], 'problems': [self.problems[IMAGE]]}
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output, IMAGE)
            inputs = output / 'inputs'
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            (inputs / 'archive-index.json').write_text('{}')
            registry = inputs / 'bindings.json'
            registry.write_text(json.dumps({'schema_version': 1, 'sources': [source]}))
            selections = inputs / 'selections.json'
            selections.write_text('{}')
            args = Namespace(contest=[], output=output, archive=output / 'archive',
                archive_index=inputs / 'archive-index.json', selections=selections,
                extract=True, assemble=True, scan_visuals=True, repository_editorials=registry)
            import_editorial(output, source, self.problems[IMAGE], self.memberships[IMAGE], self.contests)
            manifest = export(args, catalog, {})
            material = manifest['problems'][IMAGE]['materials']['editorial']
            self.assertEqual(material['markdown_status'], 'partial')
            metadata, _, _ = split_problem((output / 'problems' / (IMAGE + '.md')).read_text(), IMAGE)
            self.assertEqual(metadata['editorial']['issues'], source['issues'])
            self.assertEqual(len(material['assets']), 1)
            check = Namespace(output=output, archive=output / 'archive', selections=selections,
                repository_editorials=registry, check_pages=True)
            proof = check_corpus(check)
            self.assertEqual(proof['counts']['markdown_editorial_partial'], 1)
            self.assertEqual(proof['unique_markdown_images'], 1)
            path = output / 'problems' / (IMAGE + '.md')
            original = path.read_bytes()
            metadata, _, _ = split_problem(original.decode(), IMAGE)
            metadata['editorial']['issues'] = []
            body = original.decode().split('---\n', 2)[2]
            path.write_text('---\n' + json.dumps(metadata) + '\n---\n' + body)
            with self.assertRaisesRegex(ValueError, 'Repository editorial content or provenance'):
                check_corpus(check)
            path.write_bytes(original)

    def test_original_WebP_bytes_are_locally_retained_and_PDF_RGB_substitution_is_rejected(self):
        value = self.select(IMAGE)
        body = (OUTPUT / self.sources[IMAGE]['reviewed_PDF']['path']).read_bytes()
        with fitz.open(stream=body) as document:
            text = visible(document[0].get_text())
            target = document[0].get_image_info(xrefs=True)[0]
            replacement = BytesIO()
            Image.new('RGB', (target['width'], target['height']), (0, 0, 0)).save(replacement, format='PNG')
            document[0].replace_image(target['xref'], stream=replacement.getvalue())
            changed = document.tobytes()
        with fitz.open(stream=changed) as document:
            self.assertEqual(visible(document[0].get_text()), text)
            with self.assertRaisesRegex(ValueError, 'RGB samples'):
                verify_pdf(document, value)

    def test_complete_candidate_import_adopts_exact_existing_PDF_without_printing(self):
        source = self.sources[SQRT]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output, SQRT)
            with patch('playwright.sync_api.Page.pdf', side_effect=AssertionError('Reprinting is forbidden.')):
                result = import_editorial(output, source, self.problems[SQRT], self.memberships[SQRT], self.contests)
            self.assertEqual(result['status'], 'checked')
            prefix = output / 'inputs/repository-editorials' / SQRT / 'editorial'
            self.assertEqual(prefix.with_suffix('.pdf').read_bytes(), (OUTPUT / source['reviewed_PDF']['path']).read_bytes())

    def test_saved_verification_counts_cannot_be_forged_in_an_otherwise_intact_receipt(self):
        source = self.sources[SQRT]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output, SQRT)
            import_editorial(output, source, self.problems[SQRT], self.memberships[SQRT], self.contests)
            receipt = output / 'inputs/repository-editorials' / SQRT / 'editorial.json'
            value = json.loads(receipt.read_text())
            value['native_PDF_proof']['source_visible_characters_checked'] += 1
            receipt.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, 'saved native PDF evidence'):
                validate_review(output, source, self.problems[SQRT], self.memberships[SQRT], self.contests)

    def test_repository_import_CLI_routes_native_posts_without_Codeforces_requests(self):
        from scripts import import_repository_corpus_editorials as command
        with tempfile.TemporaryDirectory() as directory:
            args = ['import_repository_corpus_editorials.py', '--output', str(OUTPUT),
                '--bindings', str(REGISTRY),
                '--source-dir', str(OUTPUT / 'inputs/qoj-discussion-native-sources'),
                '--contest', self.sources[SQRT]['contest_id'], '--report', str(Path(directory) / 'report.json')]
            runtime = MagicMock()
            with patch('sys.argv', args), patch.object(command, 'Sources') as network:
                with patch.object(command, 'sync_playwright', return_value=runtime), patch('builtins.print'):
                    with patch('scripts.qoj_discussion_editorials.import_editorial', return_value={'status': 'checked'}) as importer:
                        command.main()
            network.assert_not_called()
            self.assertGreater(importer.call_count, 0)

    def test_print_context_geometry_uses_only_bounded_paper_size_and_original_source(self):
        report = RESEARCH / 'native-print-link-refinements-v2/source-print-links.json'
        profile = json.loads(report.read_text())
        self.assertFalse(profile['source_only_before_first_PDF_print'])
        self.assertEqual(profile['layout_context'], 'source-reflow-at-print-content-width')
        # The fresh source measurement cannot accept an unrelated paper width.
        with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
            with self.assertRaisesRegex(ValueError, 'paper width'):
                measure_links(browser, self.select(), renderer_css=RENDERER_CSS, print_page_width_pt=900)

    def test_linked_native_math_fragments_match_source_node_and_text_boxes(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('qoj_linked_math_test', RESEARCH / 'native-pdf-candidate-v2.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        row = next(r for r in json.loads((RESEARCH / 'native-article-inventory-v1.json').read_text())['rows'] if r['problem_id'] == WORLD)
        value = builder.selected(RESEARCH, row)
        profile = json.loads((RESEARCH / 'native-math-link-refinements-v3/source-print-math-links.json').read_text())
        with fitz.open(RESEARCH / 'native-math-anchor-first-PDF-v2' / WORLD / 'editorial.pdf') as document:
            proof = verify_links(document, value, profile, renderer_css=RENDERER_CSS)
            self.assertEqual(proof['native_linked_MathML_annotation_fragments_checked'], 9)
            link = document[0].get_links()[3]
            document[0].delete_link(link)
            with self.assertRaisesRegex(ValueError, 'lost or added'):
                verify_links(document, value, profile, renderer_css=RENDERER_CSS)


if __name__ == '__main__':
    unittest.main()
