"""Output-only native data versions remain explicit when the original link is missing."""
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

from bs4 import BeautifulSoup
import fitz

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from corpus.sources.native_cgame_data import (CARRIER,CARRIER_SHA,URL,carrier_source,required_data,
    link_available_carrier,UNRESOLVED_ISSUE)
from corpus.sources.native_usaco_required_data import embed_required_data,verify_required_data
from corpus.sources.native_scrabble_data import copy_required_data
from corpus.sources.classic_bzoj_corpus_statements import digest


class NativeCgameData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source=ROOT/'storage/output/problem-corpus/inputs/usaco-following-native-release-inventory/feb08.zip'
        with ZipFile(source) as archive:
            cls.files={CARRIER:archive.read(CARRIER)}
            soup=BeautifulSoup(archive.read('feb08/task/gold_en.htm'),'html5lib')
        text=soup.pre.get_text();cls.text=text[text.index('Problem 2:'):text.index('Problem 3:')]
        cls.review,cls.cases=carrier_source(cls.files[CARRIER])
        cls.review['review_note']='Exact original FEB08 carrier; ten available inputs, original cgame.zip not recovered.'

    def selection(self,statement=False):
        attachments,bodies=required_data(self.files,self.review,statement=statement,statement_text=self.text)
        return {'binding':{'attachments':attachments},'attachment_bytes':bodies}

    def test_case_ID_upper_bound_does_not_invent_a_case_count(self):
        self.assertEqual(self.review['native_statement_case_ID_upper_bound'],25)
        self.assertEqual(self.review['available_native_case_ids'],list(range(1,11)))
        self.assertEqual([c['cows'] for c in self.cases],[5,10,20,26,30,1000,2000,3000,10000,20000])
        self.assertFalse(self.review['original_required_download_recovered'])
        self.assertEqual(digest(self.files[CARRIER]),CARRIER_SHA)

    def test_available_carrier_does_not_impersonate_original_download(self):
        record=self.selection()['binding']['attachments'][0]
        self.assertEqual(record['native_runtime_filename'],'08feb.zip')
        self.assertEqual(record['native_original_download_filename'],'cgame.zip')
        self.assertFalse(record['original_required_download_recovered'])
        self.assertIn('remains unverified',UNRESOLVED_ISSUE)

    def test_caller_mutation_does_not_change_cached_proof(self):
        review,cases=carrier_source(self.files[CARRIER]);review['original_required_download_recovered']=True
        cases[0]['cows']=0
        again,answers=carrier_source(self.files[CARRIER])
        self.assertFalse(again['original_required_download_recovered'])
        self.assertEqual(answers[0]['cows'],5)

    def test_tampered_or_misclassified_original_resource_is_rejected(self):
        with self.assertRaises(ValueError):carrier_source(self.files[CARRIER]+b'changed')
        with self.assertRaises(ValueError):required_data(self.files,{**self.review,'original_required_download_recovered':True},statement=True,statement_text=self.text)
        with self.assertRaises(ValueError):required_data(self.files,self.review,statement=True,statement_text=self.text.replace('output-only','batch'))

    def test_local_available_version_link_preserves_original_words(self):
        selection=self.selection(True)
        soup=BeautifulSoup('<article><pre>Input data are in a <a href="'+URL+'">zip file</a>.</pre></article>','html5lib')
        before=soup.article.get_text();link_available_carrier(soup.article,selection['binding']['attachments'][0])
        self.assertEqual(soup.article.get_text(),before)
        self.assertEqual(soup.a['download'],'08feb.zip')
        self.assertEqual(digest(selection['attachment_bytes'][soup.a['href']]),CARRIER_SHA)

    def test_mixed_native_file_families_require_explicit_joint_review(self):
        from corpus.sources.native_scrabble_data import PROFILE
        selection=self.selection();selection['binding']['attachments'].append({'kind':'required-data','profile':PROFILE})
        with self.assertRaisesRegex(ValueError,'Mixed native'):
            embed_required_data(b'',selection)

    def test_unknown_native_required_file_profile_cannot_disappear(self):
        selection={'binding':{'attachments':[{'kind':'required-data','profile':'usaco-unreviewed-data-v1'}]}}
        with self.assertRaisesRegex(ValueError,'cannot be silently omitted'):
            embed_required_data(b'',selection)

    def test_problem_and_contest_PDFs_keep_original_native_carrier_bytes_and_pixels(self):
        selection=self.selection()
        with fitz.open() as original:
            page=original.new_page();page.insert_text((40,40),'Native output-only source, required download unresolved')
            pixels=page.get_pixmap(alpha=False).samples;pdf=original.tobytes(no_new_id=True)
        body,proof=embed_required_data(pdf,selection)
        self.assertFalse(proof['original_required_download_recovered'])
        with fitz.open(stream=body) as source,fitz.open() as contest:
            self.assertEqual(source[0].get_pixmap(alpha=False).samples,pixels)
            self.assertFalse(verify_required_data(source,selection)['original_required_download_recovered'])
            contest.insert_pdf(source);copy_required_data(contest,source)
            self.assertEqual(digest(contest.embfile_get('08feb.zip')),CARRIER_SHA)
            self.assertEqual(verify_required_data(contest,selection)['available_native_output_only_input_cases_byte_checked'],10)


if __name__=='__main__':unittest.main()
