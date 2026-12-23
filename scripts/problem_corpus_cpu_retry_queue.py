"""Wait for the original CPU queue, benchmark the guard, then retry known failures.

Original source files, failure receipts and drafts remain unchanged. One normal
control and two failed PDFs must pass before the remaining known failures run.
The worker only creates partial drafts and native fallback evidence.
"""
from argparse import ArgumentParser
from datetime import datetime,timezone
from pathlib import Path
import json,os,re,sys,time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import fitz
from scripts import problem_corpus_cpu_retry as worker
from scripts.export_problem_corpus import read_json,write_file
from scripts.problem_corpus_cpu_queue import gate
from scripts.problem_corpus_pipeline import save,sha,single_writer


def live_original(queue,pid):
    path=Path('/proc',str(pid),'cmdline')
    try:command=path.read_bytes()
    except (FileNotFoundError,ProcessLookupError):return False
    return b'problem_corpus_cpu_queue.py' in command and str(queue).encode() in command


def prepare_tasks(queue,output):
    job=read_json(queue/'queue.json')
    if sha(queue/'queue.json')!=read_json(queue/'launch.json')['queue_sha256']:
        raise ValueError('The original frozen queue changed.')
    failures=[];unhandled=[];control=None
    for source in job['records']:
        path=queue/'items'/(source['problem_id']+'.json');receipt=read_json(path)
        if receipt['source']!=source:raise ValueError('An original queue task changed.')
        if receipt['status']=='draft-complete' and control is None:
            original=queue/'drafts'/receipt['result']['artifact_root']
            worker.cached_result(original,queue/'drafts',source,receipt['result']['profile'])
            with fitz.open(queue/source['pdf_path']) as document:
                if len(document)==1 and len(document[0].get_text().strip())>500:
                    control={'source':source,'original_markdown_sha256':receipt['result']['output_sha256'][receipt['result']['markdown_path']],
                             'original_receipt_sha256':sha(path)}
        elif receipt['status']=='conversion-exception':
            match=re.search(r'; inspect (.+)',receipt['exception']);log=Path(match[1]) if match else None
            if log is not None and not log.resolve().is_relative_to((queue/'drafts').resolve()):
                raise ValueError('An original conversion log escaped its queue.')
            text=log.read_text(errors='replace')[-4000:] if log else ''
            if 'sectionheader.py' not in text or "TypeError: 'NoneType' object is not iterable" not in text:
                unhandled.append({'problem_id':source['problem_id'],'failure_receipt_sha256':sha(path)});continue
            failures.append({'source':source,'original_receipt_sha256':sha(path),'original_worker_log_sha256':sha(log)})
        elif receipt['status']!='draft-complete':raise ValueError('The original queue has an incomplete task receipt.')
    if not control or not 2<=len(failures)<=100:raise ValueError('The retry benchmark needs one normal control and two to one hundred known failures.')
    blank=None;graphic=None
    for row in failures:
        with fitz.open(queue/row['source']['pdf_path']) as document:
            for page in document:
                if not page.get_text().strip():
                    if not page.get_image_info() and not page.get_drawings() and blank is None:blank=row
                    elif (page.get_image_info() or page.get_drawings()) and graphic is None:graphic=row
    if blank is None or graphic is None or blank==graphic:
        raise ValueError('Distinct blank-page and nontext-graphic failure controls are required.')
    selected=[control,blank,graphic]+[row for row in failures if row not in (blank,graphic)]
    for row in selected:
        source=row['source'];relative=Path(source['pdf_path']);pdf=(queue/relative).resolve();destination=output/relative
        if relative.is_absolute() or '..' in relative.parts or not pdf.is_relative_to((queue/'inputs/pdf').resolve()):
            raise ValueError('An original source PDF escaped its frozen input directory.')
        if sha(pdf)!=source['pdf_sha256']:raise ValueError('A queued source PDF changed.')
        if destination.exists():
            if sha(destination)!=source['pdf_sha256']:raise ValueError('A retained retry source changed.')
        else:write_file(destination,pdf.read_bytes())
    (output/'tmp').mkdir(exist_ok=True)
    models=output/'models'
    if not models.exists():models.symlink_to((queue/'models').resolve(),target_is_directory=True)
    if models.resolve()!=(queue/'models').resolve():raise ValueError('The retry model cache differs from the original offline cache.')
    result={'control':control,'blank_page_pilot':blank,'graphic_page_pilot':graphic,'failures':failures,'unhandled_failures':unhandled,
            'original_queue_sha256':sha(queue/'queue.json'),'original_queue_worker_sha256':job['worker_sha256'],
            'original_queue_scheduler_sha256':job['scheduler_sha256'],'new_ready_roles':0,'API_calls':0}
    path=output/'frozen-tasks.json'
    if path.exists() and read_json(path)!=result:raise ValueError('Previously frozen retry inputs changed.')
    save(path,result);return result


