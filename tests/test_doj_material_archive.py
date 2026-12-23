"""DOJ archives keep selections intact and never overwrite concurrent edits."""

import copy
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from scripts.archive_doj_materials import archive_selected
from storage.app import StorageError


URL = 'https://doj.kr/api/problem-statements/document?locale=en'


class App:
    def __init__(self, conflict=False):
        self.rows = [{'id': str(index), 'updated_at': '2026-12-05T00:00:00+00:00',
                      'contest_id': 'contest',
                      'is_public': True, 'payload': {'role': 'statement', 'title': 'Statement',
                          'language': 'en', 'url': URL}} for index in range(2)]
        self.objects = []
        self.parent_updates = []
        self.conflict = conflict

    def request(self, path, *, schema, privileged, method=None, body=None):
        from urllib.parse import parse_qs, urlsplit
        query = parse_qs(urlsplit(path).query)
        if schema == 'archive':
            self.objects.append(body)
            return None
        if path.startswith('/rest/v1/contests?'):
            self.parent_updates.append(body)
            return None
        if 'id' not in query:
            return copy.deepcopy(self.rows)
        row = next(row for row in self.rows if row['id'] == query['id'][0][3:])
        if method == 'PATCH':
            if not self.objects:
                raise AssertionError('Reference was written before its archive object.')
            if not self.conflict:
                row['payload'] = copy.deepcopy(body['payload'])
            return None
        return [copy.deepcopy(row)]


class Store:
    backend = 'r2'

    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def prepare(self, contest):
        self.calls += 1
        if self.fail:
            raise StorageError('DOJ returned no file.', 502, 'ARCHIVE_FETCH_FAILED')
        manifest = {'id': 'archive-id', 'sourceUrl': URL, 'finalUrl': URL,
                    'key': 'a' * 64, 'sha256': 'a' * 64, 'size': 10,
                    'contentType': 'application/pdf', 'backend': 'r2'}
        return {'materials': [{**contest['materials'][0], 'archiveId': manifest['id']}]}, [manifest], []


class DojMaterialArchiveTests(TestCase):
    def test_shared_download_is_stored_once_and_existing_payload_is_preserved(self):
        app, store = App(), Store()
        before = copy.deepcopy(app.rows)
        report = StringIO()
        with patch('builtins.print'):
            counts = archive_selected(app, store, report, apply=True)
        self.assertEqual((counts['archived'], counts['files'], store.calls), (2, 1, 1))
        self.assertEqual(len(app.objects), 1)
        self.assertEqual(len(app.parent_updates), 2)
        self.assertNotIn('finalUrl', app.objects[0]['payload'])
        for original, row in zip(before, app.rows):
            self.assertEqual(row['payload'], {**original['payload'], 'archiveId': 'archive-id'})
        self.assertEqual(len(report.getvalue().splitlines()), 2)

    def test_download_failure_and_concurrent_edits_leave_selections_untouched(self):
        for conflict in (False, True):
            with self.subTest(conflict=conflict):
                app, store = App(conflict=conflict), Store(fail=not conflict)
                before = copy.deepcopy(app.rows)
                with patch('builtins.print'):
                    counts = archive_selected(app, store, StringIO(), apply=True)
                self.assertEqual(counts['failed'], 2)
                self.assertEqual(app.rows, before)

    def test_dry_run_does_not_download_or_write(self):
        app, store = App(), Store()
        with patch('builtins.print'):
            counts = archive_selected(app, store, None)
        self.assertEqual(counts, {'pending': 2})
        self.assertEqual(store.calls, 0)
        self.assertEqual(app.objects, [])

    def test_rerun_skips_archived_materials(self):
        app, store = App(), Store()
        app.rows[0]['payload']['archiveId'] = 'existing'
        with patch('builtins.print'):
            counts = archive_selected(app, store, StringIO(), apply=True)
        self.assertEqual(counts['archived'], 1)
        self.assertEqual(app.rows[0]['payload']['archiveId'], 'existing')
