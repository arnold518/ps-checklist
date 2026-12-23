"""A repaired conversion retains every page and explicit native graphic evidence."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import fitz

from scripts.problem_corpus_cpu_retry import preserve_native_pages
from scripts.problem_corpus_pipeline import save,sha
from scripts.export_problem_corpus import read_json,write_file


class CpuRetryTests(unittest.TestCase):
    def fixture(self,base):
        pdf=base/'source.pdf';converted=base/'converted';profile={'bootstrap_sha256':'reviewed'}
        with fitz.open() as document:
            document.new_page(width=100,height=100)
            page=document.new_page(width=100,height=100)
            page.draw_rect(fitz.Rect(15,15,75,75),color=(0,0,0),fill=(.5,.5,.5))
            page.insert_text((20,90),'native diagram')
            write_file(pdf,document.tobytes())
        save(converted/'header-guard-audit.json',{'total_pages':2,'original_page_ids':[0,1],
             'pages_without_children':[0,1],'original_page_objects_preserved':True,'bootstrap_sha256':'reviewed'})
        save(converted/'result_meta.json',{'page_stats':[{'page_id':number,'block_metadata':{'llm_request_count':0}} for number in (0,1)]})
        write_file(converted/'draft.md',b'raw OCR draft\n')
        return pdf,converted,profile

    def test_blank_page_remains_accounted_for_and_graphic_has_native_fallback(self):
        with TemporaryDirectory() as tmp:
            pdf,converted,profile=self.fixture(Path(tmp));fingerprint=sha(pdf)
            preserve_native_pages(pdf,converted,profile)
            report=read_json(converted/'native-page-preservation.json');rows=report['heading_guard_pages']
            self.assertEqual(report['original_page_count'],2);self.assertEqual(sha(pdf),fingerprint)
            self.assertTrue(rows[0]['no_native_content_detected'])
            self.assertEqual(rows[1]['sha256'],sha(converted/rows[1]['native_SVG']))
            self.assertGreater((converted/rows[1]['native_SVG']).stat().st_size,500)
            self.assertEqual((converted/'draft.md').read_bytes(),b'raw OCR draft\n')
            self.assertEqual(report['new_ready_roles'],0)

    def test_missing_or_reordered_page_is_rejected(self):
        for ids in ([0],[1,0]):
            with self.subTest(ids=ids),TemporaryDirectory() as tmp:
                pdf,converted,profile=self.fixture(Path(tmp))
                save(converted/'result_meta.json',{'page_stats':[{'page_id':number} for number in ids]})
                with self.assertRaisesRegex(ValueError,'lost, reordered'):preserve_native_pages(pdf,converted,profile)

    def test_external_model_use_is_rejected(self):
        with TemporaryDirectory() as tmp:
            pdf,converted,profile=self.fixture(Path(tmp))
            save(converted/'result_meta.json',{'page_stats':[{'page_id':0,'block_metadata':{'llm_request_count':1}},{'page_id':1}]})
            with self.assertRaisesRegex(ValueError,'external model'):preserve_native_pages(pdf,converted,profile)

    def test_changed_guard_or_invalid_page_map_is_rejected(self):
        for update in ({'bootstrap_sha256':'changed'},{'pages_without_children':[-1]},{'pages_without_children':[0,0]}):
            with self.subTest(update=update),TemporaryDirectory() as tmp:
                pdf,converted,profile=self.fixture(Path(tmp));path=converted/'header-guard-audit.json'
                save(path,{**read_json(path),**update})
                with self.assertRaisesRegex(ValueError,'lost, reordered'):preserve_native_pages(pdf,converted,profile)


if __name__=='__main__':unittest.main()
