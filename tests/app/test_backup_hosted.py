import io
from pathlib import Path
import tempfile
import unittest

from scripts import backup_hosted

KEY = 'notes/' + '/'.join(['11111111-1111-4111-8111-111111111111'] * 3) + '.md'
OTHER = KEY.replace('1.md', '2.md')


class Bucket:
    def __init__(self, files):
        self.files = files

    def get_paginator(self, name):
        return self

    def paginate(self, Bucket):
        # Two pages, the last one empty, as R2 may return.
        return [{'Contents': [{'Key': key} for key in self.files]}, {}]

    def get_object(self, Bucket, Key):
        return {'Body': io.BytesIO(self.files[Key])}


class HostedBackupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_notes_are_copied_and_lost_ones_reported(self):
        result = backup_hosted.copy_notes(Bucket({KEY: b'# Note'}), 'notes', [KEY, OTHER], self.folder)
        self.assertEqual(result, (1, [OTHER]))
        self.assertEqual((self.folder / KEY).read_bytes(), b'# Note')

    def test_a_note_name_cannot_leave_the_backup(self):
        with self.assertRaises(ValueError):
            backup_hosted.copy_notes(Bucket({'notes/../../x.md': b''}), 'notes', [], self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_files_absent_here_are_listed(self):
        (self.folder / 'a').touch()
        self.assertEqual(backup_hosted.missing_files(['b', 'a'], self.folder), ['b'])

    def test_a_local_database_is_refused(self):
        with self.assertRaises(ValueError):
            backup_hosted.read({'SUPABASE_DB_URL': 'postgresql://postgres@127.0.0.1:54322/postgres'}, 'SELECT 1;')


if __name__ == '__main__':
    unittest.main()
