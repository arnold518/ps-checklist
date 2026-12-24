"""Native sample geometry preserves whitespace and rejects ambiguous glyphs."""
import unittest
import fitz
from corpus.batches.problem_corpus_native_samples import read_cell

PROFILE={'font':'Courier','font_size':10,'character_width_factor':.6,
         'line_pitch':13.55,'left_padding':5.98,'first_baseline_offset':9.68}

class NativeSampleGridTests(unittest.TestCase):
    def test_leading_repeated_spaces_and_internal_blank_rows_survive(self):
        with fitz.open() as document:
            page=document.new_page()
            for row,value in [(0,'  A  B'),(2,'  C')]:
                page.insert_text((45.98,109.68+row*13.55),value,fontname='cour',fontsize=10)
            text,evidence=read_cell(page,[40,100,280,200],PROFILE)
            self.assertEqual(text,'  A  B\n\n  C')
            self.assertEqual(evidence['internal_blank_rows'],[2])
            self.assertEqual(evidence['leading_spaces'],[2,0,2])

    def test_off_grid_and_non_ascii_glyphs_remain_exceptions(self):
        for x,value in [(48.98,'A'),(45.98,'é')]:
            with self.subTest(value=value),fitz.open() as document:
                page=document.new_page();page.insert_text((x,109.68),value,fontname='cour',fontsize=10)
                with self.assertRaises(ValueError):read_cell(page,[40,100,280,200],PROFILE)

    def test_different_glyphs_in_one_cell_are_rejected(self):
        with fitz.open() as document:
            page=document.new_page()
            for value in ('A','B'):page.insert_text((45.98,109.68),value,fontname='cour',fontsize=10)
            with self.assertRaisesRegex(ValueError,'different sample glyphs'):read_cell(page,[40,100,280,200],PROFILE)

    def test_an_unreviewed_font_cannot_bypass_literal_extraction(self):
        with fitz.open() as document:
            page=document.new_page();page.insert_text((45.98,109.68),'123',fontname='helv',fontsize=10)
            with self.assertRaisesRegex(ValueError,'font or size'):read_cell(page,[40,100,280,200],PROFILE)

if __name__=='__main__':unittest.main()
