"""Identity and material checks for reviewed maintenance imports."""

import unittest
from unittest.mock import Mock, patch

from crawler.contracts import FetchContext, FetchError
from catalog.publish_raw_contests import selected_contest_materials
from catalog.publish_reviewed_contests import prepare, validate_archives
from catalog.catalog_maintenance import MaintenanceApp
from storage.archive import ArchiveStore
from storage.app import StorageError


class RecentContestImportTests(unittest.TestCase):
    def test_reviewed_html_editorial_is_explicit_and_missing_downloads_still_block(self):
        pdf, html = 'https://example.org/tasks.pdf', 'https://example.org/editorial/'
        contest = {'materials': [{'role': 'statement', 'url': pdf},
            {'role': 'editorial', 'url': html}], 'problemMaterials': []}
        files = [{'sourceUrl': pdf}]
        validate_archives({'onlineEditorialUrls': [html]}, contest, files, [html])
        with self.assertRaises(StorageError):
            validate_archives({}, contest, files, [html])
        with self.assertRaises(StorageError):
            validate_archives({'onlineEditorialUrls': [html]}, contest, [], [pdf, html])
        with self.assertRaises(StorageError):
            validate_archives({'onlineEditorialUrls': [pdf, html]}, contest, [], [pdf, html])
        with self.assertRaises(StorageError):
            validate_archives({'onlineEditorialUrls': [html]}, contest,
                files + [{'sourceUrl': html}], [])
        proof = {'url': pdf, 'sha256': 'abc', 'size': 42}
        edition = {'onlineEditorialUrls': [html], 'archiveProofs': [proof]}
        with self.assertRaises(StorageError):
            validate_archives(edition, contest, files, [html])
        validate_archives(edition, contest,
            [{'sourceUrl': pdf, 'sha256': 'abc', 'size': 42}], [html])

    def test_downloadable_statement_wins_over_print_page_and_explicit_choice_wins(self):
        page = {'role': 'statement', 'url': 'https://codeforces.com/gym/106825/problems'}
        pdf = {'role': 'statement', 'url': 'https://codeforces.com/gym/106825/attachments/download/1/tasks.pdf'}
        draft = {'contest': {'materials': [page, pdf]}}
        selected_contest_materials(draft, {})
        self.assertEqual(draft['contest']['materials'], [pdf])
        draft['contest']['materials'] = [page, pdf]
        selected_contest_materials(draft, {'link.statement': page['url']})
        self.assertEqual(draft['contest']['materials'], [page])

    def test_exact_judge_identity_reuses_problem_but_same_title_does_not(self):
        review = {'year': '2026'}
        task = {'index': 'A', 'title': 'Macaron', 'link': {
            'atcoder': 'https://atcoder.jp/contests/joig2026final/tasks/joig2026final_a'}, 'materials': []}
        edition = {'key': 'joig-1', 'title': 'JOIG Competition 1', 'category': ['Olympiad', 'JOIG'],
            'link': {}, 'materials': [], 'problems': [task]}
        known = {'id': '00000000-0000-4000-8000-000000000001', 'title': 'Macaron',
            'link': {'qoj': None, 'cf': None, 'atcoder': task['link']['atcoder']}}
        catalog = {'contests': [], 'problems': [known], 'versions': {}}
        exact = prepare(review, edition, catalog)
        self.assertEqual(exact['problems'], [known])
        known['link']['atcoder'] = 'https://atcoder.jp/contests/joi2026yo2/tasks/joi2026yo2_a'
        distinct = prepare(review, edition, catalog)
        self.assertNotEqual(distinct['problems'][0]['id'], known['id'])
        self.assertEqual(prepare(review, edition, catalog), distinct)

    def test_codeforces_file_redirect_cannot_leave_judge_and_response_closes(self):
        response = Mock(status_code=302, headers={'Location': 'https://example.org/file.pdf'})
        store = ArchiveStore({})
        with patch('curl_cffi.requests.get', return_value=response) as get:
            with self.assertRaisesRegex(FetchError, 'outside its public files'):
                store.read_codeforces('https://codeforces.com/gym/123/attachments/file.pdf', FetchContext(10))
        self.assertEqual(get.call_count, 1)
        response.close.assert_called_once()

    def test_codeforces_file_size_is_bounded_and_response_closes(self):
        response = Mock(status_code=200, headers={'Content-Type': 'application/pdf'})
        response.iter_content.return_value = iter([b'%PDF', b'oversized'])
        with patch('curl_cffi.requests.get', return_value=response), patch('storage.archive.MAX_FILE', 8):
            with self.assertRaisesRegex(FetchError, 'download limit'):
                ArchiveStore({}).read_codeforces('https://codeforces.com/gym/123/attachments/file.pdf', FetchContext(10))
        response.close.assert_called_once()

    def test_direct_maintenance_merges_only_committed_returned_records(self):
        import copy
        import json
        cid, pid = ('00000000-0000-4000-8000-000000000001',
                    '00000000-0000-4000-8000-000000000002')
        baseline = {'contests': [], 'problems': [], 'versions': {'contests': {}, 'problems': {}},
            'refresh': {'contests': {}, 'problems': {}}, 'usages': {}}
        delta = {'contests': [{'id': cid}], 'problems': [{'id': pid}],
            'versions': {'contests': {cid: 'new'}, 'problems': {pid: 'new'}},
            'refresh': {'contests': {cid: {}}, 'problems': {pid: {}}}, 'usages': {pid: [{'id': cid}]}}
        app = MaintenanceApp({}, direct_db=True)
        app._catalog = copy.deepcopy(baseline)
        body = {'p_contest': {'id': cid}, 'p_problems': [{'id': pid}],
            'p_versions': {}, 'p_refresh': {}, 'p_archives': []}
        with patch('catalog.catalog_maintenance.psql', return_value='BEGIN\nSET\nSET\n{}\n' + json.dumps(delta) + '\nCOMMIT') as execute:
            self.assertEqual(app.rpc('catalog', 'admin_publish_archived', body, privileged=True), delta)
            sql = execute.call_args.args[1]
            self.assertIn('SET LOCAL ps_checklist.defer_admin_catalog', sql)
            self.assertIn('COMMIT;', sql)
        app._catalog = copy.deepcopy(baseline)
        with patch('catalog.catalog_maintenance.psql', side_effect=ValueError('failed')):
            with self.assertRaises(StorageError):
                app.rpc('catalog', 'admin_publish_archived', body, privileged=True)
        self.assertEqual(app._catalog, baseline)


if __name__ == '__main__':
    unittest.main()
