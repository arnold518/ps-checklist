"""Empty child normalization preserves page/image objects and document lookups."""
from types import SimpleNamespace
import unittest
from scripts.problem_corpus_marker_bootstrap import heading_guard


class HeadingGuardTests(unittest.TestCase):
    def test_none_child_page_stays_in_original_document_with_its_image(self):
        image=object();header=SimpleNamespace(level=None)
        pages=[SimpleNamespace(page_id=0,children=None,image=image),SimpleNamespace(page_id=1,children=[header])]
        document=SimpleNamespace(pages=pages,get_block=lambda identity:header)
        class Processor:
            def __call__(self,doc):
                for page in doc.pages:
                    for child in page.children:
                        assert doc.get_block('header') is child
                        child.level=2
        records=[]
        with heading_guard(Processor,records.append):Processor()(document)
        self.assertIs(document.pages,pages);self.assertIs(document.pages[0].image,image)
        self.assertEqual(document.pages[0].children,[]);self.assertEqual(header.level,2)
        self.assertEqual(records[0]['pages_without_children'],[0]);self.assertTrue(records[0]['original_page_objects_preserved'])

    def test_ordinary_documents_reach_the_original_processor_unchanged(self):
        document=SimpleNamespace(pages=[SimpleNamespace(page_id=0,children=[])])
        class Processor:
            def __call__(self,value):return value
        records=[];original=Processor.__call__
        with heading_guard(Processor,records.append):self.assertIs(Processor()(document),document)
        self.assertIs(Processor.__call__,original);self.assertEqual(records[0]['pages_without_children'],[])

    def test_failure_restores_class_and_preserves_original_pages(self):
        pages=[SimpleNamespace(page_id=0,children=None)];document=SimpleNamespace(pages=pages)
        class Processor:
            def __call__(self,value):raise ValueError('processor failure')
        records=[];original=Processor.__call__
        with self.assertRaisesRegex(ValueError,'processor failure'):
            with heading_guard(Processor,records.append):Processor()(document)
        self.assertIs(Processor.__call__,original);self.assertIs(document.pages,pages)
        self.assertTrue(records[0]['original_page_objects_preserved'])

    def test_dangling_structure_is_rejected_without_normalizing_other_pages(self):
        pages=[SimpleNamespace(page_id=0,children=None),SimpleNamespace(page_id=1,children=None,structure=['kept'])]
        document=SimpleNamespace(pages=pages)
        class Processor:
            def __call__(self,value):raise AssertionError('must not run')
        with heading_guard(Processor,lambda value:None),self.assertRaisesRegex(ValueError,'structure references'):
            Processor()(document)
        self.assertIsNone(pages[0].children);self.assertIsNone(pages[1].children)


if __name__=='__main__':unittest.main()
