"""Applying migrations to the hosted database, without a database."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import deploy_database


class SchemaTest(unittest.TestCase):
    def apply(self, text):
        sent = []
        with tempfile.TemporaryDirectory() as folder:
            migrations = Path(folder) / 'supabase/migrations'
            migrations.mkdir(parents=True)
            (migrations / '20260101000000_titles.sql').write_text(text)
            with patch.object(deploy_database, 'ROOT', Path(folder)), \
                    patch.object(deploy_database, 'psql', lambda config, sql: sent.append(sql) or ''):
                deploy_database.schema({})
        return sent[-1]

    def test_receipt_goes_before_commit_when_uppercase_changes_the_length(self):
        sql = self.apply("BEGIN;\nSELECT 'Afﬁne ß';\ncommit;\n")
        self.assertRegex(sql, r"(?s)^BEGIN;\nSELECT 'Afﬁne ß';\nINSERT INTO [^\n]+;\ncommit;\n$")

    def test_migration_without_commit_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'no explicit COMMIT'):
            self.apply('SELECT 1;\n')


if __name__ == '__main__':
    unittest.main()
