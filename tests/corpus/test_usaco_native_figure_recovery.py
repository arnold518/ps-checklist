"""Original RGB/grayscale JPEG streams and independently measured placements."""
import copy
from pathlib import Path
import sys
import unittest

import fitz

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from corpus.export_problem_corpus import read_json
from corpus.sources.classic_bzoj_corpus_statements import digest
from corpus.sources.usaco_release_zip import verify_native_jpegs


class NativeFigureRecovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory=ROOT/'storage/output/problem-corpus/inputs/usaco-nine-native-releases/native-figure-probes-v1'
        cls.report=read_json(cls.directory/'report.json')
        assert cls.report['status']=='passed' and len(cls.report['completed'])==4

    def selection(self,row):
        asset=row['native_original_image'];body=(self.directory/(asset['sha256']+'.jpg')).read_bytes()
        self.assertEqual(digest(body),asset['sha256'])
        return {'assets':[copy.deepcopy(asset)],'asset_bytes':{asset['path']:body}}

    def test_all_four_original_JPEG_streams_and_native_samples(self):
        modes=[]
        for row in self.report['completed']:
            path=self.directory/(row['problem_id']+'.pdf');self.assertEqual(digest(path.read_bytes()),row['PDF_sha256'])
            with fitz.open(path) as doc:
                _,proof=verify_native_jpegs(doc,self.selection(row))
            self.assertEqual(proof['original_JPEG_DCT_streams_byte_checked'],1)
            self.assertTrue(proof['native_JPEG_same_decoder_RGB_pixels_exact'])
            mode=row['native_original_image']['native_color_mode'];modes.append(mode)
            if mode=='L':self.assertTrue(proof['native_grayscale_samples_and_DeviceGray_preserved'])
        self.assertEqual(sorted(modes),['L','L','RGB','RGB'])

    def test_real_PDF_placements_match_independent_native_source_boxes(self):
        margin=15*72/25.4
        for row in self.report['completed']:
            self.assertEqual(digest((self.directory/(row['problem_id']+'.md')).read_bytes()),row['Markdown_sha256'])
            with fitz.open(self.directory/(row['problem_id']+'.pdf')) as doc:
                boxes=[list(image['bbox']) for image in doc[0].get_image_info(xrefs=True)]
            expected=[[margin+.75*x for x in box] for box in row['source_only_image_boxes_css_px']]
            self.assertEqual(len(boxes),1)
            self.assertLessEqual(max(abs(a-b) for x,y in zip(expected,boxes,strict=True) for a,b in zip(x,y,strict=True)),.8001)

    def test_grayscale_cannot_be_relabelled_as_RGB(self):
        row=next(r for r in self.report['completed'] if r['native_original_image']['native_color_mode']=='L')
        selected=self.selection(row);selected['assets'][0]['native_color_mode']='RGB'
        with fitz.open(self.directory/(row['problem_id']+'.pdf')) as doc:
            with self.assertRaises(ValueError):verify_native_jpegs(doc,selected)

    def test_unreviewed_color_component_profile_is_rejected(self):
        row=self.report['completed'][0];selected=self.selection(row)
        selected['assets'][0]['native_color_mode']='CMYK'
        with fitz.open(self.directory/(row['problem_id']+'.pdf')) as doc:
            with self.assertRaises(ValueError):verify_native_jpegs(doc,selected)


if __name__=='__main__':unittest.main()
