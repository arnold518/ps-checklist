from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import problem_corpus_cpu_guarded_queue as queue
from scripts.problem_corpus_pipeline import save,sha


class GuardedQueueTests(unittest.TestCase):
    def test_failure_is_retained_and_reused_without_retrying_shared_source(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);pdf=base/'inputs/pdf/source.pdf';pdf.parent.mkdir(parents=True);pdf.write_bytes(b'fixture')
            source={'problem_id':'first','role':'editorial','pdf_path':'inputs/pdf/source.pdf','pdf_sha256':sha(pdf),'index':'E1'}
            with patch.object(queue.cpu,'run',side_effect=RuntimeError('known failure')) as worker:
                first=queue.process_task(base,source,Path('/worker'),300)
                again=queue.process_task(base,source,Path('/worker'),300)
                second=queue.process_task(base,{**source,'problem_id':'second','index':'E2'},Path('/worker'),300)
            self.assertEqual(worker.call_count,1)
            self.assertEqual(first,again)
            self.assertEqual(second['source']['problem_id'],'second')
            self.assertEqual(second['conversion_origin']['problem_id'],'first')
            self.assertTrue(second['same_PDF_failure_reused'])
            self.assertFalse(first['automatic_retry'])

    def test_source_integrity_failure_stops_before_worker_or_cached_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            base=Path(directory);pdf=base/'inputs/pdf/source.pdf';pdf.parent.mkdir(parents=True);pdf.write_bytes(b'changed')
            source={'problem_id':'first','role':'editorial','pdf_path':'inputs/pdf/source.pdf','pdf_sha256':'0'*64,'index':'E1'}
            save(base/'items/first.json',{'source':source,'status':'conversion-exception'})
            with patch.object(queue.cpu,'run') as worker,self.assertRaises(ValueError):
                queue.process_task(base,source,Path('/worker'),300)
            worker.assert_not_called()


if __name__=='__main__':unittest.main()
