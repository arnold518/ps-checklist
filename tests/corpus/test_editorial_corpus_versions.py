"""Source-version regressions using the actual retained QOJ and SUA E sources."""
from argparse import Namespace
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

import fitz

from corpus.check_problem_corpus import check_corpus, check_pdf_slot
from corpus.sources.editorial_corpus_versions import FORMAT, bindings, reconcile
from corpus.export_problem_corpus import (
    PdfStore, catalog_records, export, read_json, reviewed_transcription, split_problem,
)
from corpus.sources.import_organizer_corpus_pdfs import import_pdfs
from corpus.sources.published_corpus_pdfs import bindings as published_bindings, materialize_pdf, validate_review as published_review
from corpus.sources.qoj_discussion_profiles import RUNTIME_FILES
from corpus.sources.repository_corpus_editorials import validate_review as repository_review
from storage.archive import LOCAL_ROOT

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / 'storage/output/problem-corpus'
NATIVE = CORPUS / 'inputs/sua2025-ecfinal-original-source-recovery'
WORK = CORPUS / 'inputs/sua2025-selected-statement-transcriptions'
SNAPSHOT = WORK / 'E-editorial-version-evidence-v1'
PID = 'f3195acd-b71d-4c09-a0c0-e1bdf5b7e1f0'
CONTEST = '8ce545b5-4bae-5ea1-853f-25bf3a3ab11d'


def sha(body):
    return hashlib.sha256(body).hexdigest()


