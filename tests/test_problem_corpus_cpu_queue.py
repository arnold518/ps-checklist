"""An unattended queue resumes checked drafts and holds integrity failures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from scripts import problem_corpus_cpu_queue as queue
from scripts.problem_corpus_pipeline import save,sha

class CPUQueueTests(unittest.TestCase):
    def task(self,base):
        path=base/'inputs/pdf/A.pdf';path.parent.mkdir(parents=True);path.write_bytes(b'nativePDF')
        return {'index':'A','problem_id':'example','pdf_path':'inputs/pdf/A.pdf','pdf_sha256':sha(path)}

    def test_conversion_failure_is_retained_without_automatic_retry(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);source=self.task(base)
            with patch.object(queue.cpu,'run',side_effect=TimeoutError('budget exceeded')) as run:
                first=queue.process_task(base,source,Path('/marker'),2)
                self.assertEqual(first['status'],'conversion-exception')
                self.assertEqual(queue.process_task(base,source,Path('/marker'),2),first)
                self.assertEqual(run.call_count,1)

    def test_shared_failed_PDF_is_bound_to_the_next_identity(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);source=self.task(base)
            with patch.object(queue.cpu,'run',side_effect=RuntimeError('converter failure')) as run:
                queue.process_task(base,source,Path('/marker'),2)
                second={**source,'problem_id':'another-task','index':'B'}
                result=queue.process_task(base,second,Path('/marker'),2)
                self.assertEqual(result['source'],second)
                self.assertEqual(result['conversion_origin'],source)
                self.assertTrue(result['same_PDF_failure_reused'])
                self.assertEqual(run.call_count,1)

    def test_source_tampering_stops_before_the_worker(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);source=self.task(base);(base/source['pdf_path']).write_bytes(b'changed')
            with patch.object(queue.cpu,'run') as run,self.assertRaisesRegex(ValueError,'source PDF changed'):
                queue.process_task(base,source,Path('/marker'),2)
            run.assert_not_called()

    def test_cached_task_is_revalidated_and_corruption_is_fatal(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);source=self.task(base)
            save(base/'items/example.json',{'status':'draft-complete','source':source,'result':{'artifact_root':'cache/key','profile':{'pinned':True}}})
            with patch.object(queue.cpu,'cached_result',side_effect=ValueError('modified artifact')),self.assertRaisesRegex(ValueError,'modified artifact'):
                queue.process_task(base,source,Path('/marker'),2)

    def test_unexpected_profile_failure_is_not_a_document_exception(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);source=self.task(base)
            with patch.object(queue.cpu,'run',side_effect=ValueError('profile changed')),self.assertRaisesRegex(ValueError,'profile changed'):
                queue.process_task(base,source,Path('/marker'),2)
            self.assertFalse((base/'items/example.json').exists())

    def test_drain_continues_after_a_document_exception_and_preserves_counts(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);marker=base/'marker';marker.touch()
            save(base/'queue.json',{'worker_sha256':sha(queue.ROOT/'scripts/problem_corpus_cpu_ocr.py'),
                'scheduler_sha256':sha(Path(queue.__file__)),'timeout_seconds':2,
                'records':[{'problem_id':'failed-document'},{'problem_id':'next-document'}]})
            with patch.object(queue,'gate',return_value=None),patch.object(queue,'process_task',side_effect=[
                    {'status':'conversion-exception'},{'status':'draft-complete'}]) as process:
                queue.drain(base,marker)
            state=queue.read_json(base/'state.json')
            self.assertEqual(process.call_count,2)
            self.assertEqual((state['drafts_complete'],state['conversion_exceptions']),(1,1))
            self.assertEqual(state['new_ready_roles'],0)
            self.assertEqual(state['status'],'queue-complete-awaiting-source-and-render-review')

    def test_checkpoint_gate_waits_and_rejects_an_unrelated_completed_snapshot(self):
        with TemporaryDirectory() as tmp:
            checkpoint=Path(tmp)/'checkpoint';job={'wait_for_checkpoint':str(checkpoint),'manifest_sha256':'expected'}
            self.assertEqual(queue.gate(job),'waiting-for-global-checkpoint')
            save(checkpoint/'batch-summary.json',{'status':'passed','manifest_sha256':'different'})
            with self.assertRaisesRegex(ValueError,'prerequisite checkpoint differs'):queue.gate(job)

    def test_low_disk_space_pauses_before_any_conversion(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);save(base/'checkpoint/batch-summary.json',{'status':'passed','manifest_sha256':'expected'})
            job={'wait_for_checkpoint':str(base/'checkpoint'),'manifest_sha256':'expected','corpus':str(base)}
            usage=type('Usage',(),{'free':1024**3})()
            with patch.object(queue.shutil,'disk_usage',return_value=usage):self.assertEqual(queue.gate(job),'waiting-for-disk-space')

if __name__=='__main__':unittest.main()
