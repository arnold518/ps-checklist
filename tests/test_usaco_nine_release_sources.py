"""Native release identities, original markup, required files and retained PDF imports."""
import copy
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup,NavigableString
from playwright.sync_api import sync_playwright,Page

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.export_problem_corpus import read_json,catalog_records,write_file
from scripts.classic_bzoj_corpus_statements import digest,signature
from scripts.qoj_corpus_statements import statement
from scripts.archived_usaco_editorials import selected,native_article,packet_calendar
from scripts.native_corpus_literals import profile,validate_structure,EMPTY
from scripts.usaco_release_zip import RELEASES,archive_contents,publication,release,analysis_file
from scripts.native_cgame_data import UNRESOLVED_ISSUE


class NineNativeReleases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work=ROOT/'storage/output/problem-corpus/inputs/usaco-nine-native-releases'
        cls.output=ROOT/read_json(cls.work/'draft-preparation.json')['output']
        cls.research=ROOT/'storage/output/problem-corpus/inputs/usaco-following-native-release-inventory'
        cls.contests,cls.problems,cls.memberships=catalog_records(read_json(cls.output/'inputs/catalog.json'),set())
        cls.statements=read_json(cls.work/'statement-bindings.json')
        cls.editorials=read_json(cls.work/'draft-bindings.json')
        cls.identities=read_json(cls.research/'native-source-binding-review-v1.json')['bindings']

    def spec(self,code,role='statement',namespace=None):
        choices=self.statements if role=='statement' else self.editorials
        for spec in choices:
            cfg=release(spec)
            if namespace is not None and cfg.get('literal_profile_namespace')!=namespace:continue
            native=next(m for m in spec['identity_context']['members'] if m['problem_id']==spec['problem_id'])
            if native['problem_name']==code:return spec
        raise AssertionError((code,role,namespace))

    def selection(self,spec,role='statement',output=None):
        output=output or self.output;pid=spec['problem_id']
        if role=='statement':return statement(output,spec,self.problems[pid],self.contests[spec['contest_id']],self.contests,self.problems)
        return selected(output,spec,self.problems[pid],self.memberships[pid],self.contests,self.problems)

    def files(self,spec):return archive_contents((self.output/spec['archive']['path']).read_bytes())

    def test_all_nine_pinned_archives_and_exact_complete_task_sets(self):
        rows=read_json(self.research/'retained-archives-v1.json')['results']
        self.assertEqual(len(rows),9)
        for row in rows:
            body=(self.research/row['name']).read_bytes();cfg=RELEASES[row['canonical_url']]
            self.assertEqual(digest(body),row['sha256']);self.assertEqual(cfg['entries'],len(row['members']))
            self.assertEqual(set(archive_contents(body)),{m['name'] for m in row['members'] if not m['name'].endswith('/')})
        self.assertEqual(len(self.statements),87);self.assertEqual(len(self.editorials),75)

    def test_all_original_statement_units_and_prefixes_are_preserved(self):
        for spec in self.statements:
            with self.subTest(problem=spec['problem_id']):
                selection=self.selection(spec);cfg=release(spec)
                doc=BeautifulSoup(self.files(spec)[spec['file']],'html5lib')
                pre=next(p for p in doc.select('pre') if 'PROBLEM NAME:' in p.get_text())
                members=selection['binding']['native_complete_lineup']
                member=next(m for m in members if m['problem_id']==spec['problem_id'])
                prefix=pre.get_text()[:min(m['text_start'] for m in members)]
                text=prefix+pre.get_text()[member['text_start']:member['text_end']]
                self.assertEqual(BeautifulSoup(selection['markdown'],'html5lib').pre.get_text(),text)
                identity=next(m for b in self.identities if b['contest_id']==spec['contest_id'] for m in b['members'] if m['problem_id']==spec['problem_id'])
                self.assertEqual(member['native_unit_text_sha256'],identity['native_unit_text_sha256'])

    def test_explicit_identity_rejects_wrong_UUID(self):
        spec=copy.deepcopy(self.statements[0]);other=self.statements[1]
        spec['problem_id']=other['problem_id']
        with self.assertRaises(ValueError):
            statement(self.output,spec,self.problems[self.statements[0]['problem_id']],self.contests[spec['contest_id']],self.contests,self.problems)

    def test_all_75_complete_analysis_profiles_and_credits(self):
        for spec in self.editorials:
            with self.subTest(problem=spec['problem_id']):
                selection=self.selection(spec,'editorial');root=BeautifulSoup(selection['markdown'],'html5lib')
                self.assertEqual(len(root.select('h4')),1)
                self.assertTrue(root.h4.get_text(' ',strip=True).startswith('by '))
                validate_structure(root.select_one('.qoj-native-source'),selection['native_literal_profile'])
                self.assertEqual(selection['binding']['source_sha256'],spec['source_sha256'])

    def test_all_twelve_damaged_analyses_are_explicitly_rejected(self):
        held=read_json(self.work/'editorial-source-quality-holds-v1.json')['candidates']
        self.assertEqual(len(held),12)
        for row in held:
            spec=copy.deepcopy(next(s for s in self.statements if s['problem_id']==row['problem_id']))
            cfg=release(spec);member=next(m for m in spec['identity_context']['members'] if m['problem_id']==spec['problem_id'])
            division=next(d for d,parts in cfg['packets'].items() if member['problem_name'] in parts[2])
            path=analysis_file(cfg,division,member['problem_name'])
            spec.update(binding_format='usaco-release-zip-v1',role='editorial',kind=None,language='en',
                judge_url=self.problems[spec['problem_id']]['link']['qoj'],file=path,
                source_path=spec['source_path'].split('/native/',1)[0]+'/native/'+path,
                source_sha256=digest(self.files(spec)[path]))
            with self.subTest(code=member['problem_name']),self.assertRaisesRegex(ValueError,'damaged native analysis'):
                self.selection(spec,'editorial')

    def test_historical_SILVER_widget_does_not_assign_division(self):
        for division in ('bronze','gold','silver'):
            spec=next(s for s in self.statements if release(s)['literal_profile_namespace']=='jan08'
                and division in self.contests[s['contest_id']]['category'][-1].lower())
            selection=self.selection(spec)
            self.assertIn(division.upper()+' PROBLEMS',selection['visible_text'])
            self.assertEqual(release(spec)['statement_header_suffix'],'SILVER Division ANALYSIS MODE')
        with self.assertRaises(ValueError):profile('tower','09open')
        self.assertEqual(profile('tower','jan08')['inline_subscripts'],[])

    def test_extra_outside_PRE_cannot_hide_unreviewed_prose(self):
        spec=self.spec('costume');files=dict(self.files(spec));soup=BeautifulSoup(files[spec['file']],'html5lib')
        self.assertEqual(soup.pre.get_text(),'');soup.pre.string='Unreviewed text'
        files[spec['file']]=str(soup).encode()
        with self.assertRaisesRegex(ValueError,'empty outside PRE'):
            publication(self.output,spec,self.contests[spec['contest_id']],self.problems,files)

    def test_prefix_and_CENTER_wrappers_cannot_be_dropped(self):
        for code,change in [('rollers','wrapper'),('perfect','prefix')]:
            spec=self.spec(code);files=dict(self.files(spec));soup=BeautifulSoup(files[spec['file']],'html5lib')
            pre=next(p for p in soup.select('pre') if 'PROBLEM NAME:' in p.get_text())
            if change=='wrapper':pre.center.unwrap()
            else:pre.insert(0,NavigableString('Extra prefix text\n'))
            files[spec['file']]=str(soup).encode()
            with self.subTest(code=code),self.assertRaises(ValueError):
                publication(self.output,spec,self.contests[spec['contest_id']],self.problems,files)

    def test_blank_PRE_italic_pseudocode_and_list_markers_have_exact_profiles(self):
        for code,namespace in [('timecards','09open'),('bales','jan08'),('tcave','09open'),('coggle','09feb')]:
            spec=self.spec(code,'editorial',namespace);cfg=release(spec)
            article,_=native_article(self.files(spec)[spec['file']],cfg['year'],cfg['label'],code,
                literal_profile=profile(code,namespace))
            expected=profile(code,namespace)
            if code in ('timecards','bales'):
                self.assertEqual([ord(c) for c in expected['blank_pre_blocks'][0]['text']],[10])
                article.select('pre')[1].string=''
            elif code=='tcave':article.pre.i.unwrap()
            else:article.ul['style']='list-style:none'
            with self.subTest(code=code),self.assertRaises(ValueError):validate_structure(article,expected)

    def test_output_only_mode_and_unrecovered_download_cannot_be_marked_complete(self):
        for role in ('statement','editorial'):
            selection=self.selection(self.spec('cgame',role),role)
            self.assertEqual(selection['binding']['task_mode'],'output-only')
            self.assertFalse(selection['binding']['attachments'][0]['original_required_download_recovered'])
        spec=copy.deepcopy(self.spec('cgame'));self.assertIn(UNRESOLVED_ISSUE,spec['issues']);spec['issues']=[]
        with self.assertRaisesRegex(ValueError,'statement completeness issue'):self.selection(spec)

    def test_required_local_file_links_and_native_presentation_survive(self):
        for code,filename in [('coggle','dict.txt'),('cgame','08feb.zip')]:
            selection=self.selection(self.spec(code));soup=BeautifulSoup(selection['markdown'],'html5lib')
            links=soup.select('a[download]');self.assertEqual(len(links),1)
            self.assertEqual(links[0]['download'],filename);self.assertNotIn('style',links[0].attrs)
            self.assertIn(links[0]['href'],selection['attachment_bytes'])

    def test_unresolved_statement_issue_survives_import_receipt_reload(self):
        from scripts.qoj_corpus_statements import validate_review
        spec=self.spec('cgame');pid=spec['problem_id']
        prefix=self.output/'inputs/judge-statements'/pid/'statement'
        receipt=read_json(prefix.with_suffix('.json'))
        self.assertIn(UNRESOLVED_ISSUE,receipt['issues'])
        proof=validate_review(self.output,prefix,receipt,self.problems[pid],self.contests,self.problems)
        self.assertTrue(proof['original_required_download_recovered'] is False)
        cleared=copy.deepcopy(receipt);cleared['issues']=[]
        with self.assertRaisesRegex(ValueError,'statement completeness issue'):
            validate_review(self.output,prefix,cleared,self.problems[pid],self.contests,self.problems)

    def test_four_native_figure_PREs_match_the_already_printed_probes(self):
        for row in read_json(self.work/'native-figure-probes-v1/report.json')['completed']:
            selection=self.selection(next(s for s in self.statements if s['problem_id']==row['problem_id']))
            before=BeautifulSoup((self.work/'native-figure-probes-v1'/(row['problem_id']+'.md')).read_text(),'html5lib').pre
            self.assertEqual(signature(before),signature(BeautifulSoup(selection['markdown'],'html5lib').pre))

    def test_retained_statement_PDF_is_adopted_without_reprinting(self):
        from scripts.import_qoj_corpus_statements import import_task
        spec=self.spec('perfect');pid=spec['problem_id']
        original=(self.work/'native-figure-probes-v1'/(pid+'.pdf')).read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)
            paths=[spec['archive']['path'],spec['source_path'],*[spec['identity_context'][key]['path'] for key in ('index','parent','source')]]
            for relative in paths:
                write_file(output/relative,(self.output/relative).read_bytes())
                sidecar=Path(relative).with_suffix('.json')
                if (self.output/sidecar).exists():write_file(output/sidecar,(self.output/sidecar).read_bytes())
            with sync_playwright() as runtime,runtime.chromium.launch(headless=True) as browser,patch.object(Page,'pdf',side_effect=AssertionError('Successful source PDF must not be reprinted')):
                result=import_task(output,browser,spec,self.contests,self.problems,retained_pdf=original)
            self.assertEqual(result['pdf_sha256'],digest(original))
            receipt=read_json(output/'inputs/judge-statements'/pid/'statement.json')
            self.assertTrue(receipt['visual_review']['retained_PDF_bytes_independently_verified_without_reprinting'])

    def test_old_release_profiles_and_calendar_evidence_remain_unchanged(self):
        spec=importlib.util.spec_from_file_location('previous_native_releases',self.work/'before/scripts/usaco_release_zip.py')
        previous=importlib.util.module_from_spec(spec);spec.loader.exec_module(previous)
        self.assertEqual(len(previous.RELEASES),4)
        for url,cfg in previous.RELEASES.items():self.assertEqual(RELEASES[url],cfg)
        self.assertEqual(set(profile('toy')),set(EMPTY))
        soup=BeautifulSoup('<html><body>Contest: OPEN06 ANALYSIS MODE</body></html>','html5lib')
        self.assertEqual(packet_calendar(soup,'2006','US Open')['native_tokens'],['OPEN06'])


if __name__=='__main__':unittest.main()