class EditorialCorpusVersions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        proposal = read_json(NATIVE / 'proposed-published-bindings-v1.json')
        cls.source = next(row for row in proposal['deferred_sources_requiring_existing_QOJ_version_reconciliation'] if row['problem_id'] == PID)
        cls.old_entry = read_json(SNAPSHOT / 'legacy-registry-entry.json')
        cls.old_section = read_json(SNAPSHOT / 'legacy-editorial-section.json')
        cls.old_body = (SNAPSHOT / 'legacy.editorial.md').read_bytes()
        cls.canonical = (SNAPSHOT / 'canonical-before.md').read_bytes()
        catalog = read_json(CORPUS / 'inputs/catalog.json')['data']
        selected_contest = next(row for row in catalog['contests'] if row['id'] == CONTEST)
        ids = {row['problemId'] for row in selected_contest['problems']}
        cls.catalog = {'ok': True, 'data': {'contests': [selected_contest],
                        'problems': [row for row in catalog['problems'] if row['id'] in ids]}}
        cls.archives = read_json(CORPUS / 'inputs/archive-index.json')
        references = {}

        def collect(value):
            if isinstance(value, dict):
                if isinstance(value.get('path'), str) and isinstance(value.get('sha256'), str):
                    references[value['path']] = value['sha256']
                for child in value.values():
                    collect(child)
            elif isinstance(value, list):
                for child in value:
                    collect(child)

        collect(cls.source)
        collect(cls.old_entry)
        collect(RUNTIME_FILES)
        content = read_json(CORPUS / cls.source['applicability_review']['path'])
        for row in content['rows']:
            collect(row['partial_review'])
        cls.files = {}
        for name, fingerprint in references.items():
            body = (CORPUS / name).read_bytes()
            if sha(body) != fingerprint:
                raise AssertionError('Retained fixture changed: ' + name)
            cls.files[name] = body
        for row in content['rows']:
            path = Path(row['partial_review']['path']).with_suffix('.md')
            cls.files[path.as_posix()] = (CORPUS / path).read_bytes()
        prefix = CORPUS / 'inputs/repository-editorials' / PID
        for path in prefix.glob('editorial.*'):
            cls.files[path.relative_to(CORPUS).as_posix()] = path.read_bytes()
        cls.partial_official_review = read_json(NATIVE / 'draft-transcriptions/problems' / (PID + '.editorial.json'))
        cls.official_markdown = (SNAPSHOT / 'official.editorial.md').read_bytes()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        for name, body in self.files.items():
            target = self.output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        self.contests, self.problems, self.memberships = catalog_records(self.catalog, set())
        self.assertEqual(len(self.problems), 12)
        self.save('inputs/catalog.json', self.catalog)
        self.save('inputs/archive-index.json', self.archives)
        self.save('selections.json', {})
        self.save('published.json', {'schema_version': 1, 'sources': [self.source]})
        self.save('repository.json', {'schema_version': 1, 'sources': [self.old_entry]})
        self.assertEqual(import_pdfs(self.output, self.output / 'published.json', [CONTEST]), 1)
        self.store = PdfStore(self.output, LOCAL_ROOT, self.archives)
        self.published = published_review(self.output, self.problems[PID], self.memberships[PID], 'editorial',
                                          self.contests, published_bindings(self.output / 'published.json'))
        self.primary_pdf = materialize_pdf(self.store, self.published)
        review = copy.deepcopy(self.partial_official_review)
        review.update(status='ready', issues=[], kind=self.published['kind'])
        self.save('transcriptions/problems/' + PID + '.editorial.json', review)
        md = self.output / 'transcriptions/problems' / (PID + '.editorial.md')
        md.write_bytes(self.official_markdown)
        self.transcription = reviewed_transcription(self.output / 'transcriptions', self.store, PID, 'editorial',
            self.primary_pdf, self.published['source'])
        checked = repository_review(self.output, self.problems[PID], self.memberships[PID],
                                    self.output / 'repository.json', contests=self.contests, problems=self.problems)
        self.legacy = {'source': checked['source'], 'markdown': checked['markdown'], 'pdf': checked['pdf'],
                       'assets': checked['review']['assets'], 'issues': checked['review']['issues']}
        self.assertEqual(self.legacy['issues'], self.old_section['issues'])
        self.assertEqual(self.legacy['markdown'].strip('\n'), self.old_body.decode().strip('\n'))
        self.binding = {'binding_format': FORMAT, 'problem_id': PID, 'catalog_title': 'Efficient Express',
            'contest_id': CONTEST, 'role': 'editorial',
            'primary': {'url': self.published['source']['url'], 'source_sha256': self.published['source']['source_sha256'],
                        'pdf_sha256': self.primary_pdf.digest, 'markdown_sha256': sha(self.official_markdown),
                        'transcription_review_sha256': self.transcription['source']['transcription_review']['sha256']},
            'retained': {'url': self.legacy['source']['url'], 'source_sha256': self.legacy['source']['source_sha256'],
                         'pdf_sha256': sha(self.legacy['pdf'])},
            'review_notes': 'Keep the original truncated QOJ article partial and unchanged as a distinct version; select the independently reviewed complete native official exposition.'}
        prefix = 'inputs/editorial-versions/' + PID + '/' + self.binding['retained']['source_sha256'] + '/'
        self.save(prefix + 'section.json', self.old_section)
        (self.output / prefix / 'body.md').write_bytes(self.old_body)
        self.binding['retained'].update({
            'section': {'path': prefix + 'section.json', 'sha256': sha((self.output / prefix / 'section.json').read_bytes())},
            'markdown': {'path': prefix + 'body.md', 'sha256': sha(self.old_body)}})
        self.registry()
        canonical = self.output / 'problems' / (PID + '.md')
        canonical.parent.mkdir(exist_ok=True)
        canonical.write_bytes(self.canonical)
        old_pdf = self.store.object(self.legacy['pdf'], 'rendered_source')
        self.store.slot('problems', PID, 'editorial', old_pdf)
        self.args = Namespace(output=self.output, archive=LOCAL_ROOT,
            archive_index=self.output / 'inputs/archive-index.json', contest=[], selections=self.output / 'selections.json',
            published_pdfs=self.output / 'published.json', repository_editorials=self.output / 'repository.json',
            editorial_versions=self.output / 'versions.json', transcriptions=self.output / 'transcriptions',
            coverage_reviews=self.output / 'no-coverage.json', packet_reviews=self.output / 'no-packets.json',
            native_resources=self.output / 'no-native-resources.json', extract=False, assemble=False,
            scan_visuals=False, check_pages=False, progress=False)

    def save(self, name, value):
        path = self.output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=4) + '\n')

    def registry(self):
        self.save('versions.json', {'schema_version': 1, 'reconciliations': [self.binding]})

    def run_export(self):
        return export(self.args, self.catalog, {})

    def direct(self, binding=None):
        return reconcile(self.output, self.problems[PID], self.memberships[PID], binding or self.binding,
            self.published, self.legacy, self.transcription, self.primary_pdf.digest, self.store, write=True)

    def test_real_native_sources_remain_independently_checkable_with_partial_findings(self):
        manifest = self.run_export()
        report = check_corpus(self.args)
        metadata, _, bodies = split_problem((self.output / 'problems' / (PID + '.md')).read_text(), PID)
        self.assertEqual(bodies['editorial'].strip('\n'), self.official_markdown.decode().strip('\n'))
        self.assertEqual(metadata['editorial']['status'], 'ready')
        version = metadata['editorial']['retained_versions'][0]
        self.assertEqual(version, manifest['problems'][PID]['materials']['editorial']['retained_versions'][0])
        self.assertEqual(version['section'], self.old_section)
        self.assertIsNone(version['section']['kind'])
        self.assertEqual(version['section']['status'], 'partial')
        retained = (self.output / version['markdown']['path']).read_bytes()
        self.assertEqual(retained.split(b'---\n', 2)[2], self.old_body)
        self.assertEqual((self.output / version['pdf']['path']).read_bytes(), self.legacy['pdf'])
        self.assertEqual((self.output / 'pdf/problems' / PID / 'editorial.pdf').read_bytes(), self.primary_pdf.path.read_bytes())
        self.assertEqual(report['retained_editorial_versions'], 1)
        self.assertEqual(report['pdf_slots'], 16)
        self.assertEqual(report['source_receipts'], {'published-pdfs': 1, 'repository-editorials': 1})
        self.assertEqual(report['counts']['markdown_editorial_ready'], 1)
        self.assertNotIn('markdown_editorial_partial', report['counts'])

    def test_repeated_export_is_byte_identical_and_keeps_both_PDF_versions(self):
        first = self.run_export()
        selected = [self.output / 'manifest.json', self.output / 'problems' / (PID + '.md'),
                    *list((self.output / 'versions').glob('*.md')),
                    self.output / first['problems'][PID]['materials']['editorial']['retained_versions'][0]['pdf']['path']]
        before = {path: path.read_bytes() for path in selected}
        self.assertEqual(self.run_export(), first)
        self.assertEqual({path: path.read_bytes() for path in selected}, before)
        check_corpus(self.args)

    def test_manual_edits_to_previous_primary_are_never_replaced(self):
        path = self.output / 'problems' / (PID + '.md')
        changed = path.read_bytes() + b'\nManual editorial addition.\n'
        path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, 'current editorial was edited'):
            self.run_export()
        self.assertEqual(path.read_bytes(), changed)
        self.assertEqual((self.output / 'pdf/problems' / PID / 'editorial.pdf').read_bytes(), self.legacy['pdf'])
        self.assertFalse((self.output / 'versions').exists())

    def test_resealed_snapshot_cannot_erase_or_reclassify_original_partial_findings(self):
        reference = self.binding['retained']['section']
        path = self.output / reference['path']
        for changes in ({'issues': [], 'status': 'ready'}, {'kind': 'official'}):
            changed = {**self.old_section, **changes}
            path.write_text(json.dumps(changed, ensure_ascii=False))
            reference['sha256'] = sha(path.read_bytes())
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'validated native body'):
                self.direct()
        self.assertEqual((self.output / 'problems' / (PID + '.md')).read_bytes(), self.canonical)

    def test_primary_source_PDF_body_and_review_are_each_pinned(self):
        for field in ('url', 'source_sha256', 'pdf_sha256', 'markdown_sha256', 'transcription_review_sha256'):
            changed = copy.deepcopy(self.binding)
            changed['primary'][field] = 'https://example.org/wrong.pdf' if field == 'url' else '0' * 64
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'identity changed'):
                self.direct(changed)
        self.assertFalse((self.output / 'versions').exists())

    def test_wrong_task_contest_and_missing_native_source_are_rejected(self):
        for changes in ({'problem_id': str(uuid4())}, {'contest_id': str(uuid4())}, {'catalog_title': 'Different task'}):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, 'exact task'):
                self.direct({**self.binding, **changes})
        for published, repository in ((None, self.legacy), (self.published, None)):
            with self.subTest(published=bool(published)), self.assertRaisesRegex(ValueError, 'two validated sources'):
                reconcile(self.output, self.problems[PID], self.memberships[PID], self.binding,
                    published, repository, self.transcription, self.primary_pdf.digest, self.store, write=True)

    def test_overlap_and_existing_versions_cannot_lose_the_reconciliation_binding(self):
        self.save('versions.json', {'schema_version': 1, 'reconciliations': []})
        with self.assertRaisesRegex(ValueError, 'explicit reconciliation'):
            self.run_export()
        self.registry()
        self.run_export()
        self.save('versions.json', {'schema_version': 1, 'reconciliations': []})
        with self.assertRaisesRegex(ValueError, 'explicit editorial version reconciliation'):
            check_corpus(self.args)

    def test_retained_Markdown_edits_are_neither_overwritten_nor_accepted(self):
        manifest = self.run_export()
        version = manifest['problems'][PID]['materials']['editorial']['retained_versions'][0]
        path = self.output / version['markdown']['path']
        changed = path.read_bytes() + b'\nManual source-version note.\n'
        path.write_bytes(changed)
        for operation in (self.run_export, lambda: check_corpus(self.args)):
            with self.assertRaisesRegex(ValueError, 'retained editorial version was edited'):
                operation()
        self.assertEqual(path.read_bytes(), changed)

    def test_checker_rehashes_retained_PDF_after_an_earlier_successful_check(self):
        manifest = self.run_export()
        check_corpus(self.args)
        version = manifest['problems'][PID]['materials']['editorial']['retained_versions'][0]
        path = (self.output / version['pdf']['path']).resolve()
        path.write_bytes(b'corrupted after the previous successful verification')
        with self.assertRaisesRegex(ValueError, 'PDF bytes differ'):
            check_corpus(self.args)

    def test_native_F_font_warning_is_not_attributed_to_the_clean_retained_editorial(self):
        # F's real native CMEX font emits a metrics warning when its header SVG
        # is checked. E's original rendered PDF emits no warning on slot checks.
        # Keep that source warning associated with the ordinary PDF phase.
        pid = '3b2e9807-3ff8-4a52-b6eb-ee774b4254f3'
        source = WORK / 'draft-transcriptions'
        for suffix in ('json', 'md'):
            (self.output / 'transcriptions/problems' / (pid + '.statement.' + suffix)).write_bytes(
                (source / 'problems' / (pid + '.statement.' + suffix)).read_bytes())
        for asset in read_json(source / 'problems' / (pid + '.statement.json'))['assets']:
            target = self.output / 'transcriptions/assets' / Path(asset['path']).name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((source / 'assets' / target.name).read_bytes())
        manifest = self.run_export()
        version = manifest['problems'][PID]['materials']['editorial']['retained_versions'][0]
        fitz.TOOLS.mupdf_warnings(reset=True)
        check_pdf_slot(self.output, LOCAL_ROOT, 'versions', PID + '/' + version['version_id'],
                       'editorial', version['pdf'], {})
        self.assertEqual(fitz.TOOLS.mupdf_warnings(reset=True), '')
        report = check_corpus(self.args)
        warnings = [record for record in report['pdf_diagnostics']
                    if any('bogus font ascent/descent values (772 / -2960)' in message for message in record['messages'])]
        self.assertTrue(warnings, 'The actual native F font must exercise this regression.')
        self.assertTrue(all(record['scope'] == 'problems' and record['id'] == pid
                            and record['sha256'] == manifest['problems'][pid]['materials']['statement']['pdf']['sha256']
                            for record in warnings))

    def test_unbound_version_files_and_missing_snapshots_cannot_be_ignored(self):
        path = self.output / self.binding['retained']['markdown']['path']
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'snapshot is missing'):
            self.direct()
        path.write_bytes(self.old_body)
        self.run_export()
        orphan = self.output / 'versions' / (str(uuid4()) + '.editorial.' + '0' * 64 + '.md')
        orphan.write_text('Unbound source version.')
        with self.assertRaisesRegex(ValueError, 'differ from their manifest bindings'):
            check_corpus(self.args)

    def test_registry_duplicates_bad_roles_and_unsafe_snapshot_paths_are_rejected(self):
        self.save('bad.json', {'schema_version': 1, 'reconciliations': [self.binding, self.binding]})
        with self.assertRaisesRegex(ValueError, 'conflicting'):
            bindings(self.output / 'bad.json')
        self.save('bad.json', {'schema_version': 1, 'reconciliations': [{**self.binding, 'role': 'statement'}]})
        with self.assertRaisesRegex(ValueError, 'Unsupported'):
            bindings(self.output / 'bad.json')
        changed = copy.deepcopy(self.binding)
        changed['retained']['markdown']['path'] = '../outside.md'
        with self.assertRaisesRegex(ValueError, 'outside its version directory'):
            self.direct(changed)


if __name__ == '__main__':
    unittest.main()