def run_one(output,row,marker):
    source=row['source'];path=output/'items'/(source['problem_id']+'.json')
    if path.exists():
        existing=read_json(path)
        if existing['source']!=source:raise ValueError('A retry task receipt changed its source identity.')
        if existing['status']=='conversion-exception':
            if sha(output/source['pdf_path'])!=source['pdf_sha256']:raise ValueError('A failed retry source changed.')
            return existing
    task=output/'current-task.json';save(task,{'schema_version':1,'records':[source]})
    worker.run(task,marker,output/'drafts',timeout=300)
    result=read_json(output/'drafts/report.json')['records'][0]
    folder=output/'drafts'/result['artifact_root']
    evidence=read_json(folder/'converted/native-page-preservation.json')
    receipt={'status':'guarded-CPU-draft-complete-awaiting-review','source':source,'result':result,
             'original_failure_or_control_receipt_sha256':row['original_receipt_sha256'],
             'native_page_preservation_sha256':sha(folder/'converted/native-page-preservation.json'),
             'native_nonblank_fallback_pages':sum('native_SVG' in page for page in evidence['heading_guard_pages']),
             'new_ready_roles':0,'API_calls':0}
    save(path,receipt);return receipt


def drain(queue,output,marker):
    queue,output=queue.resolve(),output.resolve();config=read_json(output/'inputs.json')
    if (output.is_relative_to(queue) or queue.is_relative_to(output) or output.is_relative_to(ROOT/'raw')
            or output.is_relative_to(ROOT/'storage/output/problem-corpus')):
        raise ValueError('The retry queue needs isolated output.')
    with single_writer(output):
        def state(status,**fields):save(output/'state.json',{'status':status,'pid':os.getpid(),'time':datetime.now(timezone.utc).isoformat(),
            'new_ready_roles':0,'canonical_writes':0,'API_calls':0,**fields})
        try:
            for name,digest in config['scripts'].items():
                if sha(ROOT/name)!=digest:raise ValueError('A reviewed retry implementation changed: '+name)
            original_pid=read_json(queue/'launch.json')['pid']
            while True:
                current=read_json(queue/'state.json')
                if current['status']=='queue-complete-awaiting-source-and-render-review':
                    if not live_original(queue,original_pid):break
                    state('waiting-for-original-worker-exit',original_pid=original_pid);time.sleep(15);continue
                if not live_original(queue,original_pid) or current['status']=='stopped-requires-inspection':
                    if read_json(queue/'state.json')['status']=='queue-complete-awaiting-source-and-render-review':continue
                    raise ValueError('The original CPU queue stopped before complete task receipts were available.')
                state('waiting-for-original-CPU-queue',original_pid=original_pid,original_status=current['status'],drafts_complete=current['drafts_complete']);time.sleep(15)
            prepared=prepare_tasks(queue,output);job=read_json(queue/'queue.json')
            pilots=[prepared['control'],prepared['blank_page_pilot'],prepared['graphic_page_pilot']]
            def convert(row,phase):
                while reason:=gate(job):state(reason,phase=phase);time.sleep(15)
                state('running',phase=phase,problem_id=row['source']['problem_id'])
                return run_one(output,row,marker)
            pilot_results=[convert(row,'bounded-three-PDF-backend-benchmark') for row in pilots]
            control=pilot_results[0]['result']
            if control['output_sha256'][control['markdown_path']]!=prepared['control']['original_markdown_sha256']:
                raise ValueError('The ordinary control Markdown changed under the new backend profile.')
            benchmark={'status':'three-PDF-guard-benchmark-passed','normal_control_raw_Markdown_unchanged':True,
                       'blank_and_graphic_source_pages_retained':True,'records':pilot_results,'model_references_passed_to_converter':False,
                       'new_ready_roles':0,'API_calls':0}
            save(output/'pilot-benchmark.json',benchmark)
            results=pilot_results[1:]
            failures=[]
            for row in prepared['failures']:
                if row in pilots[1:]:continue
                try:result=convert(row,'known-heading-failure-recovery')
                except (RuntimeError,TimeoutError) as error:
                    source=row['source']
                    if sha(output/source['pdf_path'])!=source['pdf_sha256']:raise ValueError('A retry source changed during conversion failure.') from error
                    result={'status':'conversion-exception','source':source,'exception':str(error),
                            'original_failure_or_control_receipt_sha256':row['original_receipt_sha256'],
                            'automatic_retry':False,'new_ready_roles':0,'API_calls':0}
                    save(output/'items'/(source['problem_id']+'.json'),result)
                (failures if result['status']=='conversion-exception' else results).append(result)
            save(output/'report.json',{'status':'known-heading-failure-retries-complete-awaiting-fidelity-review','records':results,
                'recovered_conversion_attempts':len(results),'original_queue_and_failures_unchanged':True,
                'unhandled_original_failures':prepared['unhandled_failures'],'retry_conversion_exceptions':failures,
                'native_nonblank_fallback_pages':sum(row['native_nonblank_fallback_pages'] for row in results),
                'all_original_PDFs_and_page_maps_retained':True,'new_ready_roles':0,'canonical_writes':0,'API_calls':0})
            state('retry-drafts-complete-awaiting-source-and-render-review',recovered_conversion_attempts=len(results),retry_conversion_exceptions=len(failures))
        except BaseException as error:
            state('stopped-requires-inspection',exception=str(error));raise


def main():
    parser=ArgumentParser(description=__doc__)
    for name in ('queue','output','marker'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();os.nice(10);drain(args.queue,args.output,args.marker.absolute())

if __name__=='__main__':main()
