"""Native archive editorial identity, original numbering and literal PDF code."""
import copy
import hashlib
import json
from pathlib import Path
import posixpath
import tempfile
import unittest

from bs4 import BeautifulSoup
import fitz

from corpus.sources import archived_usaco_editorials as archive
from corpus.sources.classic_bzoj_corpus_statements import git_blob,digest


class ArchivedUsacoEditorials(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.output=Path(self.temp.name);self.directory=self.output/'inputs/repository';self.directory.mkdir(parents=True)
        self.problems={key:{'id':key,'title':title,'link':{'qoj':'https://qoj.ac/problem/'+str(100+i)}}
            for i,(key,title) in enumerate([('dollars','Dollar Dayz'),('prom','The Cow Prom'),('grove','The Grove')])}
        self.problem=self.problems['prom']
        self.contest={'id':'contest','title':'USACO 2006 January Contest (Silver)','year':'2006',
            'contestLabel':'January','category':['Olympiad','USA Computing Olympiad (USACO)','Silver Division'],
            'link':{'qoj':'https://qoj.ac/contest/456'},
            'problems':[{'index':chr(65+i),'problemId':key} for i,key in enumerate(self.problems)]}
        self.contests={'contest':self.contest};self.memberships=[{'contest_id':'contest','index':'B'}]
        self.original='''<html><head><title>JAN06 prom analysis</title></head><body bgcolor="#FFFFFF">
<center><img src="prom_files/cow1.jpg" width="742" height="118"></center>
<h2>January 2006 Problem 'prom' Analysis</h2><h4>by Bruce Merry</h4>
Raw prose is kept even without a paragraph wrapper. O(N<sup>2</sup>).
<p>The native guide and complete original implementation follow.</p>
<pre>\n\nint main() {\n\tint n = 3;\n\n\treturn n;\n}\n</pre></body></html>'''
        self.packet='''<html><body>JAN06 SILVER Division<pre>SILVER PROBLEMS
Three problems numbered 6 through 8
Problem 6: The Cow Prom [Traditional, 2006]
PROBLEM NAME: prom
INPUT FORMAT: Read cows.
OUTPUT FORMAT: Print groups.
SAMPLE INPUT: 1
SAMPLE OUTPUT: 0
Problem 7: Dollar Dayz [Traditional, 2006]
PROBLEM NAME: ddayz
INPUT FORMAT: Read dollars.
OUTPUT FORMAT: Print ways.
SAMPLE INPUT: 1
SAMPLE OUTPUT: 1
Problem 8: The Grove [Traditional, 2006]
PROBLEM NAME: grove
INPUT FORMAT: Read pasture.
OUTPUT FORMAT: Print distance.
SAMPLE INPUT: 1
SAMPLE OUTPUT: 4
</pre></body></html>'''
        self.source={'binding_format':archive.FORMAT,'role':'editorial','kind':None,'language':'en',
            'problem_id':'prom','contest_id':'contest','judge_url':self.problem['link']['qoj'],
            'file':'usaco/JAN06/analysis/prom.htm','packet':{'file':'usaco/JAN06/prob/silver.htm'},
            'title_alias_receipts':[],'review_note':'Complete original packet/code/edition/author/prose/code review.'}
        self.pin()
        self.review_content()

    def pin(self):
        files={self.source['file']:self.original.encode(),self.source['packet']['file']:self.packet.encode()}
        specs=[self.source,self.source['packet']]
        if self.source.get('calendar_context'):
            files[self.source['calendar_context']['file']]=self.calendar_original.encode()
            specs.append(self.source['calendar_context'])
        for spec in specs:
            body=files[spec['file']];spec.update(source_sha256=digest(body),git_blob_sha1=git_blob(body))
        entries=[{'path':name,'mode':'100644','type':'blob','sha':git_blob(body)} for name,body in files.items()]
        directories={''}
        for name in files:
            parent=posixpath.dirname(name)
            while parent:directories.add(parent);parent=posixpath.dirname(parent)
        root=None
        for directory in sorted(directories,key=lambda p:len(p.split('/')) if p else 0,reverse=True):
            members=sorted([e for e in entries if posixpath.dirname(e['path'])==directory],
                key=lambda e:(posixpath.basename(e['path'])+('/' if e['type']=='tree' else '')).encode())
            body=b''.join(e['mode'].lstrip('0').encode()+b' '+posixpath.basename(e['path']).encode()+b'\0'+bytes.fromhex(e['sha']) for e in members)
            fingerprint=hashlib.sha1(b'tree '+str(len(body)).encode()+b'\0'+body).hexdigest()
            if directory:entries.append({'path':directory,'mode':'040000','type':'tree','sha':fingerprint})
            else:root=fingerprint
        revision='2'*40
        commit={'sha':revision,'html_url':archive.REPOSITORY+'/commit/'+revision,'commit':{'tree':{'sha':root}}}
        tree={'sha':root,'truncated':False,'tree':entries}
        metadata={'commit.json':json.dumps(commit).encode(),'tree.json':json.dumps(tree).encode()}
        for name,body in {**files,**metadata}.items():
            p=self.directory/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(body)
        self.source['repository']={'url':archive.REPOSITORY,'revision':revision,'snapshot_path':'inputs/repository',
            **{name+'_sha256':digest(body) for name,body in metadata.items()}}

    def review_content(self):
        _,context=archive.native_article(self.original.encode(),'2006','January','prom')
        self.source['content_review']={'version':1,'source_sha256':digest(self.original),**context,
            'review_note':'Every raw body sibling, literal original code and native header-image context reviewed.'}

    def selected(self):
        return archive.selected(self.output,self.source,self.problem,self.memberships,self.contests,self.problems)

    def test_native_number_and_catalog_index_are_distinct(self):
        selected=self.selected();publication=selected['source']['publication_binding']
        first=publication['native_complete_lineup'][0]
        self.assertEqual((first['native_number'],first['catalog_index'],first['problem_id']),(6,'B','prom'))
        self.assertEqual(selected['source']['locator']['native_problem_number'],6)
        self.assertIsNone(selected['source']['editorial_kind'])
        self.assertIn('by Bruce Merry',selected['markdown'])

    def test_raw_prose_code_blank_lines_and_header_reference_survive(self):
        selected=self.selected();native=BeautifulSoup(selected['markdown'],'html5lib')
        self.assertIn('Raw prose is kept',native.get_text())
        self.assertEqual(native.pre.get_text(),'\nint main() {\n\tint n = 3;\n\n\treturn n;\n}\n')
        header=selected['source']['source_context']['excluded_native_header_images'][0]
        self.assertEqual(header['attributes']['src'],'prom_files/cow1.jpg')
        self.assertFalse(header['native_image_bytes_retained'])
        self.assertFalse(native.select('img'))

    def test_same_edition_cannot_assign_guide_to_neighbor_by_position(self):
        self.source.update(problem_id='dollars',judge_url=self.problems['dollars']['link']['qoj'])
        with self.assertRaisesRegex(ValueError,'different catalog UUID'):
            archive.selected(self.output,self.source,self.problems['dollars'],[{'contest_id':'contest','index':'A'}],self.contests,self.problems)

    def test_native_analysis_code_and_date_must_match_packet(self):
        self.original=self.original.replace("Problem 'prom'","Problem 'ddayz'");self.pin()
        with self.assertRaisesRegex(ValueError,'different date, code or source role'):
            self.selected()

    def test_complete_git_tree_rebuilt_after_rehashed_metadata(self):
        p=self.directory/'tree.json';tree=json.loads(p.read_text())
        tree['tree']=[e for e in tree['tree'] if e['path']!=self.source['file']]
        body=json.dumps(tree).encode();p.write_bytes(body);self.source['repository']['tree.json_sha256']=digest(body)
        with self.assertRaisesRegex(ValueError,'committed Git tree objects'):
            self.selected()

    def test_complete_native_packet_cannot_lose_another_task(self):
        self.packet=self.packet[:self.packet.index('Problem 8:')]+'</pre></body></html>';self.pin()
        with self.assertRaisesRegex(ValueError,'complete original numbered division lineup'):
            self.selected()

    def test_saved_undated_packet_needs_pinned_dated_sibling(self):
        self.packet=self.packet.replace('JAN06 SILVER Division','SILVER Division');self.pin()
        with self.assertRaisesRegex(ValueError,'pinned dated sibling release context'):
            self.selected()
        self.calendar_original='<html><body><div id="Contest">Elite January, 2006: 02h 10m</div></body></html>'
        self.source['calendar_context']={'file':'usaco/JAN06/prob/gold-en.htm','review_note':'Same native release, visible January 2006 date.'}
        self.pin()
        binding=self.selected()['source']['publication_binding']['native_calendar_binding']
        self.assertEqual(binding['mode'],'same-native-release-dated-sibling')

    def test_saved_packet_cannot_borrow_a_different_year(self):
        self.packet=self.packet.replace('JAN06 SILVER Division','SILVER Division')
        self.calendar_original='<html><body><div id="Contest">Elite January, 2007: 02h</div></body></html>'
        self.source['calendar_context']={'file':'usaco/JAN06/prob/gold-en.htm','review_note':'Native release date must actually match.'}
        self.pin()
        with self.assertRaisesRegex(ValueError,'sibling publication calendar differs'):
            self.selected()

    def test_raw_prose_loss_rejected_after_new_git_and_source_pins(self):
        self.original=self.original.replace('Raw prose is kept even without a paragraph wrapper.','')
        self.pin();self.source['content_review']['source_sha256']=self.source['source_sha256']
        with self.assertRaisesRegex(ValueError,'raw prose, code or excluded header context'):
            self.selected()

    def test_selected_figure_is_not_silently_omitted_as_header(self):
        self.original=self.original.replace('<p>The native guide','<img src="diagram.png"><p>The native guide');self.pin()
        with self.assertRaisesRegex(ValueError,'figure, active content'):
            self.selected()

    def test_unreviewed_header_image_cannot_be_ignored(self):
        self.original=self.original.replace('prom_files/cow1.jpg','prom_files/diagram.jpg');self.pin()
        with self.assertRaisesRegex(ValueError,'outside-body source-context review'):
            self.selected()

    def test_mirror_host_does_not_establish_official_classification(self):
        self.source['kind']='official'
        with self.assertRaisesRegex(ValueError,'explicitly unknown publication classification'):
            self.selected()

    def test_new_author_credit_requires_new_content_review(self):
        self.original=self.original.replace('by Bruce Merry','by Another Author');self.pin()
        self.source['content_review']['source_sha256']=self.source['source_sha256']
        with self.assertRaisesRegex(ValueError,'author, raw prose'):
            self.selected()

    def test_browser_pdf_code_grid_and_rehashed_whitespace_tamper(self):
        from playwright.sync_api import sync_playwright
        from corpus.sources.qoj_corpus_statements import verify_pdf

        selection=self.selected()
        with sync_playwright() as runtime,runtime.chromium.launch(headless=True) as browser:
            result=archive.import_editorial(self.output,self.directory,self.source,self.problem,
                self.memberships,self.contests,self.problems,browser)
        self.assertTrue(result['native_PDF_code_rows_columns_and_blank_line_spacing_exact'])
        prefix=self.output/'inputs/repository-editorials/prom/editorial'
        review=json.loads(prefix.with_suffix('.json').read_text())
        checked=archive.validate_review(self.output,self.source,self.problem,self.memberships,self.contests,self.problems)
        self.assertEqual(checked['source']['native_author_credit'],'by Bruce Merry')
        with fitz.open(prefix.with_suffix('.pdf')) as document:
            page=document[0]
            spans=[span for block in page.get_text('dict')['blocks'] for line in block.get('lines',[]) for span in line['spans'] if 'Mono' in span['font']]
            box=fitz.Rect(spans[0]['bbox'])
            for span in spans[1:]:box|=fitz.Rect(span['bbox'])
            first=spans[0]['origin'];page.add_redact_annot(box+(-.1,-.1,.1,.1));page.apply_redactions()
            code=BeautifulSoup(selection['markdown'],'html5lib').pre.get_text().expandtabs(8)
            first_row=next(i for i,line in enumerate(code.splitlines()) if line.strip())
            for row,line in enumerate(code.splitlines()):
                if line.strip():page.insert_text((first[0],first[1]+13.5*(row-first_row)+(.75 if row>=4 else 0)),line,fontname='cour',fontsize=10)
            verify_pdf(document,selection)
            self.assertTrue(archive.verify_code_grid(document,selection)['native_PDF_code_rows_columns_and_blank_line_spacing_exact'])
        with fitz.open(prefix.with_suffix('.pdf')) as document:
            page=document[0]
            spans=[span for block in page.get_text('dict')['blocks'] for line in block.get('lines',[]) for span in line['spans'] if 'Mono' in span['font']]
            self.assertTrue(spans)
            box=fitz.Rect(spans[0]['bbox'])
            for span in spans[1:]:box|=fitz.Rect(span['bbox'])
            first=spans[0]['origin'];page.add_redact_annot(box+(-.1,-.1,.1,.1));page.apply_redactions()
            code=BeautifulSoup(selection['markdown'],'html5lib').pre.get_text().expandtabs(8)
            collapsed='\n'.join(line for line in code.splitlines() if line.strip())
            page.insert_text(first,collapsed,fontname='cour',fontsize=10,lineheight=1.35)
            verify_pdf(document,selection)  # A text-only comparison cannot see the lost blank line.
            with self.assertRaisesRegex(ValueError,'spaces, rows or blank-line spacing'):
                archive.verify_code_grid(document,selection)
        changed=prefix.with_suffix('.md').read_text().replace('Raw prose is kept','Prose was rewritten')
        prefix.with_suffix('.md').write_text(changed);review['md_sha256']=digest(changed)
        prefix.with_suffix('.json').write_text(json.dumps(review))
        with self.assertRaisesRegex(ValueError,'complete native raw prose/code/attribution'):
            archive.validate_review(self.output,self.source,self.problem,self.memberships,self.contests,self.problems)


if __name__=='__main__':
    unittest.main()
