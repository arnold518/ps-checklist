"""Original statement/tree/edition binding, separate from judge reconstructions."""

import copy
import hashlib
import json
import posixpath
import unittest

from bs4 import BeautifulSoup
from tests.corpus import test_qoj_corpus_statements as native_fixture

from corpus.sources import nocow_corpus_statements as archive
from corpus.sources import qoj_corpus_statements as qoj


class ArchivedOriginalStatements(unittest.TestCase):
    write_source = native_fixture.NativeQojStatements.write_source

    def setUp(self):
        native_fixture.NativeQojStatements.setUp(self)
        self.contest.update(title='USACO 2006 October Contest (Gold)',year='2007',contestLabel='October',
            category=['Olympiad','USA Computing Olympiad (USACO)','Gold Division'])
        self.html = self.html.replace('Fixture Contest',self.contest['title'])
        self.write_source()
        self.context = {k:copy.deepcopy(self.spec[k]) for k in ('source_path','source_sha256','url','review_note')}
        self.original = '''<!doctype html><html><head><title>NOCOW - USACO:guess</title></head><body>
<h1 class="firstHeading">USACO:guess</h1><div id="bodyContent"><p>Navigation only.</p>
<p>Fixture [Traditional, 2006]</p><p>This is an interactive task. Read 10 &lt;= N &lt;= 1,000,000.</p>
<p>Reply H, L or OK. Flush stdout before reading.</p><pre>--&gt; 10\n&lt;-- 4\n--&gt; L\n&lt;-- 7\n--&gt; OK</pre>
<hr/>JAVA USERS ----------------------\n<p>public class guess {</p><pre>\n\n1\t2\n\n3</pre>
<p>PROBLEM NAME: guess</p><p>INPUT FORMAT:</p><pre>Read N, then each reply.</pre>
<p>SAMPLE INPUT (standard input):</p><pre>10</pre><p>OUTPUT FORMAT:</p><p>Each line is a guess.</p>
<p>SAMPLE OUTPUT (standard output):</p><pre>...[see above]...</pre>\n
<div class="printfooter">From http://www.nocow.cn/index.php/USACO:guess</div></div>
<ul><li id="credits">Last edited by ArchiveEditor in 2007.</li><li id="copyright">Content under
<a href="http://www.gnu.org/copyleft/fdl.html">GNU Free Documentation License 1.2</a></li></ul></body></html>'''
        self.index = '''<html><body><h2>2006-2007</h2><h3>October(Qualification)</h3><ul><li>Gold
<ul><li><a href="/index.php/USACO/guess">Fixture(guess)</a></li></ul></li></ul></body></html>'''
        self.spec = {'source_family':qoj.ARCHIVE_FAMILY, 'source_path':'inputs/original.html',
            'file':'index.php/USACO%3aguess/index.html','review_note':'Original full source, credits, license, native index/edition and unchanged code/dialog reviewed.',
            'judge_context':self.context,'problem_id':self.problem['id'],'contest_id':self.contest['id'],
            'issues':['Draft completeness review.']}
        self.pin_repository()
        _,_,context = archive.native_range(self.original.encode(),'guess','Fixture','2006')
        self.spec['archive_review'] = {'version':1,'source_sha256':self.spec['source_sha256'],
            'task_mode':'interactive','native_range_DOM_sha256':context['native_range_DOM_sha256'],
            'preformatted_text_sha256':context['preformatted_text_sha256'],
            'review_note':'Every original raw text sibling, code line and sample dialog retained.'}

    def pin_repository(self):
        files = {archive.INDEX_FILE:self.index.encode(),self.spec['file']:self.original.encode()}
        entries = [{'path':p,'mode':'100644','type':'blob','sha':archive.git_blob(body)} for p,body in files.items()]
        directories = {''}
        for name in files:
            parent = posixpath.dirname(name)
            while parent:
                directories.add(parent); parent = posixpath.dirname(parent)
        root = None
        for directory in sorted(directories,key=lambda d:len(d.split('/')) if d else 0,reverse=True):
            members = [e for e in entries if posixpath.dirname(e['path'])==directory]
            members.sort(key=lambda e:(posixpath.basename(e['path'])+('/' if e['type']=='tree' else '')).encode())
            raw = b''.join(e['mode'].lstrip('0').encode()+b' '+posixpath.basename(e['path']).encode()+b'\0'+bytes.fromhex(e['sha']) for e in members)
            fingerprint = hashlib.sha1(b'tree '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
            if directory:
                entries.append({'path':directory,'mode':'040000','type':'tree','sha':fingerprint})
            else:
                root = fingerprint
        revision = '1'*40
        commit = {'sha':revision,'html_url':archive.REPOSITORY+'/commit/'+revision,'commit':{'tree':{'sha':root}}}
        tree = {'sha':root,'truncated':False,'tree':entries}
        directory = self.output/'inputs/repository'; directory.mkdir(exist_ok=True)
        bodies = {'commit.json':json.dumps(commit).encode(),'tree.json':json.dumps(tree).encode(),'index.html':self.index.encode()}
        for name,body in bodies.items():
            (directory/name).write_bytes(body)
        repo = {'url':archive.REPOSITORY,'revision':revision,'snapshot_path':'inputs/repository',
            **{name+'_sha256':qoj.digest(body) for name,body in bodies.items()}}
        self.spec.update(repository=repo,source_sha256=qoj.digest(self.original),
            url='https://raw.githubusercontent.com/nocow-cn/nocow-cn.github.io/'+revision+'/index.php/USACO%253aguess/index.html')
        (self.output/'inputs/original.html').write_bytes(self.original.encode())

    def selected(self):
        return qoj.statement(self.output,self.spec,self.problem,self.contest,self.contests,self.problems)

    def test_complete_original_raw_siblings_dialog_and_credit_survive(self):
        selected = self.selected()
        parsed = BeautifulSoup(selected['markdown'],'html5lib')
        self.assertIn('JAVA USERS ----------------------',parsed.get_text())
        self.assertIn('10 <= N <= 1,000,000',parsed.get_text())
        self.assertEqual(parsed.select('pre')[1].get_text(),'\n1\t2\n\n3')
        self.assertIn('Fixture [Traditional, 2006]',parsed.get_text())
        self.assertNotIn('Navigation only.',parsed.get_text())
        self.assertEqual(selected['binding']['native_problem_id'],'guess')
        self.assertEqual(selected['binding']['canonical_judge_problem_id'],'123')
        self.assertEqual(selected['binding']['native_index']['lineup'][0]['problem_id'],self.problem['id'])
        self.assertTrue(selected['binding']['native_revision_last_editor_is_not_original_authorship'])
        self.assertIn('GNU Free Documentation License 1.2',selected['binding']['native_license_text'])

    def test_same_title_cannot_rebind_a_different_native_judge_id(self):
        body=(self.output/'inputs/source.html').read_text().replace('#123. Fixture','#124. Fixture')
        (self.output/'inputs/source.html').write_text(body)
        self.spec['judge_context']['source_sha256']=qoj.digest(body)
        with self.assertRaisesRegex(ValueError,'visible heading'):
            self.selected()

    def test_full_native_index_task_title_and_code_must_match(self):
        self.index=self.index.replace('Fixture(guess)','Other(guess)'); self.pin_repository()
        with self.assertRaisesRegex(ValueError,'complete catalog lineup'):
            self.selected()

    def test_native_calendar_cannot_be_relabelled(self):
        self.index=self.index.replace('October(Qualification)','November'); self.pin_repository()
        with self.assertRaisesRegex(ValueError,'year, month or division'):
            self.selected()

    def test_complete_tree_is_rebuilt_after_metadata_hash_update(self):
        p=self.output/'inputs/repository/tree.json'; tree=json.loads(p.read_text())
        tree['tree']=[e for e in tree['tree'] if e['path']!=self.spec['file']]
        body=json.dumps(tree).encode(); p.write_bytes(body)
        self.spec['repository']['tree.json_sha256']=qoj.digest(body)
        with self.assertRaisesRegex(ValueError,'committed Git tree objects'):
            self.selected()

    def test_review_catches_lost_raw_text_even_after_new_source_and_git_pins(self):
        self.original=self.original.replace('JAVA USERS ----------------------','')
        self.pin_repository(); self.spec['archive_review']['source_sha256']=self.spec['source_sha256']
        with self.assertRaisesRegex(ValueError,'range, code/dialog whitespace'):
            self.selected()

    def test_original_native_license_context_is_required(self):
        self.original=self.original.replace('GNU Free Documentation License 1.2','Unknown license')
        self.pin_repository()
        with self.assertRaisesRegex(ValueError,'revision credit and license'):
            self.selected()

    def test_browser_import_preserves_original_and_rejects_rehashed_markdown_edit(self):
        from playwright.sync_api import sync_playwright
        from corpus.sources.import_qoj_corpus_statements import import_task

        with sync_playwright() as runtime,runtime.chromium.launch(headless=True) as browser:
            result=import_task(self.output,browser,self.spec,self.contests,self.problems)
        self.assertEqual(result['geometry']['uninterrupted_PDF_pages'],1)
        prefix=self.output/'inputs/judge-statements'/self.problem['id']/'statement'
        review=json.loads(prefix.with_suffix('.json').read_text())
        self.assertEqual(review['source_family'],qoj.ARCHIVE_FAMILY)
        changed=prefix.with_suffix('.md').read_text().replace('JAVA USERS ----------------------','')
        prefix.with_suffix('.md').write_text(changed); review['md_sha256']=qoj.digest(changed)
        with self.assertRaisesRegex(ValueError,'native HTML, TeX or sample whitespace'):
            qoj.validate_review(self.output,prefix,review,self.problem,self.contests,self.problems)


if __name__=='__main__':
    unittest.main()
