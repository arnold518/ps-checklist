"""Run bounded local CPU OCR from pinned PDFs into isolated, unapproved drafts.

No reference Markdown is passed to Marker. The selected backend is fast/ONNX;
external LLM correction and API providers are never enabled by this runner.
"""
from argparse import ArgumentParser
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.export_problem_corpus import read_json
from scripts.problem_corpus_pipeline import save, sha, single_writer


def cached_result(folder,output,source,profile):
    """Reuse conversion bytes while binding each report row to its current task."""
    result=read_json(folder/'complete.json')
    if (result.get('source_pdf_sha256')!=source['pdf_sha256'] or result.get('profile')!=profile
            or result.get('status')!='partial' or result.get('API_calls')!=0
            or result.get('gold_passed_to_converter') is not False
            or result.get('readiness_requires_separate_fidelity_validation') is not True
            or result.get('artifact_root')!=str(folder.relative_to(output))):
        raise ValueError('Cached OCR receipt has a different source, profile or review boundary.')
    artifacts=result['output_sha256']
    if not artifacts or [name for name in artifacts if name.endswith('.md')]!=[result['markdown_path']]:
        raise ValueError('Cached OCR output must retain exactly one Markdown candidate.')
    for name,digest in artifacts.items():
        relative=Path(name);path=folder/relative
        if (relative.is_absolute() or '..' in relative.parts
                or not relative.parts or relative.parts[0]!='converted'
                or not path.resolve().is_relative_to((folder/'converted').resolve())
                or sha(path)!=digest):
            raise ValueError('Cached OCR output escaped its artifact directory or changed bytes.')
    return {**result,'index':source['index'],'problem_id':source['problem_id'],'cache_hit':True,
            'conversion_origin':{'index':result['index'],'problem_id':result['problem_id']},
            'current_task_identity_rebound':result['index']!=source['index'] or result['problem_id']!=source['problem_id']}


