import hashlib
from pathlib import Path
import tempfile
import unittest

import fitz

from scripts import problem_corpus_linked_slides as linked
from scripts.presentation_corpus_navigation import append_annotation, page_navigation as frozen_navigation


class LinkedSlideTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.path=Path(self.temporary.name)/'source.pdf'
        with fitz.open() as doc:
            for title in ['Review 2025','Problem A','Problem B']:
                page=doc.new_page(width=360,height=270);page.insert_text((30,40),title)
            names=doc.get_new_xref()
            doc.update_object(names,'<< /Dests << /Names [(Navigation3) ['+str(doc.page_xref(2))+' 0 R /XYZ 20 250 0]] >> >>')
            doc.xref_set_key(doc.pdf_catalog(),'Names',str(names)+' 0 R')
            doc.xref_set_key(doc.pdf_catalog(),'OpenAction','<< /S /GoTo /D ['+str(doc.page_xref(0))+' 0 R /Fit] >>')
            for number in range(3):
                append_annotation(doc,number,'<< /Type /Annot /Subtype /Link /Rect [10 10 20 20] /Border [0 0 0] /A << /S /GoTo /D (Navigation3) >> >>')
                append_annotation(doc,number,'<< /Type /Annot /Subtype /Link /Rect [21 10 31 20] /Border [0 0 0] /A << /S /Named /N /GoBack >> >>')
            doc.save(self.path)
        self.locator={'context_pages':[[1,1]],'pages':[2,2]}

    def tearDown(self):self.temporary.cleanup()

    def rewrite(self,change):
        with fitz.open(self.path) as doc:
            change(doc);data=doc.tobytes()
        self.path.write_bytes(data)

    def digest(self):return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_named_redirects_preserve_appearance_pixels_and_original(self):
        original=self.path.read_bytes();digest=self.digest()
        with fitz.open(self.path) as source:data,proof=linked.create_excerpt(source,self.locator,digest)
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(proof['whole_native_pages_pixel_identical'],2)
        self.assertEqual(len(proof['cross_source_redirects']),2)
        with fitz.open(stream=data,filetype='pdf') as result:
            links=linked.page_navigation(result[0],appearance=True)
            self.assertEqual(links[0]['target'],{'type':'uri','uri':'../../../objects/'+digest+'.pdf#nameddest=Navigation3'})
            self.assertEqual(links[1]['target'],{'type':'named-action','name':'GoBack'})
            with self.assertRaises(ValueError):frozen_navigation(result[0],appearance=True)

    def test_wrong_source_digest_stops_before_copy(self):
        with fitz.open(self.path) as source,self.assertRaises(ValueError):linked.create_excerpt(source,self.locator,'0'*64)

    def test_chained_action_is_rejected(self):
        self.rewrite(lambda doc:doc.xref_set_key(linked.annotation_xrefs(doc[0])[0],'A/Next','<< /S /Named /N /GoBack >>'))
        with fitz.open(self.path) as source,self.assertRaises(ValueError):linked.create_excerpt(source,self.locator,self.digest())

    def test_unsupported_viewer_action_is_rejected(self):
        self.rewrite(lambda doc:doc.xref_set_key(linked.annotation_xrefs(doc[0])[1],'A/N','/Print'))
        with fitz.open(self.path) as source,self.assertRaises(ValueError):linked.create_excerpt(source,self.locator,self.digest())

    def test_outside_array_destination_requires_explicit_name_review(self):
        self.rewrite(lambda doc:doc.xref_set_key(linked.annotation_xrefs(doc[0])[0],'A/D','['+str(doc.page_xref(2))+' 0 R /XYZ 20 250 0]'))
        with fitz.open(self.path) as source,self.assertRaises(ValueError):linked.create_excerpt(source,self.locator,self.digest())

    def test_changed_derived_navigation_fails_source_comparison(self):
        with fitz.open(self.path) as source:data,_=linked.create_excerpt(source,self.locator,self.digest())
        with fitz.open(self.path) as source,fitz.open(stream=data,filetype='pdf') as result:
            xref=linked.annotation_xrefs(result[0])[0]
            result.xref_set_key(xref,'A/URI',fitz.get_pdf_str('../../../objects/'+self.digest()+'.pdf#nameddest=Unknown'))
            with self.assertRaises(ValueError):linked.verify_excerpt(source,result,self.locator,self.digest())

    def test_overlapping_selection_is_rejected(self):
        with fitz.open(self.path) as source,self.assertRaises(ValueError):linked.create_excerpt(source,{'context_pages':[[1,2]],'pages':[2,3]},self.digest())

    def layout_document(self,titles):
        document=fitz.open()
        for title in titles:
            page=document.new_page(width=360,height=270);page.insert_text((30,40),title,fontsize=14)
        return document

    def test_numbered_continuation_preserves_complete_lineup(self):
        with self.layout_document(['Problems Review 2025','Problem A. Alpha','Problem A. Alpha (2)','Problem B. Beta']) as document:
            mapping,_=linked.propose_linked(document,[{'index':'A','problemId':'a'},{'index':'B','problemId':'b'}],{'a':['Alpha'],'b':['Beta']},2025)
            self.assertEqual(mapping['a']['pages'],[2,3]);self.assertEqual(mapping['b']['pages'],[4,4])

    def test_skipped_numbered_part_is_rejected(self):
        with self.layout_document(['Problems Review 2025','Problem A. Alpha','Problem A. Alpha (3)']) as document,self.assertRaises(ValueError):
            linked.propose_linked(document,[{'index':'A','problemId':'a'}],{'a':['Alpha']},2025)

    def test_continuation_cannot_start_its_own_task(self):
        with self.layout_document(['Problems Review 2025','Problem A. Alpha (2)']) as document,self.assertRaises(ValueError):
            linked.propose_linked(document,[{'index':'A','problemId':'a'}],{'a':['Alpha']},2025)

    def test_explicit_native_continuations_require_contiguous_owner_and_complete_aliases(self):
        members=[{'index':'A','problemId':'a'},{'index':'B','problemId':'b'}]
        titles={'a':['Alpha'],'b':['Beta']}
        with self.layout_document(['Problems Review 2025','Problem A. Alpha',
                                   'Problem A. Alpha cont\'d','Problem A. Alpha win','Problem B. Beta']) as document:
            aliases={'Problem A. Alpha cont\'d':'a','Problem A. Alpha win':'a'}
            mapping,_=linked.propose_linked(document,members,titles,2025,continuation_aliases=aliases)
            self.assertEqual(mapping['a']['pages'],[2,4])
            with self.assertRaises(ValueError):
                linked.propose_linked(document,members,titles,2025,continuation_aliases={**aliases,'absent':'a'})
            with self.assertRaises(ValueError):
                linked.propose_linked(document,members,titles,2025,continuation_aliases={**aliases,'Problem A. Alpha cont\'d':'b'})


if __name__=='__main__':unittest.main()
