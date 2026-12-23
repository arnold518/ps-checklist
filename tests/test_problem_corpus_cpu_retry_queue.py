"""Retry selection uses frozen failures and distinct source-page controls."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
import fitz

from scripts import problem_corpus_cpu_retry_queue as retry
from scripts.export_problem_corpus import read_json,write_file
from scripts.problem_corpus_pipeline import save,sha


class CpuRetryQueueTests(unittest.TestCase):
    def fixture(self,base):
        queue=base/'original';output=base/'retry';(queue/'models').mkdir(parents=True);sources=[]
        for index,kind in enumerate(('control','blank','graphic')):
            with fitz.open() as document:
                page=document.new_page()
                if kind=='control':
                    for row in range(25):page.insert_text((30,30+row*15),'ordinary source statement with preserved words and numbers 1234')
                else:
                    page.insert_text((30,30),'statement')
                    second=document.new_page()
                    if kind=='graphic':second.draw_rect(fitz.Rect(30,30,100,100),fill=(.5,.5,.5))
                data=document.tobytes()
            import hashlib
            digest=hashlib.sha256(data).hexdigest();relative='inputs/pdf/'+digest+'.pdf'
            write_file(queue/relative,data);source={'problem_id':kind,'index':str(index),'pdf_path':relative,'pdf_sha256':digest};sources.append(source)
            if kind=='control':
                receipt={'status':'draft-complete','source':source,'result':{'artifact_root':'control','profile':{},'output_sha256':{'converted/draft.md':'reference'},'markdown_path':'converted/draft.md'}}
            else:
                log=queue/'drafts/cache'/kind/'worker.log';write_file(log,b'File "sectionheader.py", line 43\nTypeError: \'NoneType\' object is not iterable\n')
                receipt={'status':'conversion-exception','source':source,'exception':'CPU OCR exited 1; inspect '+str(log)}
            save(queue/'items'/(kind+'.json'),receipt)
        save(queue/'queue.json',{'records':sources,'worker_sha256':'worker','scheduler_sha256':'scheduler'})
        save(queue/'launch.json',{'queue_sha256':sha(queue/'queue.json')})
        return queue,output

    def test_selection_retains_originals_and_copies_exact_pdf_bytes(self):
        with TemporaryDirectory() as tmp:
            queue,output=self.fixture(Path(tmp));before={str(path):sha(path) for path in queue.rglob('*') if path.is_file()}
            with patch.object(retry.worker,'cached_result'):
                result=retry.prepare_tasks(queue,output)
                self.assertEqual(result,retry.prepare_tasks(queue,output))
            self.assertEqual(result['control']['source']['problem_id'],'control')
            self.assertEqual(result['blank_page_pilot']['source']['problem_id'],'blank')
            self.assertEqual(result['graphic_page_pilot']['source']['problem_id'],'graphic')
            for row in result['failures']:
                source=row['source'];self.assertEqual(sha(output/source['pdf_path']),source['pdf_sha256'])
            self.assertEqual(before,{str(path):sha(path) for path in queue.rglob('*') if path.is_file()})

    def test_changed_frozen_queue_is_rejected_before_copying(self):
        with TemporaryDirectory() as tmp:
            queue,output=self.fixture(Path(tmp));save(queue/'queue.json',{'changed':True})
            with self.assertRaisesRegex(ValueError,'frozen queue changed'):retry.prepare_tasks(queue,output)
            self.assertFalse(output.exists())

    def test_unknown_failure_cannot_count_as_a_guard_pilot(self):
        with TemporaryDirectory() as tmp:
            queue,output=self.fixture(Path(tmp));write_file(queue/'drafts/cache/blank/worker.log',b'ValueError: unrelated error')
            with patch.object(retry.worker,'cached_result'),self.assertRaisesRegex(ValueError,'two to one hundred'):
                retry.prepare_tasks(queue,output)
            self.assertFalse(output.exists())


if __name__=='__main__':unittest.main()
