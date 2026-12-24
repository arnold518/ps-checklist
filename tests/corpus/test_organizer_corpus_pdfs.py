"""Native organizer identities and exact reviewed excerpts survive the import path."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from corpus.export_problem_corpus import PdfStore, catalog_records, read_json
from corpus.sources.import_organizer_corpus_pdfs import import_pdfs
from corpus.sources.organizer_corpus_pdfs import CONTESTS, FORMAT, TASKS, validate_binding
from corpus.sources.published_corpus_pdfs import bindings, materialize_pdf, validate_review

ROOT = Path(__file__).resolve().parents[2]
SAVED = ROOT / 'storage/output/problem-corpus-ceoi2006-native-editorial-drafts'


class OrganizerCorpusPdfs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.registry_path = self.output / 'registry.json'
        registry = read_json(SAVED / 'inputs/published-pdfs-bindings.json')
        self.sources = [copy.deepcopy(source) for source in registry['sources'] if source['binding_format'] == FORMAT]
        self.assertEqual(len(self.sources), 6)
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
        for name, fingerprint in references.items():
            body = (SAVED / name).read_bytes()
            self.assertEqual(hashlib.sha256(body).hexdigest(), fingerprint)
            target = self.output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        inputs = self.output / 'inputs'
        (inputs / 'catalog.json').write_bytes((SAVED / 'inputs/catalog.json').read_bytes())
        self.contests, self.problems, self.memberships = catalog_records(read_json(inputs / 'catalog.json'), set())
        archives = read_json(SAVED / 'inputs/archive-index.json')
        wanted = {item.get('archiveId') for contest in self.contests.values() for item in contest.get('problemMaterials', [])}
        (inputs / 'archive-index.json').write_text(json.dumps({key: value for key, value in archives.items() if key in wanted}))
        self.source = self.sources[0]
        self.pid = self.source['problem_id']

    def verify(self):
        return validate_binding(self.output, self.source, self.problems[self.pid], self.memberships[self.pid], self.contests)

    def test_all_six_native_sources_import_and_adopt_existing_excerpt_bytes_without_reprinting(self):
        self.assertEqual(import_pdfs(self.output, self.registry_path, CONTESTS), 6)
        registry = bindings(self.registry_path)
        store = PdfStore(self.output, self.output / 'unused-archive', {})
        with patch.object(store, 'selected_pdf', side_effect=AssertionError('Do not regenerate reviewed PDF bytes.')):
            for title, pid, _, expected_hash in TASKS:
                published = validate_review(self.output, self.problems[pid], self.memberships[pid], 'editorial', self.contests, registry)
                self.assertEqual(published['kind'], 'official')
                self.assertNotIn('repository_revision', published['source'])
                before = published['native_path'].read_bytes()
                expected = materialize_pdf(store, published, write=False)
                target = store.output / 'objects' / (expected_hash + '.pdf')
                self.assertEqual((expected.kind, expected.digest), ('excerpt', expected_hash))
                self.assertFalse(target.exists())
                actual = materialize_pdf(store, published)
                self.assertEqual(actual.path.read_bytes(), published['excerpt_pdf'])
                self.assertEqual(published['native_path'].read_bytes(), before)
                self.assertEqual((actual.kind, actual.digest), (expected.kind, expected.digest))

    def test_wrong_task_day_or_catalog_lineup_is_rejected(self):
        original = copy.deepcopy(self.source)
        for key, value in [('day', 2), ('catalog_title', 'Queue'), ('catalog_lineup', list(reversed(original['catalog_lineup']))),
                ('index', 'B'), ('kind', 'community'), ('year', 2007)]:
            self.source = copy.deepcopy(original)
            self.source[key] = value
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, 'task/day/lineup'):
                self.verify()

    def test_catalog_mutations_cannot_rebind_a_reviewed_organizer_task(self):
        contest = self.contests[self.source['contest_id']]
        contest['problems'][0], contest['problems'][1] = contest['problems'][1], contest['problems'][0]
        with self.assertRaisesRegex(ValueError, 'task/day/lineup'):
            self.verify()

    def test_whole_booklet_or_nearby_task_cannot_replace_the_reviewed_section(self):
        original = copy.deepcopy(self.source['selection'])
        for replacement in [{'pages': [1, 11]}, {'regions': original['regions'][:1]},
                {'regions': [dict(original['regions'][0], box=[0, 0, 595.2760009765625, 500])]}]:
            self.source['selection'] = replacement
            with self.subTest(selection=replacement), self.assertRaisesRegex(ValueError, 'reviewed section'):
                self.verify()

    def test_native_index_cannot_be_swapped_even_if_its_local_hash_is_resealed(self):
        reference = self.source['publication_index']['snapshot']
        path = self.output / reference['path']
        path.write_bytes(path.read_bytes().replace(b'COMPETITION DAY #1', b'COMPETITION DAY #3'))
        reference['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'index identity'):
            self.verify()

    def test_native_captures_must_bind_exact_original_urls_and_bytes(self):
        reference = self.source['statement']['capture']
        path = self.output / reference['path']
        capture = read_json(path)
        capture['resolved_url'] = 'https://example.org/different-task.pdf'
        path.write_text(json.dumps(capture))
        reference['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'native URL, status or body'):
            self.verify()

    def test_a_different_catalog_statement_version_is_rejected(self):
        path = self.output / 'inputs/archive-index.json'
        index = read_json(path)
        for item in index.values():
            if item['sha256'] == self.source['statement']['original']['sha256']:
                item['sha256'] = '0' * 64
        path.write_text(json.dumps(index))
        with self.assertRaisesRegex(ValueError, 'catalog source binding'):
            self.verify()

    def test_changed_native_packet_cannot_pass_with_a_new_self_declared_checksum(self):
        reference = self.source['original']
        path = self.output / reference['path']
        path.write_bytes(path.read_bytes() + b'changed')
        reference['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'packet version'):
            self.verify()

    def test_changed_excerpt_cannot_pass_with_a_new_self_declared_checksum(self):
        reference = self.source['excerpt']
        path = self.output / reference['path']
        path.write_bytes(path.read_bytes() + b'changed')
        reference['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'individually reviewed native PDF bytes'):
            self.verify()

    def test_evidence_cannot_escape_the_output_inputs_directory(self):
        self.source['publication_index']['snapshot']['path'] = '../outside.html'
        with self.assertRaisesRegex(ValueError, 'inside corpus inputs'):
            self.verify()

    def test_receipt_cannot_be_missing_or_differ_from_its_native_binding(self):
        registry = {(self.pid, 'editorial'): self.source}
        with self.assertRaisesRegex(ValueError, 'missing its reviewed publication receipt'):
            validate_review(self.output, self.problems[self.pid], self.memberships[self.pid], 'editorial', self.contests, registry)
        path = self.output / 'inputs/published-pdfs' / self.pid / 'editorial.json'
        path.parent.mkdir(parents=True)
        path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'receipt differs'):
            validate_review(self.output, self.problems[self.pid], self.memberships[self.pid], 'editorial', self.contests, registry)

    def test_an_unregistered_event_requires_a_separate_reviewed_profile(self):
        self.source['profile'] = 'some-other-edition'
        with self.assertRaisesRegex(ValueError, 'reviewed native event/task profile'):
            self.verify()

    def test_import_refuses_an_existing_conflicting_publication_receipt(self):
        path = self.output / 'inputs/published-pdfs' / self.pid / 'editorial.json'
        path.parent.mkdir(parents=True)
        path.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'conflicts with an existing'):
            import_pdfs(self.output, self.registry_path, [CONTESTS[0]])


if __name__ == '__main__':
    unittest.main()
