"""Use the retained original library to protect resource bytes and readiness."""
from argparse import Namespace
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

import fitz

from corpus.check_problem_corpus import check_corpus
from corpus.export_problem_corpus import Pdf, PdfStore, export, reviewed_transcription
from corpus.sources.native_corpus_resources import load_requirements, validate

ROOT = Path(__file__).resolve().parents[2]
RECOVERY = ROOT / 'storage/output/problem-corpus/inputs/ceoi2006-official-source-recovery'


def digest(body):
    return hashlib.sha256(body).hexdigest()


class NativeCorpusResources(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        inputs = self.root / 'inputs'
        inputs.mkdir()
        self.native = inputs / 'library.zip'
        self.capture = inputs / 'capture.json'
        self.index = inputs / 'index.html'
        self.native.write_bytes((RECOVERY / 'native-downloads/tasks/day2/meandian_library.zip').read_bytes())
        self.capture.write_bytes((RECOVERY / 'native-responses/tasks/day2/meandian_library.zip.json').read_bytes())
        self.index.write_bytes((RECOVERY / 'official-index-v1/index.html').read_bytes())
        captured = json.loads(self.capture.read_text())
        self.resource = {'kind': 'native_attachment', 'role': 'required-library', 'required': True,
            'path': '../attachments/' + digest(self.native.read_bytes()) + '.zip',
            'sha256': digest(self.native.read_bytes()), 'source_url': captured['source']['url'],
            'original': {'path': 'inputs/library.zip', 'sha256': digest(self.native.read_bytes())},
            'capture': {'path': 'inputs/capture.json', 'sha256': digest(self.capture.read_bytes())},
            'publication_index': {'url': 'https://hsin.hr/ceoi2006/index.php?page=tasks',
                'href': 'tasks/day2/meandian_library.zip',
                'snapshot': {'path': 'inputs/index.html', 'sha256': digest(self.index.read_bytes())}},
            'selected_members': [r['filename'] for r in captured['ZIP']['members'] if not r['directory']]}
        self.body = 'Use the [original sample library](' + self.resource['path'] + ').\n'
        self.pdf_hash = '1' * 64
        self.requirement = {'problem_id': str(uuid4()), 'role': 'statement', 'pdf_sha256': self.pdf_hash,
            'required_resources': [self.resource['sha256']], 'review_notes': 'The original statement requires this entire library package.'}

    def verify(self, resources=None, body=None, *, install=True):
        return validate(self.root, [self.resource] if resources is None else resources,
            self.body if body is None else body, pdf_sha256=self.pdf_hash,
            requirement=self.requirement, install=install)

    def test_original_library_and_all_members_are_retained_without_extracting_or_running(self):
        self.verify()
        target = (self.root / 'problems' / self.resource['path']).resolve()
        self.assertEqual(target.read_bytes(), self.native.read_bytes())
        self.assertEqual(self.resource['selected_members'], ['c_cpp/libmean.c', 'c_cpp/libmean.h', 'pas/libmean.pas'])
        self.assertFalse((self.root / 'c_cpp').exists())
        self.verify(install=False)

    def test_missing_library_or_changed_statement_version_cannot_claim_readiness(self):
        with self.assertRaisesRegex(ValueError, 'requires its complete registered'):
            self.verify(resources=[])
        self.pdf_hash = '2' * 64
        with self.assertRaisesRegex(ValueError, 'requires its complete registered'):
            self.verify()

    def test_header_alone_cannot_stand_in_for_the_original_required_library(self):
        self.resource['selected_members'] = ['c_cpp/libmean.h']
        with self.assertRaisesRegex(ValueError, 'all original files'):
            self.verify()

    def test_required_file_path_in_code_is_not_a_download_link(self):
        with self.assertRaisesRegex(ValueError, 'must be linked'):
            self.verify(body='`' + self.resource['path'] + '`')

    def test_resource_cannot_be_downgraded_or_rebound_to_another_native_link(self):
        before = copy.deepcopy(self.resource)
        self.resource['required'] = False
        with self.assertRaises(ValueError):
            self.verify()
        self.resource = before
        self.resource['publication_index']['href'] = 'tasks/day2/meandian_test.zip'
        with self.assertRaisesRegex(ValueError, 'publication index'):
            self.verify()

    def test_native_and_public_file_corruption_are_both_rejected(self):
        self.verify()
        public = (self.root / 'problems' / self.resource['path']).resolve()
        public.write_bytes(public.read_bytes() + b'changed')
        with self.assertRaisesRegex(ValueError, 'local native attachment'):
            self.verify(install=False)
        self.native.write_bytes(self.native.read_bytes() + b'changed')
        with self.assertRaisesRegex(ValueError, 'exact retained input bytes'):
            self.verify()

    def test_forged_zip_member_metadata_is_rejected_even_with_a_resealed_capture(self):
        captured = json.loads(self.capture.read_text())
        captured['ZIP']['members'][1]['sha256'] = '0' * 64
        self.capture.write_text(json.dumps(captured))
        self.resource['capture']['sha256'] = digest(self.capture.read_bytes())
        with self.assertRaisesRegex(ValueError, 'ZIP members'):
            self.verify()

    def test_requirement_registry_retains_exact_roles_and_rejects_duplicate_bindings(self):
        path = self.root / 'requirements.json'
        path.write_text(json.dumps({'schema_version': 1, 'problems': [self.requirement]}))
        key = self.requirement['problem_id'], 'statement'
        self.assertEqual(load_requirements(path)[key], self.requirement)
        self.assertEqual(load_requirements(path, set()), {})
        path.write_text(json.dumps({'schema_version': 1, 'problems': [self.requirement] * 2}))
        with self.assertRaisesRegex(ValueError, 'unique role'):
            load_requirements(path)

    def test_export_and_full_check_bind_library_metadata_and_reject_its_removal(self):
        root = self.root
        inputs = root / 'inputs'
        archive = root / 'archive'
        archive.mkdir()
        aid, cid, pid = (str(uuid4()) for _ in range(3))
        with fitz.open() as document:
            document.new_page().insert_text((40, 60), 'Library task. Use the original sample library.')
            pdf = document.tobytes()
        fingerprint = digest(pdf)
        (archive / fingerprint).write_bytes(pdf)
        archive_index = inputs / 'archive-index.json'
        archive_index.write_text(json.dumps({aid: {'key': fingerprint, 'sha256': fingerprint,
            'size': len(pdf), 'contentType': 'application/pdf'}}))
        catalog = {'problems': [{'id': pid, 'title': 'Library task', 'link': {}}],
            'contests': [{'id': cid, 'title': 'Library fixture', 'category': ['Olympiad'], 'year': '2006',
                'problems': [{'problemId': pid, 'index': 'A'}],
                'problemMaterials': [{'role': 'statement', 'problemId': pid,
                    'url': 'https://example.org/task.pdf', 'archiveId': aid}]}]}
        (inputs / 'catalog.json').write_text(json.dumps(catalog))
        selections = inputs / 'selections.json'
        selections.write_text('{}')
        transcriptions = root / 'transcriptions'
        transcriptions.mkdir()
        requirements = inputs / 'requirements.json'
        requirement = {**self.requirement, 'problem_id': pid, 'pdf_sha256': fingerprint}
        requirements.write_text(json.dumps({'schema_version': 1, 'problems': [requirement]}))
        args = Namespace(contest=[], output=root, archive=archive, archive_index=archive_index,
            selections=selections, extract=True, assemble=True, scan_visuals=True,
            transcriptions=transcriptions, native_resources=requirements)
        before = export(args, catalog, {})
        directory = transcriptions / 'problems'
        directory.mkdir()
        body = 'Library task. Given a list of numbers, print the largest sum of two different elements. Use the [original sample library](' + self.resource['path'] + ').\n'
        (directory / (pid + '.statement.md')).write_text(body)
        review = {'schema_version': 1, 'problem_id': pid, 'role': 'statement', 'status': 'ready',
            'source': before['problems'][pid]['materials']['statement']['pdf']['source'],
            'pdf_sha256': fingerprint, 'markdown_sha256': digest(body.encode()), 'language': 'en',
            'reviewed_pdf_pages': [1], 'issues': [], 'assets': [], 'resources': [self.resource],
            'task_mode': 'communication', 'review_notes': 'Synthetic complete statement using the exact retained original library.'}
        review_path = directory / (pid + '.statement.json')
        review_path.write_text(json.dumps(review))
        current = export(args, catalog, {})
        material = current['problems'][pid]['materials']['statement']
        self.assertEqual(material['markdown_status'], 'ready')
        self.assertEqual(material['resources'], [self.resource])
        check = Namespace(output=root, archive=archive, selections=selections, transcriptions=transcriptions,
            native_resources=requirements, check_pages=True)
        self.assertEqual(check_corpus(check)['counts']['markdown_statement_ready'], 1)
        review.pop('resources')
        review_path.write_text(json.dumps(review))
        with self.assertRaisesRegex(ValueError, 'requires its complete registered'):
            check_corpus(check)
        review.update(status='partial', issues=['Required library has not been retained.'])
        review_path.write_text(json.dumps(review))
        # Partial source work remains representable while the original file is missing.
        partial = reviewed_transcription(transcriptions, PdfStore(root, archive, {}), pid, 'statement',
            Pdf(fingerprint, archive / fingerprint, 'archived'),
            before['problems'][pid]['materials']['statement']['pdf']['source'], resource_requirement=requirement)
        self.assertEqual(partial['status'], 'partial')


if __name__ == '__main__':
    unittest.main()
