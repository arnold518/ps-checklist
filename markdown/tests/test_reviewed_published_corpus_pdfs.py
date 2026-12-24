"""Bindings for analyses without uniform headers and rejection of related variants."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from corpus.packet_corpus_equivalence import EXCERPT_NAVIGATION
from corpus.sources.published_corpus_pdfs import (
    REVIEWED_FORMAT, digest, git_blob, publication_binding, snapshot_directory, validate_pdf, validate_review,
)


class ReviewedPublishedPdfs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pid = '11111111-1111-4111-8111-111111111111'
        self.cid = '22222222-2222-4222-8222-222222222222'
        lineup = [self.pid, '33333333-3333-4333-8333-333333333333', '44444444-4444-4444-8444-444444444444']
        self.problem = {'id': self.pid, 'title': 'Jobs'}
        self.memberships = [{'contest_id': self.cid}]
        url = 'https://boi.cses.fi/files/boi2024_day1.pdf'
        self.contests = {self.cid: {'title': 'Baltic Olympiad in Informatics 2024 Day 1',
            'problems': [{'problemId': pid, 'index': chr(65 + i)} for i, pid in enumerate(lineup)],
            'materials': [{'role': 'statement', 'url': url}],
            'problemMaterials': [{'role': 'statement', 'url': 'https://example.org/jobs.pdf',
                                 'problemId': self.pid, 'archiveId': 'native-statement'}]}}
        self.source = {'binding_format': REVIEWED_FORMAT, 'problem_id': self.pid, 'contest_id': self.cid,
            'role': 'editorial', 'repository_url': 'https://github.com/example/editorials', 'revision': 'a' * 40,
            'file': 'editions/2024/jobs.pdf', 'readme_file': 'readme.md', 'year': 2024, 'day': 1,
            'index': 'A', 'catalog_title': 'Jobs', 'catalog_lineup': lineup, 'statement_url': url,
            'index_title': 'Jobs', 'pages': 1, 'language': 'en', 'kind': None,
            'navigation_policy': EXCERPT_NAVIGATION, 'review_notes': 'Native task and complete published rules compared.',
            'content_review': {'status': 'applicable', 'context': 'solution-notes',
                'statement_url': 'https://example.org/jobs.pdf', 'statement_sha256': 'd' * 64,
                'differences': [], 'notes': 'Analysis solves the published job-profit task.',
                'native_anchors': [{'page': 1, 'box': [0, 0, 200, 70], 'text': 'Jobs Analysis'},
                                   {'page': 1, 'box': [0, 70, 200, 150], 'text': 'Solving job profit'}]}}
        with fitz.open() as document:
            page = document.new_page(width=200, height=150)
            page.insert_text((20, 35), 'Jobs Analysis')
            page.insert_text((20, 100), 'Solving job profit')
            self.body = document.tobytes()
        self.source.update(pdf_sha256=digest(self.body), git_blob_sha1=git_blob(self.body))
        readme = b'| Year | A | B | C |\n| --- | --- | --- | --- |\n| 2024 | [Jobs](editions/2024/jobs.pdf) | Other | Another |\n'
        commit = json.dumps({'sha': 'a' * 40, 'commit': {'tree': {'sha': 'b' * 40}}}).encode()
        tree = json.dumps({'sha': 'b' * 40, 'truncated': False, 'tree': [
            {'path': self.source['file'], 'type': 'blob', 'sha': git_blob(self.body)},
            {'path': 'readme.md', 'type': 'blob', 'sha': git_blob(readme)}]}).encode()
        folder = snapshot_directory(self.root, self.source)
        folder.mkdir(parents=True)
        for name, body in [('readme.md', readme), ('commit.json', commit), ('tree.json', tree)]:
            (folder / name).write_bytes(body)
        (self.root / 'inputs/archive-index.json').write_text(json.dumps({'native-statement': {'sha256': 'd' * 64}}))
        self.source.update(readme_sha256=digest(readme), readme_git_blob_sha1=git_blob(readme),
                           commit_sha256=digest(commit), tree_sha256=digest(tree))

    def binding(self):
        return publication_binding(self.root, self.source, self.problem, self.memberships, self.contests)

    def test_reviewed_analysis_without_uniform_header_is_bound_to_statement(self):
        self.assertTrue(self.binding().endswith('/editions/2024/jobs.pdf'))
        self.assertEqual(validate_pdf(self.body, self.source)[1], 0)

    def test_related_proposal_does_not_fill_published_editorial(self):
        self.source['content_review']['status'] = 'related-only'
        with self.assertRaisesRegex(ValueError, 'applicable content'):
            self.binding()

    def test_wrapped_source_index_label_keeps_exact_words(self):
        folder = snapshot_directory(self.root, self.source)
        readme = b'<table><tr><td>2024</td><td><a href="editions/2024/jobs.pdf">Jobs\nAnalysis</a></td><td>Other</td><td>Another</td></tr></table>\n'
        (folder / 'readme.md').write_bytes(readme)
        tree = json.loads((folder / 'tree.json').read_text())
        tree['tree'][1]['sha'] = git_blob(readme)
        raw_tree = json.dumps(tree).encode()
        (folder / 'tree.json').write_bytes(raw_tree)
        self.source.update(index_title='Jobs Analysis', readme_sha256=digest(readme),
                           readme_git_blob_sha1=git_blob(readme), tree_sha256=digest(raw_tree))
        self.binding()
        self.source['index_title'] = 'Jobs Analysis extra'
        with self.assertRaisesRegex(ValueError, 'different task'):
            self.binding()

    def test_changed_problem_statement_hash_invalidates_review(self):
        self.source['content_review']['statement_sha256'] = 'e' * 64
        with self.assertRaisesRegex(ValueError, 'statement binding'):
            self.binding()

    def test_another_tasks_statement_cannot_be_substituted(self):
        self.contests[self.cid]['problemMaterials'][0]['problemId'] = self.source['catalog_lineup'][1]
        with self.assertRaisesRegex(ValueError, 'statement binding'):
            self.binding()

    def test_native_anchor_text_is_rechecked(self):
        self.source['content_review']['native_anchors'][1]['text'] = 'Unrelated analysis'
        with self.assertRaisesRegex(ValueError, 'native evidence differs'):
            validate_pdf(self.body, self.source)

    def test_native_anchor_bounds_cannot_leave_page(self):
        self.source['content_review']['native_anchors'][0]['box'][2] = 220
        with self.assertRaisesRegex(ValueError, 'native evidence differs'):
            validate_pdf(self.body, self.source)

    def test_proposal_analysis_must_identify_source_version_differences(self):
        self.source['content_review']['context'] = 'proposal-analysis'
        with self.assertRaisesRegex(ValueError, 'applicable content'):
            self.binding()
        self.source['content_review']['differences'] = ['The proposed scoring differs from the published scoring.']
        self.binding()

    def test_native_receipt_keeps_context_without_markdown_readiness(self):
        prefix = self.root / 'inputs/published-pdfs' / self.pid / 'editorial'
        prefix.parent.mkdir(parents=True)
        prefix.with_suffix('.pdf').write_bytes(self.body)
        prefix.with_suffix('.json').write_text(json.dumps({'schema_version': 1, 'binding': self.source,
            'pdf_sha256': digest(self.body), 'navigation_links': 0,
            'presentation': {'widgets': 0, 'named_viewer_actions': 0, 'page_transitions': 0}}))
        result = validate_review(self.root, self.problem, self.memberships, 'editorial', self.contests,
                                 {(self.pid, 'editorial'): self.source})
        self.assertEqual(result['pdf'], self.body)
        self.assertNotIn('markdown', result)
        self.assertEqual(result['source']['publication_context']['kind'], 'solution-notes')


if __name__ == '__main__':
    unittest.main()
