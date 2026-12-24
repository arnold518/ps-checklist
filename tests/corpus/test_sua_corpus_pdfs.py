"""Current SUA originals retain their actual edition, source versions and images."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from corpus.export_problem_corpus import PdfStore, catalog_records, read_json, reviewed_transcription
from corpus.sources.import_organizer_corpus_pdfs import import_pdfs
from corpus.sources.organizer_corpus_pdfs import validate_binding
from corpus.sources.published_corpus_pdfs import bindings, materialize_pdf, validate_review
from corpus.sources.sua_corpus_pdfs import CONTEST, PACKET_SHA256, STATEMENT_SHA256

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / 'storage/output/problem-corpus'
WORK = CORPUS / 'inputs/sua2025-ecfinal-original-source-recovery'


class SuaCorpusPdfs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proposal = read_json(WORK / 'proposed-published-bindings-v1.json')
        cls.saved_sources = sorted([*proposal['sources'],
            *proposal['deferred_sources_requiring_existing_QOJ_version_reconciliation']], key=lambda row: row['index'])
        cls.saved_catalog = read_json(CORPUS / 'inputs/catalog.json')
        cls.saved_archives = read_json(CORPUS / 'inputs/archive-index.json')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.sources = copy.deepcopy(self.saved_sources)
        self.registry_path = self.output / 'registry.json'
        self.registry_path.write_text(json.dumps({'schema_version': 1, 'sources': self.sources}))
        references = {}

        def collect(value):
            if isinstance(value, dict):
                if set(value) == {'path', 'sha256'}:
                    references[value['path']] = value['sha256']
                for child in value.values():
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)

        collect(self.sources)
        content_review = read_json(CORPUS / self.sources[0]['applicability_review']['path'])
        for row in content_review['rows']:
            collect(row['partial_review'])
        for name, fingerprint in references.items():
            body = (CORPUS / name).read_bytes()
            self.assertEqual(hashlib.sha256(body).hexdigest(), fingerprint)
            target = self.output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        for row in content_review['rows']:
            name = Path(row['partial_review']['path']).with_suffix('.md')
            (self.output / name).write_bytes((CORPUS / name).read_bytes())
        self.contests, self.problems, self.memberships = catalog_records(self.saved_catalog, {CONTEST})
        wanted = {item.get('archiveId') for contest in self.contests.values() for item in contest.get('problemMaterials', [])}
        (self.output / 'inputs/archive-index.json').write_text(json.dumps({k: v for k, v in self.saved_archives.items() if k in wanted}))
        # The public importer accepts the ordinary catalog snapshot, not a
        # special test-only native identity.
        (self.output / 'inputs/catalog.json').write_text(json.dumps(self.saved_catalog))
        self.source = self.sources[0]
        self.pid = self.source['problem_id']

    def verify(self):
        return validate_binding(self.output, self.source, self.problems[self.pid], self.memberships[self.pid], self.contests)

    def reseal(self, reference, content):
        (self.output / reference['path']).write_bytes(content)
        reference['sha256'] = hashlib.sha256(content).hexdigest()

    def test_all_twelve_real_native_sources_import_without_reprinting_and_keep_actual_inline_images(self):
        self.assertEqual(import_pdfs(self.output, self.registry_path, [CONTEST]), 12)
        registry = bindings(self.registry_path)
        store = PdfStore(self.output, self.output / 'unused-archive', {})
        with patch.object(store, 'selected_pdf', side_effect=AssertionError('Do not recreate reviewed excerpt bytes.')):
            for source in self.sources:
                pid = source['problem_id']
                published = validate_review(self.output, self.problems[pid], self.memberships[pid], 'editorial', self.contests, registry)
                expected = materialize_pdf(store, published, write=False)
                self.assertEqual((expected.kind, expected.digest), ('excerpt', source['excerpt']['sha256']))
                self.assertGreater(published['native_raster_placements'], 0)
                self.assertEqual(published['navigation_links'], len(source['selection']['regions']))
                self.assertNotIn('repository_revision', published['source'])
                context = published['source']['publication_context']
                self.assertEqual((context['native_edition_year'], context['native_held_on'], context['catalog_year']),
                    (2025, '2026-02-02', '2025'))
                self.assertEqual(context['statement_sha256'], source['statement']['catalog_sha256'])
                self.assertEqual(context['native_statement_sha256'], STATEMENT_SHA256)
                original = published['native_path'].read_bytes()
                actual = materialize_pdf(store, published)
                self.assertEqual(actual.path.read_bytes(), published['excerpt_pdf'])
                self.assertEqual(published['native_path'].read_bytes(), original)

    def test_native_L_vector_figure_and_reviewed_markdown_survive_the_actual_transcription_path(self):
        self.assertEqual(import_pdfs(self.output, self.registry_path, [CONTEST]), 12)
        source = self.sources[-1]
        pid = source['problem_id']
        published = validate_review(self.output, self.problems[pid], self.memberships[pid], 'editorial', self.contests, bindings(self.registry_path))
        approved = self.output / 'approved'
        (approved / 'problems').mkdir(parents=True)
        (approved / 'assets').mkdir()
        prefix = WORK / 'draft-transcriptions/problems' / (pid + '.editorial')
        review = read_json(Path(str(prefix) + '.json'))
        review.update(status='ready', issues=[])
        (approved / 'problems' / (pid + '.editorial.json')).write_text(json.dumps(review))
        (approved / 'problems' / (pid + '.editorial.md')).write_bytes(Path(str(prefix) + '.md').read_bytes())
        for asset in review['assets']:
            (approved / 'assets' / Path(asset['path']).name).write_bytes((WORK / 'draft-transcriptions/assets' / Path(asset['path']).name).read_bytes())
        store = PdfStore(self.output, self.output / 'unused-archive', {})
        pdf = materialize_pdf(store, published)
        result = reviewed_transcription(approved, store, pid, 'editorial', pdf, published['source'], install_assets=True)
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['assets'][0]['locator']['page'], 41)
        self.assertEqual(result['assets'][0]['vector_copy_version'], 1)

    def test_task_lineup_dates_and_foreign_event_fields_cannot_rebind_the_source(self):
        original = copy.deepcopy(self.source)
        for key, value in [('index', 'B'), ('catalog_title', 'Batching Badges'),
                ('catalog_lineup', list(reversed(original['catalog_lineup']))), ('catalog_year', '2026'),
                ('native_edition_year', 2026), ('native_held_on', '2025-02-02'), ('kind', 'community'), ('day', 1)]:
            self.source = copy.deepcopy(original)
            self.source[key] = value
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, 'task, lineup, edition dates'):
                self.verify()

    def test_whole_booklet_and_older_edition_page_numbers_are_rejected(self):
        for selection in [{'pages': [1, 45]}, {'regions': self.source['selection']['regions'][1:]},
                {'regions': [dict(region, page=region['page']-1) for region in self.source['selection']['regions']]}]:
            self.source['selection'] = selection
            with self.subTest(selection=selection), self.assertRaisesRegex(ValueError, 'reviewed section'):
                self.verify()

    def test_index_and_completed_review_cannot_be_changed_by_resealing_checksums(self):
        for key in ('index', 'review'):
            self.source = copy.deepcopy(self.sources[0])
            reference = self.source['publication_index']['snapshot'] if key == 'index' else self.source['applicability_review']
            body = (self.output / reference['path']).read_bytes()
            self.reseal(reference, body + b' ')
            with self.subTest(evidence=key), self.assertRaisesRegex(ValueError, 'index identity|completed edition review'):
                self.verify()
            # Restore bytes so the other case tests its own independent guard.
            (self.output / reference['path']).write_bytes(body)

    def test_native_capture_must_keep_its_actual_original_URL(self):
        reference = self.source['capture']
        capture = read_json(self.output / reference['path'])
        capture['resolved_url'] = 'https://example.org/reprinted-slides.pdf'
        self.reseal(reference, json.dumps(capture).encode())
        with self.assertRaisesRegex(ValueError, 'native URL, status or body'):
            self.verify()

    def test_selected_catalog_statement_edition_is_checked_without_claiming_booklet_byte_identity(self):
        self.assertNotEqual(self.source['statement']['catalog_sha256'], STATEMENT_SHA256)
        path = self.output / 'inputs/archive-index.json'
        archives = read_json(path)
        for metadata in archives.values():
            if metadata['sha256'] == self.source['statement']['catalog_sha256']:
                metadata['sha256'] = '0' * 64
        path.write_text(json.dumps(archives))
        with self.assertRaisesRegex(ValueError, 'statement-version binding'):
            self.verify()

    def test_original_and_excerpt_bytes_cannot_be_swapped_for_a_self_declared_version(self):
        for key, message in [('original', 'native editorial packet version'), ('excerpt', 'individually reviewed native PDF bytes')]:
            self.source = copy.deepcopy(self.sources[0])
            reference = self.source[key]
            body = (self.output / reference['path']).read_bytes()
            self.reseal(reference, body + b'changed')
            with self.subTest(evidence=key), self.assertRaisesRegex(ValueError, message):
                self.verify()
            (self.output / reference['path']).write_bytes(body)

    def test_a_changed_markdown_body_is_not_a_completed_native_content_review(self):
        review = read_json(self.output / self.source['applicability_review']['path'])
        path = (self.output / review['rows'][0]['partial_review']['path']).with_suffix('.md')
        path.write_text(path.read_text().replace('10^4', '10^3'))
        with self.assertRaisesRegex(ValueError, 'completed native Markdown review'):
            self.verify()

    def test_missing_or_conflicting_publication_receipts_are_rejected(self):
        registry = {(self.pid, 'editorial'): self.source}
        with self.assertRaisesRegex(ValueError, 'missing its reviewed publication receipt'):
            validate_review(self.output, self.problems[self.pid], self.memberships[self.pid], 'editorial', self.contests, registry)
        path = self.output / 'inputs/published-pdfs' / self.pid / 'editorial.json'
        path.parent.mkdir(parents=True)
        path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'conflicts with an existing'):
            import_pdfs(self.output, self.registry_path, [CONTEST])


if __name__ == '__main__':
    unittest.main()
