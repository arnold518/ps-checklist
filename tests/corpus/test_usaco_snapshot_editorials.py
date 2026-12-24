"""Regress original-capture identity, complete native bindings and literal preservation."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from bs4 import BeautifulSoup

from corpus.recorded import recorded_path
from corpus.export_problem_corpus import read_json,catalog_records,write_file
from corpus.sources.classic_bzoj_corpus_statements import digest
from corpus.sources.usaco_snapshot_editorials import (FORMAT,PROFILES,HEADER_SHA,literal_variant,
    original_url,replay_identity,selected)

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'outputs/problem-corpus/inputs/usaco-damaged-analysis-source-recovery'
OUTPUT=recorded_path(read_json(WORK/'draft-preparation.json')['output'])

class OriginalSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contests,cls.problems,cls.memberships=catalog_records(read_json(OUTPUT/'inputs/catalog.json'),set())
        cls.sources={s['problem_id']:s for s in read_json(WORK/'draft-bindings.json')}
        cls.by_code={PROFILES[pid]['code']:source for pid,source in cls.sources.items()}

    def selection(self,source=None,*,output=OUTPUT,contests=None,problems=None,memberships=None):
        source=source or self.by_code['shuttle'];pid=source['problem_id']
        return selected(output,source,(problems or self.problems)[pid],
            (memberships or self.memberships)[pid],contests or self.contests,problems or self.problems)

    def test_all_twelve_bind_full_native_publication_and_exact_primary_capture(self):
        self.assertEqual(len(self.sources),12)
        for pid,source in self.sources.items():
            with self.subTest(code=PROFILES[pid]['code']):
                value=self.selection(source)
                self.assertEqual(digest(value['body']),PROFILES[pid]['source_sha256'])
                self.assertEqual(value['body'],(OUTPUT/source['snapshot']['path']).read_bytes())
                self.assertEqual(value['markdown'],(WORK/'renderings-v1'/(pid+'.md')).read_text())
                self.assertEqual({r['problem_id'] for r in value['binding']['native_complete_lineup']},
                    {m['problemId'] for m in self.contests[source['contest_id']]['problems']})
                self.assertEqual(value['source']['editorial_kind'],None)

    def test_original_and_explicit_literal_versions_remain_separately_identified(self):
        for pid,source in self.sources.items():
            profile=PROFILES[pid];body=(OUTPUT/source['snapshot']['path']).read_bytes()
            version=literal_variant(body,profile,source['literal_markup_review'])
            self.assertEqual(version,(OUTPUT/source['retained_literal_variant']['path']).read_bytes())
            self.assertEqual(body==version,not bool(profile['edits']))
            for edit in profile['edits']:
                self.assertEqual(edit['after'].replace('&lt;','<'),edit['before'])

    def test_returned_provenance_cannot_mutate_the_authoritative_source_profile(self):
        source=self.by_code['shuttle'];pid=source['problem_id'];before=copy.deepcopy(PROFILES[pid])
        value=self.selection(source)
        value['source']['source_context']['explicit_literal_markup_source_version']['reviewed_edits'][0]['before']='changed'
        self.assertEqual(PROFILES[pid],before)
        self.assertEqual(digest(self.selection(source)['body']),before['source_sha256'])

    def test_cpp_template_and_header_tokens_survive_as_literal_characters(self):
        for code,expected in [('shuttle','vector<group>'),('ratf','#include <iostream>'),
                ('wordpow','#include <cstdio>'),('danger','#include <iostream>'),
                ('costume','// from <algorithm> include')]:
            with self.subTest(code=code):
                value=self.selection(self.by_code[code]);tree=BeautifulSoup(value['markdown'],'html5lib')
                self.assertIn(expected,tree.get_text())
                self.assertFalse(tree.select('group,iostream,cstdio,cctype,algorithm'))

    def test_original_math_operators_and_mismatched_brace_are_not_corrected(self):
        values={code:BeautifulSoup(self.selection(self.by_code[code])['markdown'],'html5lib').get_text()
            for code in ('tower','acquire','milkprod')}
        self.assertIn('j1<j2, activate_j1>activate_j2',values['tower'])
        self.assertIn('min(l[i]*w[j] + best[j] | 1<=j<i}',values['acquire'])
        self.assertIn('i<j and i.end <= j.start',values['milkprod'])

    def test_role_kind_language_judge_and_membership_changes_are_rejected(self):
        for field,value in [('role','statement'),('kind','official'),('language','zh'),
                ('judge_url','https://qoj.ac/problem/1'),('contest_id','wrong'),('binding_format','other')]:
            with self.subTest(field=field):
                source=copy.deepcopy(self.by_code['shuttle']);source[field]=value
                with self.assertRaises(ValueError):self.selection(source)

    def test_capture_timestamp_or_another_task_body_cannot_replace_source(self):
        for field,value in [('timestamp','20100716102612'),('url','https://example.com/source'),
                ('original_url',self.by_code['ski']['snapshot']['original_url']),
                ('sha256',self.by_code['ski']['snapshot']['sha256'])]:
            source=copy.deepcopy(self.by_code['shuttle']);source['snapshot'][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):self.selection(source)

    def test_capture_and_variant_paths_stay_inside_retained_inputs(self):
        for family in ('snapshot','retained_literal_variant','header_resource'):
            source=copy.deepcopy(self.by_code['shuttle']);source[family]['path']='../outside.html'
            with self.subTest(family=family),self.assertRaises(ValueError):self.selection(source)

    def test_literal_edit_cannot_invent_words_or_reorder_original_code(self):
        source=self.by_code['shuttle'];profile=PROFILES[source['problem_id']]
        body=(OUTPUT/source['snapshot']['path']).read_bytes()
        for transform in ('invent','offset','omit'):
            review=copy.deepcopy(source['literal_markup_review'])
            if transform=='invent':review['edits'][0]['after']+=' invented'
            elif transform=='offset':review['edits'][0]['original_byte_offset']+=1
            else:review['edits']=[]
            with self.subTest(transform=transform),self.assertRaises(ValueError):literal_variant(body,profile,review)

    def test_full_body_context_including_authors_and_list_shapes_is_pinned(self):
        for field in ('native_headings','preformatted_text_sha256','native_literal_profile','native_prefix_DOM_sha256'):
            source=copy.deepcopy(self.by_code['mud']);source['content_review'][field]=None
            with self.subTest(field=field),self.assertRaises(ValueError):self.selection(source)

    def test_publication_header_is_retained_outside_the_complete_analysis(self):
        source=self.by_code['shuttle'];value=self.selection(source)
        self.assertFalse(BeautifulSoup(value['markdown'],'html5lib').select('img'))
        header=value['source']['source_context']['excluded_native_header_images']
        self.assertEqual(len(header),1)
        self.assertEqual(header[0]['native_image_sha256'],HEADER_SHA)
        self.assertEqual(digest((OUTPUT/header[0]['retained_image_path']).read_bytes()),HEADER_SHA)
        changed=copy.deepcopy(source);changed['header_resource']['sha256']='0'*64
        with self.assertRaises(ValueError):self.selection(changed)

    def test_incomplete_contest_membership_cannot_rebind_original_code(self):
        source=self.by_code['shuttle'];cid=source['contest_id']
        contests=copy.deepcopy(self.contests);contests[cid]['problems']=contests[cid]['problems'][:-1]
        with self.assertRaises(ValueError):self.selection(source,contests=contests)

    def test_only_original_default_port_alias_is_accepted(self):
        url='http://ace.delos.com/TESTDATA/FEB09.shuttle.htm'
        self.assertEqual(original_url(url.replace('.com/','.com:80/')),url)
        for changed in [url.replace('http:','https:'),url+'?other=1',url+'#other',
                url.replace('.com/','.com:81/'),url.replace('ace.delos.com','other.example')]:
            with self.subTest(url=changed),self.assertRaises(ValueError):original_url(changed)

    def test_raw_replay_and_browsing_wrapper_cannot_be_confused(self):
        source=self.by_code['shuttle'];snapshot=source['snapshot']
        with self.assertRaises(ValueError):replay_identity(snapshot['url'].replace('id_/','/'),
            snapshot['original_url'],snapshot['timestamp'],raw=True)
        with self.assertRaises(ValueError):replay_identity(snapshot['url'],
            snapshot['original_url'],snapshot['timestamp'],raw=False)

    def test_actual_retained_pdf_import_uses_original_raw_capture_without_printing(self):
        from corpus.sources.archived_usaco_editorials import import_editorial,validate_review
        source=self.by_code['shuttle'];pid=source['problem_id']
        with tempfile.TemporaryDirectory() as directory:
            output=Path(directory)
            shutil.copytree(OUTPUT/'inputs',output/'inputs',copy_function=shutil.copy2,ignore=shutil.ignore_patterns('repository-editorials'))
            with patch('corpus.sources.import_qoj_corpus_statements.render_statement',side_effect=AssertionError('Successful PDF must not be reprinted')):
                result=import_editorial(output,output,source,self.problems[pid],self.memberships[pid],
                    self.contests,self.problems,object(),retained_renderings=WORK/'renderings-v1')
            self.assertTrue(result['adopted_identical_previously_completed_rendering'])
            receipt=validate_review(output,source,self.problems[pid],self.memberships[pid],self.contests,self.problems)
            self.assertEqual(receipt['pdf'],(WORK/'renderings-v1'/(pid+'.pdf')).read_bytes())
            self.assertEqual((output/'inputs/repository-editorials'/pid/'editorial.html').read_bytes(),
                (OUTPUT/source['snapshot']['path']).read_bytes())

if __name__=='__main__':unittest.main()
