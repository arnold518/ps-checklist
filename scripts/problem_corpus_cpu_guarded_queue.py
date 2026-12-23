"""Drain frozen partial-draft tasks through the benchmarked guarded CPU worker.

The queue waits for its exact verified corpus checkpoint and pauses between
documents for global writers. It never installs or approves Markdown. Original
conversion failures stay explicit and never trigger an automatic retry.
"""
from argparse import ArgumentParser
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from scripts import problem_corpus_cpu_retry as cpu
from scripts.problem_corpus_cpu_queue import gate
from scripts.export_problem_corpus import read_json
from scripts.problem_corpus_pipeline import save,sha,single_writer


def process_task(base,source,marker,timeout):
    pdf=base/source['pdf_path']
    if not pdf.resolve().is_relative_to(base/'inputs/pdf') or sha(pdf)!=source['pdf_sha256']:
        raise ValueError('Frozen CPU source bytes or path changed.')
    output=base/'drafts';receipt=base/'items'/(source['problem_id']+'.json')
    if receipt.exists():
        old=read_json(receipt)
        if old['source']!=source:raise ValueError('A CPU task identity changed.')
        if old['status']=='draft-complete':
            result=old['result'];cpu.cached_result(output/result['artifact_root'],output,source,result['profile'])
        elif old['status']!='conversion-exception':raise ValueError('A CPU task has an unrecognized receipt.')
        return old
    shared=base/'failures'/(source['pdf_sha256']+'.json')
    if shared.exists():
        prior=read_json(shared)
        if prior['source']['pdf_sha256']!=source['pdf_sha256']:raise ValueError('A shared failure source changed.')
        result={**prior,'source':source,'conversion_origin':prior['source'],'same_PDF_failure_reused':True}
        save(receipt,result);return result
    task=base/'current-task.json';save(task,{'schema_version':1,'records':[source]})
    try:
        cpu.run(task,marker,output,timeout=timeout)
    except (RuntimeError,TimeoutError) as error:
        if sha(pdf)!=source['pdf_sha256']:raise ValueError('Failed CPU source changed.') from error
        result={'status':'conversion-exception','source':source,'exception':str(error),
            'new_ready_roles':0,'API_calls':0,'automatic_retry':False}
        save(shared,result)
    else:
        records=read_json(output/'report.json')['records']
        if len(records)!=1:raise ValueError('A one-PDF worker returned a different result count.')
        result={'status':'draft-complete','source':source,'result':records[0],'new_ready_roles':0,'API_calls':0}
    save(receipt,result);return result


def drain(base,marker,*,stop_after=None,wait_seconds=15):
    base=Path(base).resolve();marker=Path(marker).absolute()
    corpus=ROOT/'storage/output/problem-corpus'
    if base.is_relative_to(corpus) or corpus.is_relative_to(base) or base.is_relative_to(ROOT/'raw'):
        raise ValueError('Use an isolated frozen draft queue.')
    job=read_json(base/'queue.json')
    if (sha(base/'queue.json')!=read_json(base/'launch.json')['queue_sha256']
            or job['worker_sha256']!=sha(ROOT/'scripts/problem_corpus_cpu_retry.py')
            or job['bootstrap_sha256']!=sha(ROOT/'scripts/problem_corpus_marker_bootstrap.py')
            or job['scheduler_sha256']!=sha(Path(__file__))):
        raise ValueError('A frozen queue or benchmarked implementation changed.')
    if not marker.is_file() or len({r['problem_id'] for r in job['records']})!=len(job['records']):
        raise ValueError('Missing CPU environment or duplicate queue identities.')
    with single_writer(base):
        done=failed=0;start=time.monotonic()
        def state(status,**extra):
            save(base/'state.json',{'status':status,'pid':os.getpid(),'tasks':len(job['records']),
                'drafts_complete':done,'conversion_exceptions':failed,'new_ready_roles':0,
                'canonical_writes':0,'API_calls':0,'time':datetime.now(timezone.utc).isoformat(),
                'elapsed_seconds':time.monotonic()-start,**extra})
        try:
            for source in job['records']:
                while True:
                    if (base/'STOP').exists():state('paused-by-STOP-file');return
                    reason=gate(job)
                    if reason is None:break
                    state(reason);time.sleep(wait_seconds)
                state('running',problem_id=source['problem_id'])
                result=process_task(base,source,marker,job['timeout_seconds'])
                if result['status']=='draft-complete':done+=1
                else:failed+=1
                state('running',last_problem_id=source['problem_id'])
                if stop_after is not None and done+failed>=stop_after:
                    state('bounded-run-complete');return
            state('queue-complete-awaiting-source-and-render-review')
        except BaseException as error:
            state('stopped-requires-inspection',exception=str(error));raise


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--queue',type=Path,required=True)
    parser.add_argument('--marker',type=Path,required=True)
    parser.add_argument('--stop-after',type=int)
    args=parser.parse_args();os.nice(10)
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    drain(args.queue,args.marker,stop_after=args.stop_after)


if __name__=='__main__':main()
