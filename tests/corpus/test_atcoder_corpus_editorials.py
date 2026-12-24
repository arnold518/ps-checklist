"""Regress native task identity, original math/code/assets and retained PDF adoption."""

import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup
import fitz
from playwright.sync_api import sync_playwright

from corpus.recorded import recorded_path
from corpus.sources.atcoder_corpus_editorials import FORMAT, PROFILES, selected, import_editorial, validate_review, verify_pdf
from corpus.sources.classic_bzoj_corpus_statements import digest, signature
from corpus.export_problem_corpus import catalog_records, read_json, write_file
from corpus.sources.qoj_corpus_statements import CSS

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'outputs/problem-corpus/inputs/atcoder-native-editorials'
RESEARCH = ROOT / 'outputs/problem-corpus/inputs/atcoder-editorial-source-inventory'
OUTPUT = recorded_path(read_json(WORK / 'draft-preparation.json')['output'])
RENDERINGS = RESEARCH / 'renderings-v1'
PLANET = 'f4510142-87a3-4b86-88d3-a72a1dfcad7c'
DISTRIBUTION = '36ae87ee-ddfe-4c10-996a-37ea668bfb90'
ADVERTISEMENT = '06dbc3a0-f364-4d85-8114-f59cb252b74a'
SEQUENCE = '14d8cea6-497b-47f4-88d8-65f1442be2b4'
FRACTION = 'ea986cc4-9d90-4854-b1e0-6c9592156013'
FACTORIAL = '082c8d6f-3130-431b-b34b-166c80d06035'


class AtCoderEditorialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contests, cls.problems, cls.memberships = catalog_records(read_json(OUTPUT / 'inputs/catalog.json'), set())
        cls.sources = {s['problem_id']: s for s in read_json(WORK / 'draft-bindings.json')}
        cls.cache = {}

    def selection(self, pid=PLANET, *, source=None, output=OUTPUT, problem=None, contests=None):
        return selected(output, source or self.sources[pid], problem or self.problems[pid],
                        self.memberships[pid], contests or self.contests)

    def cached(self, pid=PLANET):
        if pid not in self.cache:
            self.cache[pid] = self.selection(pid)
        return copy.deepcopy(self.cache[pid])

    def fixture(self, output, pid=PLANET):
        def gather(value):
            if isinstance(value, dict):
                for child in value.values():
                    gather(child)
            elif isinstance(value, list):
                for child in value:
                    gather(child)
            elif isinstance(value, str) and value.startswith('inputs/'):
                path = OUTPUT / value
                if path.is_file():
                    target = output / value
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
        gather(self.sources[pid])

    def test_all_53_sources_have_distinct_native_task_catalog_bindings_and_expected_kinds(self):
        self.assertEqual(len(self.sources), 53)
        self.assertEqual(sum(p['native_formulas'] for p in PROFILES.values()), 1342)
        for pid, source in self.sources.items():
            self.assertEqual(source['binding_format'], FORMAT)
            self.assertEqual(source['judge_url'], self.problems[pid]['link']['atcoder'])
            self.assertIn(source['contest_id'], {m['contest_id'] for m in self.memberships[pid]})
            self.assertEqual(source['kind'], 'community' if pid == 'fbc0b11d-a153-447e-85a9-505e57a31278' else None)

    def test_representative_native_bodies_authors_and_exact_reviewed_markdown_match(self):
        for pid in (PLANET, DISTRIBUTION, ADVERTISEMENT, SEQUENCE, FRACTION, FACTORIAL):
            with self.subTest(pid=pid):
                value = self.cached(pid)
                self.assertEqual(value['body'], (OUTPUT / self.sources[pid]['snapshot']['path']).read_bytes())
                self.assertEqual(value['markdown'], (RENDERINGS / (pid + '.md')).read_text())
                self.assertEqual(value['lowered_html'], (RENDERINGS / (pid + '.lowered.html')).read_text())
                self.assertIn(PROFILES[pid]['author'], BeautifulSoup(value['markdown'], 'html5lib').get_text())

    def test_catalog_role_language_kind_and_source_version_mutations_are_rejected(self):
        for field, value in [('role', 'statement'), ('language', 'en'), ('kind', 'official'),
                ('judge_url', 'https://atcoder.jp/contests/abl/tasks/abl_c'),
                ('contest_id', 'wrong'), ('url', 'https://atcoder.jp/contests/abl/editorial/1187'),
                ('binding_format', 'other')]:
            source = copy.deepcopy(self.sources[PLANET])
            source[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.selection(source=source)

    def test_input_notes_and_link_only_pointer_are_never_complete_solution_profiles(self):
        for pid in ('7517b645-fca6-4eaa-8f98-761465201e7d',
                    'eb7fe525-4f96-42c4-aada-221197b63b99',
                    'a25c8335-ee54-4c84-a573-6cbb0f297a5b'):
            self.assertNotIn(pid, PROFILES)
            source = copy.deepcopy(self.sources[PLANET])
            source['problem_id'] = pid
            problem = copy.deepcopy(self.problems[PLANET])
            problem['id'] = pid
            with self.subTest(pid=pid), self.assertRaises(ValueError):
                self.selection(source=source, problem=problem)

    def test_incomplete_contest_membership_cannot_rebind_a_task(self):
        contests = copy.deepcopy(self.contests)
        cid = self.sources[PLANET]['contest_id']
        contests[cid]['problems'] = [m for m in contests[cid]['problems'] if m['problemId'] != PLANET]
        with self.assertRaises(ValueError):
            self.selection(contests=contests)

    def test_native_mathml_semantics_attributes_and_original_tex_annotations_are_unchanged(self):
        for pid in (DISTRIBUTION, FACTORIAL, ADVERTISEMENT):
            value = self.cached(pid)
            reference = read_json(OUTPUT / self.sources[pid]['native_math_proof']['path'])
            actual = BeautifulSoup(value['lowered_html'], 'html5lib').select('math')
            self.assertEqual(len(actual), len(reference['formulas']))
            for math, original in zip(actual, reference['formulas'], strict=True):
                tree = BeautifulSoup(original['original_native_MathML'], 'html5lib').select_one('math')
                self.assertEqual(signature(math), signature(tree))
                self.assertEqual(math.annotation.get_text(), original['tex'])

    def test_original_code_characters_spaces_and_blank_lines_survive_both_roles(self):
        for pid in (SEQUENCE, FRACTION):
            original = BeautifulSoup((OUTPUT / self.sources[pid]['article']['path']).read_bytes(), 'html5lib')
            expected = [pre.get_text() for pre in original.select('pre')]
            self.assertTrue(expected)
            for role in ('markdown', 'lowered_html'):
                tree = BeautifulSoup(self.cached(pid)[role], 'html5lib')
                self.assertEqual([pre.get_text() for pre in tree.select('pre')], expected)

    def test_all_nine_original_proof_disclosures_are_expanded_only_in_the_pdf_source(self):
        count = 0
        for pid, source in self.sources.items():
            projection = read_json(OUTPUT / source['text_projection']['path'])
            if not projection['native_details_summary_texts']:
                continue
            value = self.cached(pid)
            native = BeautifulSoup(value['markdown'], 'html5lib').select('details')
            printed = BeautifulSoup(value['lowered_html'], 'html5lib').select('details')
            self.assertEqual(len(native), len(printed))
            self.assertTrue(all('open' not in n.attrs for n in native))
            self.assertTrue(all('open' in n.attrs for n in printed))
            raw = BeautifulSoup((OUTPUT / source['article']['path']).read_bytes(), 'html5lib').select('details')
            reference = BeautifulSoup((OUTPUT / source['native_lowered']['path']).read_bytes(), 'html5lib').select('details')
            self.assertEqual([d.get_text() for d in native], [d.get_text() for d in raw])
            for actual, expected in zip(printed, reference, strict=True):
                closed = copy.deepcopy(actual)
                for node in [closed, *closed.select('details')]:
                    node.attrs.pop('open', None)
                self.assertEqual(signature(closed), signature(expected))
            count += len(native)
        self.assertEqual(count, 9)

    def test_original_source_math_runtime_and_resource_byte_mutations_are_rejected(self):
        source = self.sources[PLANET]
        records = [source[k] for k in ('snapshot', 'response', 'article', 'native_lowered', 'native_math_proof', 'link_geometry')]
        records += [source['common']['files']['katex.min.js'], source['excluded_header_images'][0]['resource']]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output)
            for record in records:
                path = output / record['path']
                before = path.read_bytes()
                try:
                    path.write_bytes(before + b'changed')
                    with self.subTest(path=path.name), self.assertRaises(ValueError):
                        self.selection(output=output)
                finally:
                    path.write_bytes(before)

    def test_source_paths_cannot_escape_retained_inputs(self):
        for key in ('snapshot', 'response', 'article', 'native_math_proof', 'link_geometry'):
            source = copy.deepcopy(self.sources[PLANET])
            source[key]['path'] = '../outside.html'
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.selection(source=source)

    def test_outside_article_badges_are_retained_without_inventing_content_figures(self):
        value = self.cached()
        self.assertEqual(value['assets'], [])
        self.assertFalse(BeautifulSoup(value['markdown'], 'html5lib').select('img'))
        records = value['source']['source_context']['excluded_header_images_retained']
        self.assertTrue(records)
        for row in records:
            self.assertFalse(row['in_analysis_body'])
            self.assertEqual(digest((OUTPUT / row['resource']['path']).read_bytes()), row['resource']['sha256'])
            self.assertIn(row['capture']['native_mode'], ('RGBA', 'P'))

    def test_returned_provenance_cannot_mutate_the_authoritative_profile(self):
        before = copy.deepcopy(PROFILES[PLANET])
        value = self.cached()
        value['source']['publication_binding']['retained_source']['snapshot']['sha256'] = 'changed'
        value['source']['source_context']['excluded_header_images_retained'].clear()
        self.assertEqual(PROFILES[PLANET], before)

    def test_wrapped_link_rectangles_equal_independently_measured_source_boxes(self):
        value = self.cached(DISTRIBUTION)
        with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
            pages = []
            try:
                for html in (value['markdown'], value['lowered_html']):
                    page = browser.new_page(java_script_enabled=False, offline=True, viewport={'width': 680, 'height': 1000})
                    pages.append(page)
                    page.set_content('<!doctype html><html lang="en"><head><meta charset="utf-8"><style>' + CSS + '</style></head><body>' + html + '</body></html>')
                    page.evaluate('document.fonts.ready')
                width = max(680, *(p.evaluate('document.documentElement.scrollWidth') for p in pages)) + 2
                for page in pages:
                    page.set_viewport_size({'width': width, 'height': 1000})
                anchors = pages[1].locator('.qoj-native-source a[href]').evaluate_all('''nodes => nodes.map(a=>({href:a.getAttribute('href'),text:a.textContent,rects:[...a.getClientRects()].map(r=>[r.left,r.top,r.right,r.bottom])}))''')
                expected = [{k: row[k] for k in ('href', 'text', 'rects')} for row in value['link_geometry']['anchors']]
                self.assertEqual(anchors, expected)
                self.assertEqual(len(anchors), 4)
                self.assertEqual(sum(len(a['rects']) for a in anchors), 5)
            finally:
                for page in pages:
                    page.close()

    def test_changed_uri_missing_extra_or_moved_wrapped_link_is_rejected(self):
        value = self.cached(DISTRIBUTION)
        original = (RENDERINGS / (DISTRIBUTION + '.pdf')).read_bytes()
        for mode in ('URI', 'missing', 'extra', 'moved'):
            with fitz.open(stream=original) as document:
                page = document[0]
                link = page.get_links()[3]
                if mode == 'URI':
                    link['uri'] += '/changed'
                    page.update_link(link)
                elif mode == 'missing':
                    page.delete_link(link)
                elif mode == 'extra':
                    page.insert_link({'kind': 2, 'from': link['from'], 'uri': link['uri']})
                else:
                    link['from'] += (2, 0, 2, 0)
                    page.update_link(link)
                mutated = document.tobytes()
            with self.subTest(mode=mode), fitz.open(stream=mutated) as document, self.assertRaises(ValueError):
                verify_pdf(document, value)

    def test_visible_text_mutation_is_rejected_even_with_unchanged_source_links(self):
        value = self.cached()
        value['visible_text'] += 'invented editorial words'
        with fitz.open(RENDERINGS / (PLANET + '.pdf')) as document, self.assertRaises(ValueError):
            verify_pdf(document, value)

    def test_native_math_geometry_profile_cannot_replace_source_coordinates(self):
        value = self.cached(DISTRIBUTION)
        value['link_geometry']['anchors'][2]['expected_PDF_rects_pt'][0][0] += 2
        with fitz.open(RENDERINGS / (DISTRIBUTION + '.pdf')) as document, self.assertRaises(ValueError):
            verify_pdf(document, value)

    def test_actual_retained_pdf_import_and_registry_route_work_with_printing_disabled(self):
        from corpus.sources.repository_corpus_editorials import validate_review as validate_registry

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output)
            source = self.sources[PLANET]
            registry = output / 'registry.json'
            write_file(registry, (json.dumps({'schema_version': 1, 'sources': [source]}) + '\n').encode())
            with patch('corpus.sources.import_qoj_corpus_statements.render_statement', side_effect=AssertionError('Do not print successful PDFs')):
                result = import_editorial(output, source, self.problems[PLANET], self.memberships[PLANET],
                    self.contests, retained_renderings=RENDERINGS)
            self.assertTrue(result['adopted_identical_previously_completed_rendering'])
            receipt = validate_registry(output, self.problems[PLANET], self.memberships[PLANET], registry,
                                        contests=self.contests, problems=self.problems)
            self.assertEqual(receipt['pdf'], (RENDERINGS / (PLANET + '.pdf')).read_bytes())
            self.assertIsNone(receipt['source']['editorial_kind'])
            self.assertEqual(receipt['source']['language'], 'ja')
            with self.assertRaises(ValueError):
                import_editorial(output, source, self.problems[PLANET], self.memberships[PLANET],
                    self.contests, retained_renderings=RENDERINGS)

    def test_native_import_requires_existing_reviewed_pdf_and_no_receipt_is_invented(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            self.fixture(output)
            source = self.sources[PLANET]
            self.assertIsNone(validate_review(output, source, self.problems[PLANET], self.memberships[PLANET], self.contests))
            with self.assertRaises(ValueError):
                import_editorial(output, source, self.problems[PLANET], self.memberships[PLANET],
                    self.contests, retained_renderings=None)
            self.assertFalse((output / 'inputs/repository-editorials' / PLANET / 'editorial.json').exists())


if __name__ == '__main__':
    unittest.main()
