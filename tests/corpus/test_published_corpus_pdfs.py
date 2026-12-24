import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from corpus.sources.published_corpus_pdfs import (FORMAT, digest, git_blob, snapshot_directory,
    publication_binding, validate_pdf, validate_review)


class PublishedPdfBindings(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.pid = '11111111-1111-4111-8111-111111111111'
        self.cid = '22222222-2222-4222-8222-222222222222'
        self.other = ['33333333-3333-4333-8333-333333333333', '44444444-4444-4444-8444-444444444444']
        self.problem = {'id': self.pid, 'title': 'Jobs'}
        self.memberships = [{'contest_id': self.cid}]
        lineup = [self.pid, *self.other]
        statement = 'https://boi.cses.fi/files/boi2024_day1.pdf'
        self.contests = {self.cid: {'title': 'Baltic Olympiad in Informatics 2024 Day 1',
            'problems': [{'problemId': pid, 'index': chr(65 + i)} for i, pid in enumerate(lineup)],
            'materials': [{'role': 'statement', 'url': statement}]}}
        self.source = {'binding_format': FORMAT, 'problem_id': self.pid, 'contest_id': self.cid,
            'role': 'editorial', 'repository_url': 'https://github.com/example/editorials', 'revision': 'a' * 40,
            'file': 'editions/2024/jobs.pdf', 'readme_file': 'readme.md',
            'year': 2024, 'day': 1, 'index': 'A', 'catalog_title': 'Jobs', 'catalog_lineup': lineup,
            'statement_url': statement, 'index_title': 'Jobs', 'pdf_task': 'Jobs',
            'pages': 1, 'language': 'en', 'kind': None, 'review_notes': 'Reviewed the native publication.'}
        with fitz.open() as document:
            document.new_page().insert_text((40, 50), 'BOI 2024\nDay 1\nTask: Jobs\nNative analysis')
            self.body = document.tobytes()
        self.source.update(pdf_sha256=digest(self.body), git_blob_sha1=git_blob(self.body))
        self.readme = b'| Year | A | B | C | D | E | F |\n| --- | --- | --- | --- | --- | --- | --- |\n| 2024 | [Jobs](editions/2024/jobs.pdf) | Portal | Trains | Fire | Tiles | Wall |\n'
        self.commit = {'sha': self.source['revision'], 'commit': {'tree': {'sha': 'b' * 40}}}
        self.tree = {'sha': 'b' * 40, 'truncated': False, 'tree': [
            {'path': self.source['file'], 'type': 'blob', 'sha': git_blob(self.body)},
            {'path': 'readme.md', 'type': 'blob', 'sha': git_blob(self.readme)}]}
        self.save_snapshot()
        prefix = self.output / 'inputs/published-pdfs' / self.pid / 'editorial'
        prefix.parent.mkdir(parents=True)
        prefix.with_suffix('.pdf').write_bytes(self.body)
        prefix.with_suffix('.json').write_text(json.dumps({'schema_version': 1, 'binding': self.source,
            'pdf_sha256': digest(self.body), 'navigation_links': 0}))

    def save_snapshot(self):
        directory = snapshot_directory(self.output, self.source)
        directory.mkdir(parents=True, exist_ok=True)
        commit, tree = json.dumps(self.commit).encode(), json.dumps(self.tree).encode()
        (directory / 'readme.md').write_bytes(self.readme)
        (directory / 'commit.json').write_bytes(commit)
        (directory / 'tree.json').write_bytes(tree)
        self.source.update(readme_sha256=digest(self.readme), readme_git_blob_sha1=git_blob(self.readme),
                           commit_sha256=digest(commit), tree_sha256=digest(tree))

    def binding(self):
        return publication_binding(self.output, self.source, self.problem, self.memberships, self.contests)

    def test_native_pdf_is_retained_without_markdown_readiness_claim(self):
        result = validate_review(self.output, self.problem, self.memberships, 'editorial', self.contests,
                                 {(self.pid, 'editorial'): self.source})
        self.assertEqual(result['pdf'], self.body)
        self.assertIsNone(result['kind'])
        self.assertEqual(result['source']['locator']['pages'], [1, 1])
        self.assertNotIn('markdown', result)

    def test_wrong_task_column_rejected_even_with_new_readme_hash(self):
        self.readme = self.readme.replace(b'[Jobs](editions/2024/jobs.pdf)', b'Jobs').replace(b'| Portal |', b'| [Jobs](editions/2024/jobs.pdf) |')
        self.tree['tree'][1]['sha'] = git_blob(self.readme)
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'different task'):
            self.binding()

    def test_reordered_published_lineup_rejected(self):
        self.contests[self.cid]['problems'][0], self.contests[self.cid]['problems'][1] = self.contests[self.cid]['problems'][1], self.contests[self.cid]['problems'][0]
        with self.assertRaisesRegex(ValueError, 'lineup'):
            self.binding()

    def test_missing_catalogued_statement_publication_rejected(self):
        self.contests[self.cid]['materials'] = []
        with self.assertRaisesRegex(ValueError, 'statement publication'):
            self.binding()

    def test_changed_repository_revision_rejected(self):
        self.commit['sha'] = 'c' * 40
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'revision or tree'):
            self.binding()

    def test_blob_not_present_in_pinned_tree_rejected(self):
        self.tree['tree'][0]['sha'] = 'c' * 40
        self.save_snapshot()
        with self.assertRaisesRegex(ValueError, 'registered repository blob'):
            self.binding()

    def test_changed_pdf_rejected_by_both_fingerprints(self):
        with self.assertRaisesRegex(ValueError, 'pinned source blob'):
            validate_pdf(self.body + b'\nchanged', self.source)

    def test_wrong_native_task_header_rejected_after_fingerprints_updated(self):
        source = copy.deepcopy(self.source)
        source['pdf_task'] = 'Portal'
        with self.assertRaisesRegex(ValueError, 'native year/day/task header'):
            validate_pdf(self.body, source)

    def test_parent_path_rejected(self):
        self.source['file'] = '../jobs.pdf'
        with self.assertRaisesRegex(ValueError, 'safe source paths'):
            self.binding()

    def test_native_header_prefix_is_not_a_task_match(self):
        with fitz.open() as document:
            document.new_page().insert_text((40, 50), 'BOI 2024\nDay 1\nTask: Jobs extra\nNative analysis')
            body = document.tobytes()
        source = copy.deepcopy(self.source)
        source.update(pdf_sha256=digest(body), git_blob_sha1=git_blob(body))
        with self.assertRaisesRegex(ValueError, 'native year/day/task header'):
            validate_pdf(body, source)


if __name__ == '__main__':
    unittest.main()
