"""Reject ambiguous slide ownership and preserve source-bound native title aliases."""
from pathlib import Path
import tempfile
import unittest

import fitz

from corpus.problem_corpus_pipeline import sha
from corpus.batches.problem_corpus_slides import propose, statement_aliases


class StaticSlideTests(unittest.TestCase):
    def document(self, headings=('First task','First task: details','Second task')):
        document=fitz.open()
        cover=document.new_page(width=500,height=300)
        cover.insert_text((25,150),'ICPC 2025 Solutions - Original Author',fontsize=24)
        for title in headings:
            page=document.new_page(width=500,height=300)
            page.insert_text((25,50),title,fontsize=24)
            page.insert_text((25,100),'Complete native slide body.',fontsize=12)
        members=[{'index':'A','problemId':'a'},{'index':'B','problemId':'b'}]
        titles={'a':['First task'],'b':['Second task']}
        return document,members,titles

    def test_complete_order_preserves_covers_and_continuations(self):
        document,members,titles=self.document()
        with document:
            locators,pages=propose(document,members,titles,'2025')
            self.assertEqual(locators['a']['pages'],[2,3])
            self.assertEqual(locators['b']['pages'],[4,4])
            self.assertEqual(locators['a']['context_pages'],[[1,1]])
            self.assertEqual(len(pages),4)
            self.assertTrue(all(p['all_native_ink_retained'] for p in pages))

    def test_a_continuation_cannot_start_a_task(self):
        document,members,titles=self.document(('First task: details','Second task'))
        with document,self.assertRaisesRegex(ValueError,'continuation cannot start'):
            propose(document,members,titles,'2025')

    def test_unknown_content_pages_are_not_assigned_by_guessing(self):
        document,members,titles=self.document(('First task','Unbound appendix','Second task'))
        with document,self.assertRaisesRegex(ValueError,'Every content slide'):
            propose(document,members,titles,'2025')

    def test_reordered_or_missing_tasks_reject_the_booklet(self):
        document,members,titles=self.document()
        with document,self.assertRaisesRegex(ValueError,'complete ordered lineup'):
            propose(document,list(reversed(members)),titles,'2025')
        document,members,titles=self.document(('First task',))
        with document,self.assertRaisesRegex(ValueError,'complete ordered lineup'):
            propose(document,members,titles,'2025')

    def test_native_navigation_and_annotations_require_another_profile(self):
        document,members,titles=self.document()
        document[1].add_text_annot((250,150),'Retain this annotation')
        with document,self.assertRaisesRegex(ValueError,'without actions'):
            propose(document,members,titles,'2025')
        document,members,titles=self.document()
        document.set_toc([[1,'Original navigation',1]])
        with document,self.assertRaisesRegex(ValueError,'Document navigation'):
            propose(document,members,titles,'2025')

    def test_cover_year_and_role_are_required(self):
        document,members,titles=self.document()
        with document,self.assertRaisesRegex(ValueError,'catalog year'):
            propose(document,members,titles,'2024')

    def test_heading_style_changes_need_review(self):
        document,members,titles=self.document()
        page=document.new_page(width=500,height=300)
        page.insert_text((25,50),'Second task: alternative',fontsize=26)
        with document,self.assertRaisesRegex(ValueError,'typography'):
            propose(document,members,titles,'2025')

    def test_English_alias_is_extracted_from_the_bound_statement_without_translation(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root=Path(temporary);path=root/'statement.pdf'
            with fitz.open() as document:
                page=document.new_page();page.insert_text((30,50),'Problem A. First task',fontsize=14)
                document.save(path)
            manifest={'contests':{'c':{'problems':[{'index':'A','problemId':'a'}]}},
                'problems':{'a':{'title':'Catalog title in another language','materials':{'statement':{
                    'pdf':{'path':'statement.pdf','sha256':sha(path),'source':{'contest_id':'c'}}}}}}}
            titles,evidence=statement_aliases(root,manifest,'c')
            self.assertIn('First task',titles['a'])
            self.assertEqual(evidence['a']['statement_pdf_sha256'],sha(path))
            self.assertFalse(evidence['a']['translation_inferred'])

    def test_wrong_statement_task_index_cannot_supply_an_alias(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root=Path(temporary);path=root/'statement.pdf'
            with fitz.open() as document:
                page=document.new_page();page.insert_text((30,50),'Problem B. Different task',fontsize=14)
                document.save(path)
            manifest={'contests':{'c':{'problems':[{'index':'A','problemId':'a'}]}},
                'problems':{'a':{'title':'First task','materials':{'statement':{
                    'pdf':{'path':'statement.pdf','sha256':sha(path),'source':{'contest_id':'c'}}}}}}}
            with self.assertRaisesRegex(ValueError,'another native task'):
                statement_aliases(root,manifest,'c')


if __name__=='__main__':unittest.main()
