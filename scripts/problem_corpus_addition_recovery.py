"""Freeze a completed source addition after exact contest counter validation.

The prepared exporter/checker and original guard remain immutable. Only one
missing editorial booklet may become verified in the order/coverage histograms.
Original completed reports are retained; export and checking are never replayed.
"""
from argparse import ArgumentParser
from collections import Counter
from pathlib import Path
import copy,gzip,json,sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import problem_corpus_addition as addition
from scripts.export_problem_corpus import read_json,write_file
from scripts.problem_corpus_merge import global_writer,process_alive,runtime,state
from scripts.problem_corpus_pipeline import save,sha

FIELDS={'contest_pdf_order':'order_status','contest_pdf_coverage':'coverage_status'}

def reviewed_report(plan,old,fresh,before,after):
    cid=plan['contest_id'];left=before['contests'];right=after['contests']
    if left.keys()!=right.keys():raise ValueError('Contest identities changed.')
    for key in left:
        if key!=cid and left[key]!=right[key]:raise ValueError('An unrelated contest changed.')
    a,b=left[cid],right[cid]
    if ({k:v for k,v in a.items() if k!='materials'}!={k:v for k,v in b.items() if k!='materials'}
            or a['materials']['statement']!=b['materials']['statement']):
        raise ValueError('Contest identity or statement materials changed.')
    previous,current=a['materials']['editorial'],b['materials']['editorial']
    if (previous['pdf'] is not None or current['pdf'] is None or current['pdf']['kind']!='archived'
            or current['pdf']['sha256'] not in plan['archive_installs']):
        raise ValueError('Recovery needs exactly the prepared missing native editorial booklet.')
    adjusted=copy.deepcopy(old);records=[]
    for field,status_key in FIELDS.items():
        if previous[status_key]!='missing' or current[status_key]!='verified':
            raise ValueError('Only a missing-to-verified native booklet is supported.')
        histograms=[]
        for contests in (left,right):
            counts=Counter(material[status_key] for contest in contests.values() for material in contest['materials'].values())
            if set(counts)-{'verified','unverified','missing'}:raise ValueError('Unknown contest verification state.')
            histograms.append({key:counts[key] for key in ('verified','unverified','missing')})
        start,end=histograms
        expected={**start,'verified':start['verified']+1,'missing':start['missing']-1}
        if end!=expected or old.get(field)!=start or fresh.get(field)!=end:
            raise ValueError('Contest counter changes do not match the exact manifest transition.')
        adjusted[field]=end;records.append({'field':field,'before':start,'after':end})
    diagnostic=addition.validate_report(plan,adjusted,fresh)
    return {'status':'passed','contest_id':cid,'records':records,'all_other_fresh_report_fields_unchanged':True,
            'original_diagnostic_guard':diagnostic,'original_raw_reports_preserved':True,
            'global_export_or_check_repeated':False}

def recover(work):
    work=Path(work).resolve();plan=read_json(work/'plan.json');corpus=Path(plan['corpus']);previous=Path(plan['previous_checkpoint'])
    with global_writer(work,corpus):
        if (corpus/'checkpoints'/plan['checkpoint_name']).exists():raise ValueError('This recovery is already frozen.')
        state(work,'running','validate-completed-source-addition-contest-counters')
        for label in ('export','check'):
            process=read_json(runtime(work)/(label+'-process.json'))
            if process['status']!='complete' or process_alive(process['pid']):raise ValueError('Original workers must have completed and exited.')
        for name,digest in plan['script_sha256'].items():
            if sha(ROOT/name)!=digest:raise ValueError('Prepared code changed.')
        for name,digest in read_json(work/'prepared-inputs.json').items():
            if sha(work/name)!=digest:raise ValueError('Prepared evidence changed: '+name)
        for name,revision in plan['input_revisions'].items():
            if sha(ROOT/name)!=revision['after_sha256']:raise ValueError('Installed source input changed.')
        for name,digest in plan['source_installs'].items():
            if sha(ROOT/name)!=digest:raise ValueError('Approved statement input changed.')
        if sha(corpus/'manifest.json')!=plan['expected_manifest_sha256']:raise ValueError('Completed manifest changed.')
        if read_json(work/'export-completed.json')['manifest_sha256']!=plan['expected_manifest_sha256']:raise ValueError('Export binding changed.')
        completed=read_json(work/'check-completed.json');fresh=read_json(work/'global-verification.json')
        if (completed['manifest_sha256']!=plan['expected_manifest_sha256']
                or completed['report_sha256']!=sha(work/'global-verification.json')):raise ValueError('Completed check binding changed.')
        hashes=read_json(work/'baseline-markdown-sha256.json')
        changed={Path(name).stem for name,digest in hashes.items() if sha(corpus/'problems'/name)!=digest}
        if changed!=set(plan['target_ids']) or any((corpus/'problems'/(pid+'.md')).read_bytes()!=(work/'expected-markdown'/(pid+'.md')).read_bytes() for pid in changed):
            raise ValueError('Canonical Markdown differs from the exact approved scope.')
        before=json.loads(gzip.decompress((previous/'manifest.json.gz').read_bytes()));after=read_json(corpus/'manifest.json')
        report=reviewed_report(plan,read_json(previous/'verification.json'),fresh,before,after)
        evidence=work/'completed-check-counter-recovery'
        report.update(original_completed_check_sha256=sha(work/'global-verification.json'),
                      prepared_plan_sha256=sha(work/'plan.json'),implementation_sha256=sha(Path(__file__)))
        for name in ('scripts/problem_corpus_addition_recovery.py','tests/test_problem_corpus_addition_recovery.py'):
            write_file(evidence/'implementation'/name,(ROOT/name).read_bytes())
        save(evidence/'review.json',report)
        save(work/'diagnostic-review.json',report['original_diagnostic_guard'])
        proof=copy.deepcopy(fresh)
        proof['native_source_addition_counter_recovery']={'path':str((evidence/'review.json').relative_to(corpus)),'sha256':sha(evidence/'review.json')}
        state(work,'running','freeze-completed-and-counter-validated-source-addition')
        checkpoint=addition.freeze(work,plan,proof)
        state(work,'complete','source-addition-verified-and-frozen',checkpoint=str(checkpoint))
        print(str(checkpoint),flush=True)

def main():
    parser=ArgumentParser(description=__doc__);parser.add_argument('--work',type=Path,required=True)
    recover(parser.parse_args().work)

if __name__=='__main__':main()
