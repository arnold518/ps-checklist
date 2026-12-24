"""Pinned native Markdown retains its formulas, text diagrams and resources."""
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

from bs4 import BeautifulSoup

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from corpus.sources.boi_corpus_markdown import ast, digest, document_html, has_math_table, markdown, nodes, resource_url, validate_fonts, validate_publication, validate_review
from corpus.sources.published_corpus_pdfs import MARKDOWN_FORMAT, TEXT_FORMAT, git_blob, snapshot_directory, source_urls


class NativeRepositoryMarkdown(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pid = '11111111-1111-4111-8111-111111111111'
        self.cid = '22222222-2222-4222-8222-222222222222'
        lineup = [self.pid,'33333333-3333-4333-8333-333333333333','44444444-4444-4444-8444-444444444444']
        self.problem = {'id':self.pid,'title':'Task'}
        self.memberships = [{'contest_id':self.cid}]
        self.original = b'# Task Editorial (unofficial)\n\nKeep $10^{N^2}$ and $N \\leq 4$.\n\n```\n1  2\n  3\n```\n\n| M | N |\n|---|---|\n| 3 | 2 |\n\nRead the [results](results.txt).\n'
        self.resource = {'file':'editions/2003/results.txt','kind':'linked-text',
            'sha256':digest(b'Exact result file\n'),'git_blob_sha1':git_blob(b'Exact result file\n')}
        self.source = {'binding_format':MARKDOWN_FORMAT,'problem_id':self.pid,'contest_id':self.cid,'role':'editorial',
            'repository_url':'https://github.com/example/editorials','revision':'a'*40,'file':'editions/2003/task.md',
            'readme_file':'readme.md','year':2003,'day':1,'index':'A','catalog_title':'Task','index_title':'Task',
            'catalog_lineup':lineup,'statement_url':'https://boi.cses.fi/files/boi2003_day1.pdf',
            'source_sha256':digest(self.original),'git_blob_sha1':git_blob(self.original),'language':'en','kind':'community',
            'resources':[self.resource],'review_notes':'Base task, source context and complete final statement compared.',
            'content_review':{'status':'applicable','context':'solution-notes','statement_url':'https://example.org/task.pdf',
                'statement_sha256':'d'*64,'differences':[],'notes':'The same task objective and complete constraints are covered.',
                'native_anchors':[{'first_line':1,'last_line':1,'text':'# Task Editorial (unofficial)'},
                    {'first_line':3,'last_line':3,'text':'Keep $10^{N^2}$ and $N \\leq 4$.'}]}}
        self.contests = {self.cid:{'title':'Baltic Olympiad in Informatics 2003 Day 1',
            'problems':[{'problemId':pid,'index':chr(65+i)} for i,pid in enumerate(lineup)],
            'materials':[{'role':'statement','url':self.source['statement_url']}],
            'problemMaterials':[{'role':'statement','problemId':self.pid,'url':'https://example.org/task.pdf','archiveId':'task'}]}}
        readme = b'| Year | A | B | C |\n|---|---|---|---|\n| 2003 | [Task](editions/2003/task.md)* | Other | Third |\n'
        commit = json.dumps({'sha':'a'*40,'commit':{'tree':{'sha':'b'*40}}}).encode()
        tree = json.dumps({'sha':'b'*40,'truncated':False,'tree':[
            {'path':self.source['file'],'type':'blob','sha':git_blob(self.original)},
            {'path':'readme.md','type':'blob','sha':git_blob(readme)},
            {'path':self.resource['file'],'type':'blob','sha':self.resource['git_blob_sha1']}]}).encode()
        directory = snapshot_directory(self.root,self.source)
        directory.mkdir(parents=True)
        for name,body in [('readme.md',readme),('commit.json',commit),('tree.json',tree)]:
            (directory/name).write_bytes(body)
        self.source.update(readme_sha256=digest(readme),readme_git_blob_sha1=git_blob(readme),commit_sha256=digest(commit),tree_sha256=digest(tree))
        (self.root/'inputs/archive-index.json').write_text(json.dumps({'task':{'sha256':'d'*64}}))

    def publication(self):
        return validate_publication(self.root,self.source,self.problem,self.memberships,self.contests,self.original)

    def repin(self,body):
        self.original = body
        self.source.update(source_sha256=digest(body),git_blob_sha1=git_blob(body))

    def test_native_words_math_tables_and_code_are_unchanged_except_link_target(self):
        converted = markdown(self.source,self.original)
        self.assertEqual(converted,self.original.decode().replace('](results.txt)',']('+resource_url(self.source,self.resource)+')'))
        parsed = ast(converted)
        self.assertEqual([n['c'][1] for n in nodes(parsed,'Math')],['10^{N^2}',r'N \leq 4'])
        self.assertEqual([n['c'][1] for n in nodes(parsed,'CodeBlock')],['1  2\n  3'])
        self.assertEqual(len(nodes(parsed,'Table')),1)
        self.assertTrue(self.publication().endswith('/editions/2003/task.md'))

    def test_legacy_plain_text_retains_punctuation_tabs_blank_lines_and_literal_markup(self):
        original = '# literal heading\r\n\r\n“quotes” – * a_b $N$\r\n\t1  2 \r\n\r\n```\r\n![literal](image.png)\r\n'.encode('windows-1252')
        self.repin(original)
        self.source.update(binding_format=TEXT_FORMAT, file='editions/2003/task.txt',
                           encoding='windows-1252', resources=[])
        converted = markdown(self.source, original)
        document = ast(converted)
        self.assertEqual(len(document['blocks']), 1)
        self.assertEqual(nodes(document, 'CodeBlock')[0]['c'][1], original.decode('windows-1252').replace('\r\n', '\n'))
        self.assertEqual(nodes(document, 'Image') + nodes(document, 'Math') + nodes(document, 'Link'), [])
        self.assertTrue(converted.startswith('````text\n'))
        self.assertTrue(source_urls(self.source)[0].endswith('/editions/2003/task.txt'))

    def test_plain_text_requires_explicit_encoding_and_rejects_lossy_decoding(self):
        original = b'Original \x93quotes\x94\r\n'
        self.repin(original)
        self.source.update(binding_format=TEXT_FORMAT, file='editions/2003/task.txt', resources=[])
        for encoding in (None, 'latin1', 'auto'):
            self.source['encoding'] = encoding
            with self.assertRaisesRegex(ValueError, 'explicit supported source encoding'):
                markdown(self.source, original)
        self.source['encoding'] = 'utf-8-sig'
        with self.assertRaises(UnicodeDecodeError):
            markdown(self.source, original)

    def test_plain_text_rejects_wrong_file_type_or_markdown_resource_bindings(self):
        self.source.update(binding_format=TEXT_FORMAT, encoding='utf-8-sig')
        with self.assertRaisesRegex(ValueError, 'safe source paths'):
            markdown(self.source, self.original)
        self.source['file'] = 'editions/2003/task.txt'
        with self.assertRaisesRegex(ValueError, 'cannot declare Markdown resource bindings'):
            markdown(self.source, self.original)

    def test_wrong_source_bytes_or_git_blob_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'bytes differ'):
            markdown(self.source,self.original+b' ')
        self.source['git_blob_sha1'] = 'f'*40
        with self.assertRaisesRegex(ValueError,'bytes differ'):
            markdown(self.source,self.original)

    def test_rendered_text_diagrams_retain_exact_native_code_whitespace(self):
        font = b'OTTO'+struct.pack('>H',1)+b'\0'*6+b'MATH'+b'\0'*12
        body = '```\n1  2\n  3\n```\n\n```\nR - 5\n\n```\n'
        rendered = BeautifulSoup(document_html(body,font,'en'),'lxml')
        self.assertEqual([node.get_text() for node in rendered.select('pre code')],
                         ['1  2\n  3','R - 5\n'])

    def test_relative_resource_cannot_be_silently_dropped(self):
        self.source['resources'] = []
        with self.assertRaisesRegex(ValueError,'lacks a pinned resource'):
            markdown(self.source,self.original)

    def test_resource_cannot_escape_its_source_edition(self):
        self.source['resources'][0]['file'] = '../results.txt'
        with self.assertRaisesRegex(ValueError,'invalid linked resource'):
            markdown(self.source,self.original)

    def test_native_code_containing_link_syntax_is_not_rewritten(self):
        self.repin(self.original.replace(b'1  2',b'[literal](results.txt)'))
        with self.assertRaisesRegex(ValueError,'separate source-location review'):
            markdown(self.source,self.original)

    def test_figures_and_embedded_html_require_asset_review(self):
        for addition in [b'\n![figure][img]\n\n[img]: figure.png\n',b'\n<svg><path d="M0 0"/></svg>\n',b'\n<img src="figure.png">\n']:
            source = copy.deepcopy(self.source)
            body = self.original+addition
            source.update(source_sha256=digest(body),git_blob_sha1=git_blob(body))
            with self.assertRaisesRegex(ValueError,'explicit asset review'):
                markdown(source,body)

    def test_changed_final_statement_invalidates_review(self):
        self.source['content_review']['statement_sha256'] = 'e'*64
        with self.assertRaisesRegex(ValueError,'final statement binding'):
            self.publication()

    def test_related_proposal_is_not_an_applicable_editorial(self):
        self.source['content_review']['status'] = 'related-only'
        with self.assertRaisesRegex(ValueError,'applicable final-statement'):
            self.publication()

    def test_changed_native_source_line_invalidates_review(self):
        self.source['content_review']['native_anchors'][1]['text'] = 'Another task'
        with self.assertRaisesRegex(ValueError,'source-line evidence changed'):
            self.publication()

    def test_unofficial_disclaimer_cannot_be_reclassified(self):
        self.source['kind'] = None
        with self.assertRaisesRegex(ValueError,'community classification'):
            self.publication()

    def test_resource_must_be_the_blob_from_the_pinned_tree(self):
        directory = snapshot_directory(self.root,self.source)
        tree = json.loads((directory/'tree.json').read_text())
        tree['tree'][2]['sha'] = 'e'*40
        body = json.dumps(tree).encode()
        (directory/'tree.json').write_bytes(body)
        self.source['tree_sha256'] = digest(body)
        with self.assertRaisesRegex(ValueError,'absent from its pinned tree'):
            self.publication()

    def test_registered_markdown_requires_its_receipt(self):
        with self.assertRaisesRegex(ValueError,'missing its source receipt'):
            validate_review(self.root,self.source,self.problem,self.memberships,self.contests)

    def test_font_table_license_and_provenance_are_checked(self):
        # Only a table-directory fixture; an actual browser must still load the
        # full real font successfully before any rendering can be reviewed.
        font = b'OTTO'+struct.pack('>H',1)+b'\0'*6+b'MATH'+b'\0'*12
        self.assertTrue(has_math_table(font))
        self.assertFalse(has_math_table(b'OTTO'+b'\0'*8))
        parts = {'font.otf':font,'license.txt':b'Font license','provenance.json':json.dumps({'font_sha256':digest(font)}).encode()}
        validate_fonts(parts)
        parts['license.txt'] = b''
        with self.assertRaisesRegex(ValueError,'do not agree'):
            validate_fonts(parts)


if __name__ == '__main__':
    unittest.main()