def run(batch_path, marker, output, timeout=300, force_ocr=False):
    batch_path,output=batch_path.resolve(),output.resolve()
    marker=marker.absolute()  # Retain the virtual environment executable path.
    corpus=(ROOT/'storage/output/problem-corpus').resolve()
    if output.is_relative_to(corpus) or output.is_relative_to(ROOT/'raw'):
        raise ValueError('OCR candidates must stay outside canonical/frozen corpus and raw inputs.')
    batch=read_json(batch_path);base=batch_path.parent
    if not 1<=len(batch['records'])<=20 or not 1<=timeout<=900:
        raise ValueError('Use a bounded pilot of at most twenty PDFs and 900 seconds per PDF.')
    files=[]
    for row in batch['records']:
        pdf=(base/row['pdf_path']).resolve()
        if not pdf.is_relative_to(base/'inputs/pdf') or sha(pdf)!=row['pdf_sha256']:
            raise ValueError('A PDF input escaped its source directory or changed bytes.')
        files.append((row,pdf))
    version=subprocess.run([str(marker.parent/'python'),'-c',
        'import importlib.metadata; print(importlib.metadata.version("marker-pdf"))'],
        check=True,capture_output=True,text=True,timeout=30).stdout.strip()
    if version!='2.2.1':raise ValueError('Re-benchmark before changing the pinned Marker version.')
    env={**os.environ,'TORCH_DEVICE':'cpu','CUDA_VISIBLE_DEVICES':'','OMP_NUM_THREADS':'2',
         'OPENBLAS_NUM_THREADS':'2','MKL_NUM_THREADS':'2','HF_HOME':str(base/'models/huggingface'),
         'XDG_CACHE_HOME':str(base/'models/cache'),'PYTHONDONTWRITEBYTECODE':'1',
         'TMPDIR':str(base/'tmp')}
    for key in ('OPENAI_API_KEY','ANTHROPIC_API_KEY','GOOGLE_API_KEY','GEMINI_API_KEY','DATALAB_API_KEY'):
        env.pop(key,None)
    profile={'package':'marker-pdf=='+version,'mode':'fast','force_ocr':force_ocr,'ocr_inline_math':True,
             'keep_headers_footers':True,'external_LLM_correction':False,'worker_sha256':sha(Path(__file__))}
    with single_writer(output):
        rows=[]
        for source,pdf in files:
            key=hashlib.sha256(json.dumps({'pdf_sha256':source['pdf_sha256'],**profile},sort_keys=True).encode()).hexdigest()
            folder=output/'cache'/key;complete=folder/'complete.json'
            if complete.exists():
                rows.append(cached_result(folder,output,source,profile));continue
            if folder.exists():
                raise ValueError('An incomplete OCR attempt is retained; inspect it before resuming.')
            folder.mkdir(parents=True)
            argv=[str(marker),str(pdf),'--mode','fast','--keep_headers_footers',
                  '--ocr_inline_math','True','--pdftext_workers','1',
                  '--output_format','markdown','--output_dir',str(folder/'converted')]
            if force_ocr:argv.append('--force_ocr')
            started=time.monotonic();peak=0
            with (folder/'worker.log').open('ab') as log:
                child=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                       env=env,start_new_session=True)
                receipt={'pid':child.pid,'command':argv,'source_pdf_sha256':source['pdf_sha256'],
                         'gold_passed_to_converter':False,'profile':profile,'status':'running'}
                save(folder/'process.json',receipt)
                save(output/'state.json',{'status':'running','index':source['index'],'child_pid':child.pid,
                                         'time':datetime.now(timezone.utc).isoformat()})
                try:
                    while child.poll() is None:
                        status=Path('/proc',str(child.pid),'status')
                        if status.exists():
                            for line in status.read_text().splitlines():
                                if line.startswith('VmHWM:'):peak=max(peak,int(line.split()[1]))
                        if time.monotonic()-started>timeout:
                            os.killpg(child.pid,signal.SIGTERM)
                            try:child.wait(timeout=10)
                            except subprocess.TimeoutExpired:
                                os.killpg(child.pid,signal.SIGKILL);child.wait()
                            raise TimeoutError('CPU OCR exceeded its per-PDF budget.')
                        try:child.wait(timeout=1)
                        except subprocess.TimeoutExpired:pass
                    if child.returncode:raise RuntimeError('CPU OCR exited '+str(child.returncode)+'; inspect '+str(folder/'worker.log'))
                except BaseException as error:
                    if child.poll() is None:
                        os.killpg(child.pid,signal.SIGTERM)
                        try:child.wait(timeout=10)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid,signal.SIGKILL);child.wait()
                    save(folder/'process.json',{**receipt,'status':'failed','error':str(error),
                         'elapsed_seconds':time.monotonic()-started,'peak_worker_RSS_KiB':peak})
                    save(output/'state.json',{'status':'failed','index':source['index'],'error':str(error)})
                    raise
            if sha(pdf)!=source['pdf_sha256']:raise ValueError('Source PDF changed during OCR.')
            artifacts={str(p.relative_to(folder)):sha(p) for p in (folder/'converted').rglob('*') if p.is_file()}
            markdown=[name for name in artifacts if name.endswith('.md')]
            if len(markdown)!=1:raise ValueError('CPU OCR did not produce exactly one Markdown candidate.')
            result={'index':source['index'],'problem_id':source['problem_id'],'status':'partial',
                    'source_pdf_sha256':source['pdf_sha256'],'profile':profile,
                    'elapsed_seconds':time.monotonic()-started,'peak_worker_RSS_KiB':peak,
                    'artifact_root':str(folder.relative_to(output)),'markdown_path':markdown[0],
                    'output_sha256':artifacts,'gold_passed_to_converter':False,'API_calls':0,
                    'readiness_requires_separate_fidelity_validation':True}
            save(complete,result);save(folder/'process.json',{**receipt,'status':'complete','exit_code':0})
            rows.append({**result,'cache_hit':False})
        report={'status':'local-CPU-OCR-drafts-complete-awaiting-fidelity-validation','records':rows,
                'canonical_writes':0,'new_ready_roles':0,'API_calls':0,'gold_passed_to_converter':False}
        save(output/'report.json',report);save(output/'state.json',{'status':'complete','drafts':len(rows),'new_ready_roles':0})
        print(json.dumps({'drafts':len(rows),'new_ready_roles':0,'API_calls':0}))


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--batch',type=Path,required=True)
    parser.add_argument('--marker',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--timeout',type=int,default=300)
    parser.add_argument('--force-ocr',action='store_true',help='Re-OCR all text instead of retaining native PDF text.')
    args=parser.parse_args();run(args.batch,args.marker,args.output,args.timeout,args.force_ocr)


if __name__=='__main__':main()
