"""Drain an isolated PDF draft queue using one local CPU worker.

This scheduler never approves or installs Markdown. Each task has an atomic
receipt, integrity failures stop the queue, and conversion failures remain
separate exceptions while later documents continue. STOP pauses after a PDF.
"""
from argparse import ArgumentParser
from datetime import datetime,timezone
import fcntl
import os
from pathlib import Path
import shutil
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import problem_corpus_cpu_ocr as cpu
from scripts.export_problem_corpus import read_json
from scripts.problem_corpus_pipeline import save,sha,single_writer


def gate(job):
    checkpoint=Path(job['wait_for_checkpoint'])
    if not (checkpoint/'batch-summary.json').exists():return 'waiting-for-global-checkpoint'
    summary=read_json(checkpoint/'batch-summary.json')
    if summary.get('status')!='passed' or summary.get('manifest_sha256')!=job['manifest_sha256']:
        raise ValueError('The completed prerequisite checkpoint differs from the queue snapshot.')
    corpus=Path(job['corpus'])
    # Probe between documents; do not hold the corpus lock during conversion.
    with (corpus/'.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:return 'waiting-for-global-writer'
    if shutil.disk_usage(corpus).free<2*1024**3:return 'waiting-for-disk-space'
    available=next(int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemAvailable:'))
    return 'waiting-for-memory' if available<job['minimum_available_KiB'] else None


def process_task(base,source,marker,timeout):
    pdf=base/source['pdf_path'];assert pdf.resolve().is_relative_to(base/'inputs/pdf')
    if sha(pdf)!=source['pdf_sha256']:raise ValueError('A queued source PDF changed.')
    output=base/'drafts';receipt=base/'items'/(source['problem_id']+'.json')
    if receipt.exists():
        old=read_json(receipt)
        if old['source']!=source:raise ValueError('A queue task identity/source changed.')
        if old['status']=='draft-complete':
            result=old['result'];cpu.cached_result(output/result['artifact_root'],output,source,result['profile'])
        elif old['status']!='conversion-exception':raise ValueError('An unrecognized task receipt cannot be skipped.')
        return old
    shared_failure=base/'failures'/(source['pdf_sha256']+'.json')
    if shared_failure.exists():
        previous=read_json(shared_failure)
        if previous['source']['pdf_sha256']!=source['pdf_sha256']:raise ValueError('A shared failure source changed.')
        result={**previous,'source':source,'conversion_origin':previous['source'],'same_PDF_failure_reused':True}
        save(receipt,result);return result
    task=base/'current-task.json';save(task,{'schema_version':1,'records':[source]})
    # Only conversion/time failures are recoverable. Source/cache/profile
    # integrity errors require inspection and stop unattended processing.
    try:
        cpu.run(task,marker,output,timeout=timeout)
    except (RuntimeError,TimeoutError) as error:
        if sha(pdf)!=source['pdf_sha256']:raise ValueError('Source PDF changed during a failed conversion.') from error
        result={'status':'conversion-exception','source':source,'exception':str(error),
                'new_ready_roles':0,'API_calls':0,'automatic_retry':False}
        save(shared_failure,result)
    else:
        rows=read_json(output/'report.json')['records'];assert len(rows)==1
        result={'status':'draft-complete','source':source,'result':rows[0],'new_ready_roles':0,'API_calls':0}
    save(receipt,result)
    return result


def drain(base,marker,*,stop_after=None,wait_seconds=15):
    base=base.resolve();corpus=ROOT/'storage/output/problem-corpus'
    if base.is_relative_to(corpus) or corpus.is_relative_to(base) or base.is_relative_to(ROOT/'raw'):
        raise ValueError('Use an isolated queue outside canonical and raw inputs.')
    job=read_json(base/'queue.json')
    if (sha(ROOT/'scripts/problem_corpus_cpu_ocr.py')!=job['worker_sha256']
            or sha(Path(__file__))!=job['scheduler_sha256']):
        raise ValueError('Queued implementation changed; inspect before resuming.')
    if len({r['problem_id'] for r in job['records']})!=len(job['records']):raise ValueError('Duplicate queued identities.')
    if not marker.is_file():raise ValueError('The pinned local OCR environment is unavailable.')
    with single_writer(base):
        done=failed=0;started=time.monotonic()
        def state(status,**extra):
            save(base/'state.json',{'status':status,'pid':os.getpid(),'tasks':len(job['records']),
                 'drafts_complete':done,'conversion_exceptions':failed,'new_ready_roles':0,'canonical_writes':0,'API_calls':0,
                 'time':datetime.now(timezone.utc).isoformat(),'elapsed_seconds':time.monotonic()-started,**extra})
        try:
            for source in job['records']:
                while True:
                    if (base/'STOP').exists():state('paused-by-STOP-file');return
                    reason=gate(job)
                    if reason is None:break
                    state(reason);time.sleep(wait_seconds)
                state('running',problem_id=source['problem_id'])
                receipt=process_task(base,source,marker,job['timeout_seconds'])
                if receipt['status']=='draft-complete':done+=1
                else:failed+=1
                state('running',last_problem_id=source['problem_id'])
                if stop_after is not None and done+failed>=stop_after:state('bounded-run-complete');return
            state('queue-complete-awaiting-source-and-render-review')
        except BaseException as error:
            state('stopped-requires-inspection',exception=str(error));raise


def main():
    p=ArgumentParser(description=__doc__);p.add_argument('--queue',type=Path,required=True)
    p.add_argument('--marker',type=Path,required=True);p.add_argument('--stop-after',type=int)
    a=p.parse_args();os.nice(10)
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    drain(a.queue,a.marker.absolute(),stop_after=a.stop_after)

if __name__=='__main__':main()
