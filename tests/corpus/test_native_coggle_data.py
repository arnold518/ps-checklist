"""Independently checked native Boggle dictionary, distinct dice and attachments."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

from bs4 import BeautifulSoup
import fitz

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from corpus.sources.classic_bzoj_corpus_statements import digest
from corpus.export_problem_corpus import read_json
from corpus.sources.native_coggle_data import (PROFILE,CARRIER,CARRIER_SHA,dictionary_source,matching_words,required_data)
from corpus.sources.native_scrabble_data import (DICTIONARY_SHA,URL,embed_required_data,verify_required_data,
    copy_required_data,link_dictionary)


class NativeCoggleData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.research=ROOT/'storage/output/problem-corpus/inputs/usaco-following-native-release-inventory'
        with ZipFile(cls.research/'09feb.zip') as archive:
            cls.files={n:archive.read(n) for n in (CARRIER,'09feb/feb/task/bronze.htm')}
        cls.body,cls.review,cls.cases=dictionary_source(cls.files[CARRIER])
        cls.review['review_note']='Exact native Coggle dictionary/carrier; independently checked complete twelve-case lineup.'
        text=BeautifulSoup(cls.files['09feb/feb/task/bronze.htm'],'html5lib').pre.get_text()
        cls.statement=text[text.index('Problem 13:'):]

    def selection(self,statement=False):
        attachments,bodies=required_data(self.files,self.review,statement=statement,statement_text=self.statement)
        return {'binding':{'attachments':attachments},'attachment_bytes':bodies}

    def test_native_bytes_and_all_twelve_answers(self):
        self.assertEqual(digest(self.files[CARRIER]),CARRIER_SHA)
        self.assertEqual(digest(self.body),DICTIONARY_SHA)
        self.assertEqual(len(self.body.splitlines()),24830)
        self.assertEqual([c['word_count'] for c in self.cases],[8,88,68,51,71,160,67,36,60,18,180,157])

    def test_sample_exact_word_set(self):
        board='Z C C D X K Q M N B U O W Z Y F C O I J P A Q Z T'.split()
        self.assertEqual(matching_words(board,self.body.decode().splitlines()),
            ['CAP','COOK','COW','OWN','WIT','WOO','ZOO','ZOOM'])

    def test_callers_cannot_mutate_cached_source_review_or_native_answers(self):
        _,review,cases=dictionary_source(self.files[CARRIER])
        review['native_cases_reproduced']=0;cases[0]['word_count']=0
        _,again,answers=dictionary_source(self.files[CARRIER])
        self.assertEqual(again['native_cases_reproduced'],12)
        self.assertEqual(answers[0]['word_count'],8)
        from corpus.sources import native_scrabble_data as scrabble
        with ZipFile(ROOT/'storage/output/problem-corpus/inputs/usaco-release-archives/09jan/release.zip') as archive:
            carrier=archive.read(scrabble.CARRIER)
        _,review,cases=scrabble.dictionary_source(carrier)
        review['native_cases_reproduced']=0;cases[0]['native_answer']='CHANGED'
        _,again,answers=scrabble.dictionary_source(carrier)
        self.assertEqual(again['native_cases_reproduced'],10)
        self.assertEqual(answers[0]['native_answer'],'TAX')

    def test_a_word_counts_once_and_a_die_cannot_repeat(self):
        self.assertEqual(matching_words(['A']*25,['A','AA','AAA']),['A','AA','AAA'])
        self.assertEqual(matching_words(list('ABCDEFGHIJKLMNOPQRSTUVWXY'),['AB','ABA','BA']),['AB','BA'])

    def test_tampered_carrier_and_unreviewed_binding_are_rejected(self):
        with self.assertRaises(ValueError):dictionary_source(self.files[CARRIER]+b'changed')
        with self.assertRaises(ValueError):required_data(self.files,{**self.review,'native_cases_reproduced':11},statement=True,statement_text=self.statement)
        with self.assertRaises(ValueError):required_data(self.files,self.review,statement=True,statement_text=self.statement.replace('25,000','20,000'))

    def test_native_URL_becomes_local_link_without_rewording(self):
        selection=self.selection(True);soup=BeautifulSoup('<article><pre></pre></article>','html5lib')
        soup.pre.string=self.statement
        link_dictionary(soup.article,selection['binding']['attachments'][0])
        self.assertEqual(soup.article.get_text(),self.statement)
        link=soup.find('a');self.assertEqual(link.get_text(),URL)
        self.assertEqual(link['download'],'dict.txt')
        self.assertEqual(digest(selection['attachment_bytes'][link['href']]),DICTIONARY_SHA)

    def test_existing_native_anchor_keeps_presentation_without_nesting(self):
        selection=self.selection(True)
        source=BeautifulSoup(self.files['09feb/feb/task/bronze.htm'],'html5lib')
        article=source.new_tag('article');article.append(source.pre.extract())
        before=article.get_text();self.assertEqual(len(article.select('a')),1)
        link_dictionary(article,selection['binding']['attachments'][0])
        self.assertEqual(article.get_text(),before)
        self.assertEqual(len(article.select('a')),1)
        self.assertFalse(article.select('a a'))
        self.assertNotIn('style',article.a.attrs)
        self.assertEqual(article.a['download'],'dict.txt')

    def test_problem_and_contest_embedding_preserve_exact_file_and_pixels(self):
        selection=self.selection()
        with fitz.open() as original:
            page=original.new_page();page.insert_text((40,40),'Original native Coggle source page')
            before=page.get_pixmap(alpha=False).samples
            pdf=original.tobytes(no_new_id=True)
        body,proof=embed_required_data(pdf,selection)
        self.assertTrue(proof['embedding_and_linking_leave_page_pixels_unchanged'])
        with fitz.open(stream=body) as source,fitz.open() as contest:
            self.assertEqual(source[0].get_pixmap(alpha=False).samples,before)
            self.assertEqual(verify_required_data(source,selection)['native_dictionary_cases_reproduced'],12)
            self.assertIn('coggle.dict.txt',source.embfile_info('dict.txt')['description'])
            contest.insert_pdf(source);copy_required_data(contest,source)
            self.assertEqual(digest(contest.embfile_get('dict.txt')),DICTIONARY_SHA)
            self.assertTrue(verify_required_data(contest,selection)['native_required_dictionary_file_byte_checked'])


if __name__=='__main__':unittest.main()
