"""Deferred maintenance responses retain real publication and conflict checks."""

import json
from pathlib import Path
import unittest

import test_admin_csv_storage as csv_storage
from test_catalog_storage import json_sql

MIGRATIONS = Path(__file__).resolve().parents[1] / 'supabase/migrations'


class RecentContestStorageTests(unittest.TestCase):
    execute = classmethod(csv_storage.CsvMaterialStorageTests.execute.__func__)
    remove_container = classmethod(csv_storage.CsvMaterialStorageTests.remove_container.__func__)
    setUpClass = classmethod(csv_storage.CsvMaterialStorageTests.setUpClass.__func__)
    sql = csv_storage.CsvMaterialStorageTests.sql

    @classmethod
    def records(cls):
        base = csv_storage.CsvMaterialStorageTests.records.__func__(cls)
        for name in ('20261012060000_selected_attachment_archive.sql',
                     '20261013000000_archived_problem_materials.sql',
                     '20261206020000_deferred_admin_catalog.sql',
                     '20261206030000_render_published_catalog_once.sql'):
            base += (MIGRATIONS / name).read_text()
        return base

    def test_deferral_is_transaction_local_and_normal_catalog_stays_available(self):
        data = json.loads(self.sql('SELECT catalog.admin_catalog();').stdout.strip().splitlines()[-1])
        self.assertTrue(data['contests'])
        self.assertTrue(data['problems'])
        self.assertIn('usages', data)
        result = self.sql("SET LOCAL ps_checklist.defer_admin_catalog='on'; SELECT catalog.admin_catalog();")
        self.assertEqual(json.loads(result.stdout.strip().splitlines()[-1]), {})
        normal = json.loads(self.sql('SELECT catalog.admin_catalog();').stdout.strip().splitlines()[-1])
        self.assertEqual(normal, data)
        for end in ('COMMIT', 'ROLLBACK'):
            result = self.sql("SET LOCAL ps_checklist.defer_admin_catalog='on'; SELECT catalog.admin_catalog(); "
                + end + "; BEGIN; SET LOCAL ROLE service_role; SELECT catalog.admin_catalog();")
            values = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')]
            self.assertEqual(values, [{}, data])

    def test_deferred_publish_still_stores_members_and_materials(self):
        contest, problems = csv_storage.CsvMaterialStorageTests.payload()
        query = "SET LOCAL ps_checklist.defer_admin_catalog='on'; "
        query += f"SELECT catalog.admin_publish_archived({json_sql(contest)},{json_sql(problems)},'{{}}',null,'[]');"
        query += f"SELECT catalog.contest_json('{contest['id']}');"
        result = self.sql(query).stdout.strip().splitlines()
        self.assertEqual(json.loads(result[-2]), {})
        self.assertEqual(json.loads(result[-1]), contest)

    def test_normal_publish_returns_the_complete_updated_catalog(self):
        contest, problems = csv_storage.CsvMaterialStorageTests.payload()
        query = f"SELECT catalog.admin_publish_archived({json_sql(contest)},{json_sql(problems)},'{{}}',null,'[]');"
        query += 'SELECT catalog.admin_catalog();'
        values = [json.loads(line) for line in self.sql(query).stdout.splitlines() if line.startswith('{')]
        self.assertEqual(values[0], values[1])
        self.assertEqual(next(c for c in values[0]['contests'] if c['id'] == contest['id']), contest)

    def test_deferred_publish_still_rejects_stale_versions(self):
        contest, problems = csv_storage.CsvMaterialStorageTests.payload()
        publish = f"SELECT catalog.admin_publish_archived({json_sql(contest)},{json_sql(problems)},'{{}}',null,'[]');"
        result = self.sql("SET LOCAL ps_checklist.defer_admin_catalog='on'; " + publish + publish, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('40001', result.stderr)

    def test_caught_publication_error_restores_normal_response_rendering(self):
        contest, problems = csv_storage.CsvMaterialStorageTests.payload()
        call = f"catalog.admin_publish_archived({json_sql(contest)},{json_sql(problems)},'{{}}',null,'[]')"
        query = f"SELECT {call}; DO $caught$ BEGIN BEGIN PERFORM {call}; "
        query += "EXCEPTION WHEN SQLSTATE '40001' THEN NULL; END; "
        query += "IF current_setting('ps_checklist.defer_admin_catalog',true)='on' THEN "
        query += "RAISE EXCEPTION 'Rendering mode leaked'; END IF; END $caught$; SELECT catalog.admin_catalog();"
        values = [json.loads(line) for line in self.sql(query).stdout.splitlines() if line.startswith('{')]
        self.assertEqual(values[0], values[-1])

    def test_deferred_publish_still_rejects_an_unknown_archive(self):
        contest, problems = csv_storage.CsvMaterialStorageTests.payload()
        contest['problemMaterials'][0]['archiveId'] = '00000000-0000-4000-8000-000000000099'
        query = "SET LOCAL ps_checklist.defer_admin_catalog='on'; "
        query += f"SELECT catalog.admin_publish_archived({json_sql(contest)},{json_sql(problems)},'{{}}',null,'[]');"
        result = self.sql(query, check=False)
        self.assertNotEqual(result.returncode, 0)

    def test_deferral_does_not_grant_public_access(self):
        result = self.sql("SET LOCAL ps_checklist.defer_admin_catalog='on'; SELECT catalog.admin_catalog();",
            role='anon', check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('42501', result.stderr)


if __name__ == '__main__':
    unittest.main()
