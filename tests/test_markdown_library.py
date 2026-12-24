"""The exported library must work without anything outside its folder."""
from pathlib import Path
import json
import tempfile
import unittest

from scripts.export_markdown_library import build, section_state, verify

TEXT = 'You are given the roads between the towns and you must find the length of the shortest path to the last one.\n'
PID = '00000000-0000-4000-8000-000000000001'


class LibraryTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.corpus, self.library = self.root / 'corpus', self.root / 'library'
        for name in ('problems', 'assets'):
            (self.corpus / name).mkdir(parents=True)

    def save(self, statement, method='tex_pdf'):
        ready = {'status': 'ready', 'language': 'en', 'sources': [{'url': 'https://example.com/a.pdf', 'method': method}]}
        metadata = {'problem_id': PID, 'statement': ready, 'editorial': {'status': 'missing', 'sources': []}}
        (self.corpus / f'problems/{PID}.md').write_text(
            f'---\n{json.dumps(metadata)}\n---\n\n# Roads\n\n## Statement\n\n{statement}\n## Editorial\n')
        (self.corpus / 'manifest.json').write_text(json.dumps({
            'problems': {PID: {'title': 'Roads', 'memberships': [{'contest_id': 'c', 'index': 'A', 'group_id': None}]}},
            'contests': {'c': {'title': 'Contest'}}}))

    def test_pictures_are_copied(self):
        (self.corpus / 'assets/a.png').write_bytes(b'picture')
        self.save(TEXT + '\n![Figure 1](../assets/a.png)\n')
        build(self.corpus, self.library)
        verify(self.library)
        self.assertEqual((self.library / 'assets/a.png').read_bytes(), b'picture')
        page = (self.library / f'problems/{PID}.md').read_text()
        self.assertIn('"made_by": "script"', page)
        self.assertIn('## Editorial\n\n*Not available.*', page)
        self.assertIn(f'- A. [Roads](problems/{PID}.md) (S)', (self.library / 'README.md').read_text())

    def test_missing_or_remote_pictures_stop_the_export(self):
        for link in ('../assets/gone.png', 'https://example.com/a.png'):
            self.save(TEXT + f'\n![Figure 1]({link})\n')
            with self.subTest(link), self.assertRaises(ValueError):
                build(self.corpus, self.root / link[-8:])

    def test_unusable_sections_are_left_out(self):
        ready = {'status': 'ready', 'language': 'en', 'sources': []}
        self.assertIsNone(section_state(ready, TEXT))
        self.assertEqual(section_state({**ready, 'language': 'ja'}, TEXT), 'language')
        self.assertEqual(section_state(ready, '最短経路を求めてください。' * 5), 'language')
        self.assertEqual(section_state(ready, TEXT + '<p style="position:absolute">a</p>' * 9), 'layout')
        self.assertEqual(section_state({**ready, 'status': 'partial'}, TEXT), 'unfinished')


if __name__ == '__main__':
    unittest.main()
