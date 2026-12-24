"""Combine checked native PDF recovery and approved Markdown in one global job."""
from argparse import ArgumentParser
from datetime import datetime, timezone
import copy
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

from corpus.export_problem_corpus import DEFAULT_TRANSCRIPTIONS, json_text, read_json, write_file
from corpus.batches.problem_corpus_merge import (
    child, compare_diagnostics, counts, global_writer, images, merge_pdf_recovery,
    runtime, slots, state, validate_selector_delta, verify_archive,
)
from corpus.batches.problem_corpus_review_scope import preserve_scope, preserve_reviewed_figures
from corpus.batches.problem_corpus_checkpoint import freeze
from corpus.problem_corpus_pipeline import save, sha


def compose(baseline, pdf_scope, reviewed_before, reviewed_after, targets, pdf_role='editorial', *, review_after_native=False):
    if pdf_scope is None and review_after_native:
        raise ValueError('Markdown-only integration cannot claim a native recovery dependency.')
    pdf_ids=set(pdf_scope['problems']) if pdf_scope is not None else set()
    pdf_contests=set(pdf_scope['contests']) if pdf_scope is not None else set()
    review_ids=set(reviewed_before['problems'])
    if not review_after_native and (pdf_ids & review_ids or pdf_contests & set(reviewed_before['contests'])):
        raise ValueError('Combined scopes must have disjoint problem and contest ownership.')
    if review_after_native and (not review_ids<=pdf_ids
            or not reviewed_before['contests'].keys()<=pdf_scope['contests'].keys()
            or any(role!=pdf_role for pid,role in targets)):
        raise ValueError('Dependent Markdown approval must cover only recovered native roles.')
    result=merge_pdf_recovery(baseline,pdf_scope,pdf_role) if pdf_scope is not None else copy.deepcopy(baseline)
    review_base=result if review_after_native else baseline
    if (review_ids!=set(reviewed_after['problems'])
            or reviewed_before['contests']!=reviewed_after['contests']
            or any(review_base['problems'].get(p)!=reviewed_before['problems'][p] for p in review_ids)
            or any(review_base['contests'].get(c)!=v for c,v in reviewed_before['contests'].items())):
        raise ValueError('Reviewed scope baseline or contest metadata differs from the verified corpus.')
    members={m['problemId'] for c in reviewed_before['contests'].values() for m in c['problems']}
    if (members!=review_ids or not targets or not targets <= {
            (p,r) for p in review_ids for r in ('statement','editorial')} or
            any({m['contest_id'] for m in baseline['problems'][p]['memberships']}
                - reviewed_before['contests'].keys() for p in review_ids)):
        raise ValueError('Reviewed scope does not close over its complete memberships and targets.')
    allowed={'preferred_source','markdown_status','markdown_sources','assets','source_figures'}
    for pid in review_ids:
        a,b=reviewed_before['problems'][pid],reviewed_after['problems'][pid]
        if {k:v for k,v in a.items() if k!='materials'} != {k:v for k,v in b.items() if k!='materials'}:
            raise ValueError('Reviewed scope changed problem identity or root metadata.')
        for role in ('statement','editorial'):
            old,new=a['materials'][role],b['materials'][role]
            if (pid,role) not in targets:
                if old!=new:raise ValueError('Reviewed scope changed an unrelated role.')
            elif (old['markdown_status']=='ready' or new['markdown_status']!='ready'
                    or {k:v for k,v in old.items() if k not in allowed} != {
                        k:v for k,v in new.items() if k not in allowed}
                    or any(asset not in new['assets'] for asset in old['assets'])):
                raise ValueError('An approved role changed native sources, versions, PDF bytes or retained assets.')
            if (pid,role) in targets:
                preserve_reviewed_figures(old,new)
    result['problems'].update(copy.deepcopy(reviewed_after['problems']))
    result['contests'].update(copy.deepcopy(reviewed_after['contests']))
    result['counts']=counts(result)
    old_slots,new_slots=slots(baseline),slots(result)
    if (any(new_slots.get(k)!=v for k,v in old_slots.items())
            or not images(baseline)<=images(result)):
        raise ValueError('Combined scope changed an existing PDF slot or removed native artwork.')
    return result


def prepare(args):
    if args.pdf_work is None:
        return prepare_markdown_only(args)
    component=args.pdf_work.resolve();native=read_json(component/'plan.json')
    corpus,previous=Path(native['corpus']),Path(native['previous_checkpoint'])
    work,pilot,transcriptions=(p.resolve() for p in (args.work,args.review_pilot,args.transcriptions))
    if (work.exists() or not work.is_relative_to(corpus/'inputs')
            or Path(args.name).name!=args.name or args.name in ('.','..')):
        raise ValueError('Use a new corpus input folder and one checkpoint name.')
    old=read_json(previous/'batch-summary.json')
    if (old['status']!='passed' or sha(corpus/'manifest.json')!=old['manifest_sha256']
            or old['manifest_sha256']!=native['baseline_manifest_sha256']
            or (corpus/'verification-current.json').read_bytes()!=(previous/'verification.json').read_bytes()):
        raise ValueError('The native component does not bind the current verified baseline.')
    for name,h in native['script_sha256'].items():
        if sha(ROOT/name)!=h:raise ValueError('A checked native component implementation changed.')
    verify_archive(component/'native-staging.tar.gz',read_json(component/'native-staging-receipt.json'))
    approval=read_json(args.approval);targets={(r['problem_id'],r['role']) for r in approval['records']}
    before,after=read_json(pilot/'baseline-manifest.json'),read_json(pilot/'manifest.json')
    audit=read_json(pilot/'preservation-audit.json');checked=read_json(pilot/'verification.json')
    if (read_json(pilot/'check-completed.json')['report_sha256']!=sha(pilot/'verification.json')
            or read_json(pilot/'export-completed.json')['manifest_sha256']!=sha(pilot/'manifest.json')):
        raise ValueError('The approved scope completion receipts changed.')
    if (not audit['status'].endswith('passed') or audit['counts']!=after['counts']
            or checked['counts']!=after['counts'] or audit['approval_sha256']!=sha(args.approval)
            or audit['new_scoped_ready_roles']!=len(targets)):
        raise ValueError('The approved Markdown pilot lacks matching successful scope evidence.')
    preserve_scope(before,after,targets,pilot/'baseline-markdown',pilot,transcriptions)
    for row in approval['records']:
        prefix=transcriptions/'problems'/(row['problem_id']+'.'+row['role'])
        if sha(Path(str(prefix)+'.md'))!=row['markdown_sha256'] or sha(Path(str(prefix)+'.json'))!=row['review_sha256']:
            raise ValueError('Approved transcription bytes changed.')
    baseline=read_json(corpus/'manifest.json')
    native_expected=json.loads(gzip.decompress((component/'expected-manifest.json.gz').read_bytes()))
    if hashlib.sha256(json_text(native_expected).encode()).hexdigest()!=native['expected_manifest_sha256']:
        raise ValueError('The prepared native expected manifest changed.')
    pdf_scope={**native_expected,'problems':{p:native_expected['problems'][p] for p in native['target_ids']},
               'contests':{c:native_expected['contests'][c] for c in native['contest_ids']}}
    expected=compose(baseline,pdf_scope,before,after,targets,native['role'],review_after_native=args.review_after_native)
    del native_expected
    selector=ROOT/native['source_registry_revision']['path']
    if sha(selector)!=native['source_registry_revision']['before_sha256']:
        raise ValueError('Source selections changed after native preparation.')
    validate_selector_delta(read_json(selector),read_json(component/'source-selections-after.json'),
                            set(native['target_ids']),native['role'])
    pins=read_json(previous/'review-input-sha256.json')
    for name,h in pins.items():
        if sha(ROOT/name)!=h:raise ValueError('Previously pinned input changed: '+name)
    hashes=read_json(component/'baseline-markdown-sha256.json')
    if any(sha(corpus/'problems'/n)!=h for n,h in hashes.items()):
        raise ValueError('A baseline canonical Markdown file changed.')
    work.mkdir()
    shutil.copytree(component,work/'pdf-component',copy_function=shutil.copy2)
    write_file(work/'baseline-markdown-sha256.json',(component/'baseline-markdown-sha256.json').read_bytes())
    write_file(work/'expected-manifest.json.gz',gzip.compress(json_text(expected).encode(),mtime=0))
    write_file(work/'Markdown-approval.json',args.approval.read_bytes())
    save(work/'reviewed-scope-audit.json',audit);save(work/'reviewed-scope-verification.json',checked)
    save(work/'reviewed-before.json',before);save(work/'reviewed-after.json',after)
    installs={}
    for row in approval['records']:
        pid,role=row['problem_id'],row['role']
        prefix=Path('problems')/(pid+'.'+role)
        files=[Path(str(prefix)+'.md'),Path(str(prefix)+'.json')]
        review=read_json(transcriptions/Path(str(prefix)+'.json'))
        files.extend(Path('assets')/Path(a['path']).name for a in review['assets'])
        for relative in files:
            source=transcriptions/relative;destination=DEFAULT_TRANSCRIPTIONS/relative
            name=str(destination.relative_to(ROOT));fingerprint=sha(source)
            if destination.exists() and sha(destination)!=fingerprint:
                raise ValueError('An existing transcription/version needs an explicit reconciliation.')
            write_file(work/'install-files'/name,source.read_bytes());installs[name]=fingerprint
    ids=set(native['target_ids'])|{p for p,r in targets}
    for pid in ids:
        source=(pilot/'problems'/(pid+'.md') if pid in before['problems']
                else component/'pilot-markdown'/(pid+'.md'))
        write_file(work/'expected-markdown'/(pid+'.md'),source.read_bytes())
    scripts={name:sha(ROOT/name) for name in set(native['script_sha256'])|{
        'corpus/batches/problem_corpus_integrate.py','corpus/batches/problem_corpus_checkpoint.py',
        'corpus/batches/problem_corpus_review.py','corpus/batches/problem_corpus_review_scope.py',
        'tests/corpus/test_problem_corpus_integrate.py'}}
    for name in scripts:write_file(work/'implementation'/name,(ROOT/name).read_bytes())
    plan={'status':'prepared','corpus':str(corpus),'previous_checkpoint':str(previous),
        'checkpoint_name':args.name,'baseline_manifest_sha256':old['manifest_sha256'],
        'expected_manifest_sha256':hashlib.sha256(json_text(expected).encode()).hexdigest(),
        'target_ids':sorted(ids),'pdf_target_ids':native['target_ids'],
        'reviewed_targets':[{'problem_id':p,'role':r} for p,r in sorted(targets)],
        'review_after_native':args.review_after_native,
        'source_registry_revision':native['source_registry_revision'],'source_installs':installs,
        'objects':native['objects'],'script_sha256':scripts,'counts':expected['counts'],
        'new_pdf_slots':len(slots(expected)),'unique_pdf_payloads':len({p['sha256'] for p in slots(expected).values()}),
        'active_images':len(images(expected)),'prepared_at':datetime.now(timezone.utc).isoformat(),
        'full_goal_active':True,'full_goal_complete':False}
    save(work/'plan.json',plan)
    print('Prepared combined integration:',len(native['target_ids']),'native PDFs;',len(targets),'approved Markdown roles.',flush=True)


def prepare_markdown_only(args):
    """Require a checked closed scope, retaining every PDF and source selection."""
    if args.previous_checkpoint is None or args.review_after_native:
        raise ValueError('Markdown-only preparation needs its verified predecessor and no native dependency.')
    corpus,previous,pilot,work,transcriptions=(p.resolve() for p in (
        args.corpus,args.previous_checkpoint,args.review_pilot,args.work,args.transcriptions))
    if (work.exists() or not work.is_relative_to(corpus/'inputs')
            or Path(args.name).name!=args.name or args.name in ('.','..')):
        raise ValueError('Use a new corpus input folder and one checkpoint name.')
    old=read_json(previous/'batch-summary.json')
    if (old['status']!='passed' or sha(corpus/'manifest.json')!=old['manifest_sha256']
            or (corpus/'verification-current.json').read_bytes()!=(previous/'verification.json').read_bytes()):
        raise ValueError('The current corpus does not match its verified predecessor.')
    approval=read_json(args.approval)
    targets={(row['problem_id'],row['role']) for row in approval['records']}
    if not targets or len(targets)!=len(approval['records']):
        raise ValueError('Approved Markdown targets must be nonempty and unique.')
    before,after=read_json(pilot/'baseline-manifest.json'),read_json(pilot/'manifest.json')
    audit,checked=read_json(pilot/'preservation-audit.json'),read_json(pilot/'verification.json')
    prep=read_json(pilot/'preparation.json')
    if (approval['baseline_manifest_sha256']!=old['manifest_sha256']
            or prep['approval_sha256']!=sha(args.approval)
            or prep['exporter_sha256']!=sha(ROOT/'corpus/export_problem_corpus.py')
            or prep['checker_sha256']!=sha(ROOT/'corpus/check_problem_corpus.py')
            or prep['implementation_sha256']!=sha(ROOT/'corpus/batches/problem_corpus_review_scope.py')
            or read_json(pilot/'check-completed.json')['report_sha256']!=sha(pilot/'verification.json')
            or read_json(pilot/'export-completed.json')['manifest_sha256']!=sha(pilot/'manifest.json')
            or not audit['status'].endswith('passed') or audit['approval_sha256']!=sha(args.approval)
            or audit['new_scoped_ready_roles']!=len(targets)
            or audit['counts']!=after['counts'] or checked['counts']!=after['counts']):
        raise ValueError('Approved Markdown scope lacks matching current export/check evidence.')
    preserve_scope(before,after,targets,pilot/'baseline-markdown',pilot,transcriptions)
    baseline=read_json(corpus/'manifest.json')
    expected=compose(baseline,None,before,after,targets)
    selector=ROOT/'raw/audit/problem-corpus-sources.json'
    if (pilot/'inputs/source-selections.json').read_bytes()!=selector.read_bytes():
        raise ValueError('Markdown-only integration cannot change source selections.')
    pins=read_json(previous/'review-input-sha256.json')
    for name,h in pins.items():
        if sha(ROOT/name)!=h:raise ValueError('Previously pinned input changed: '+name)
    hashes=read_json(previous/'markdown-sha256.json')
    if set(hashes)!={p.name for p in (corpus/'problems').glob('*.md')} or any(
            sha(corpus/'problems'/name)!=h for name,h in hashes.items()):
        raise ValueError('Baseline canonical Markdown differs from the verified checkpoint.')
    installs={}
    # Validate the full install set before creating its immutable transaction.
    sources={}
    for row in approval['records']:
        prefix=Path('problems')/(row['problem_id']+'.'+row['role'])
        md,review_file=Path(str(prefix)+'.md'),Path(str(prefix)+'.json')
        if sha(transcriptions/md)!=row['markdown_sha256'] or sha(transcriptions/review_file)!=row['review_sha256']:
            raise ValueError('Approved Markdown or review bytes changed.')
        review=read_json(transcriptions/review_file)
        if review['status']!='ready':raise ValueError('An approved review is not ready.')
        files=[md,review_file]+[Path('assets')/Path(asset['path']).name for asset in review['assets']]
        for relative in files:
            source=transcriptions/relative;destination=DEFAULT_TRANSCRIPTIONS/relative
            name=str(destination.relative_to(ROOT));fingerprint=sha(source)
            if destination.exists() and sha(destination)!=fingerprint:
                raise ValueError('An existing transcription/version needs explicit reconciliation.')
            installs[name]=fingerprint;sources[name]=source
    work.mkdir()
    write_file(work/'baseline-markdown-sha256.json',(previous/'markdown-sha256.json').read_bytes())
    write_file(work/'expected-manifest.json.gz',gzip.compress(json_text(expected).encode(),mtime=0))
    write_file(work/'Markdown-approval.json',args.approval.read_bytes())
    write_file(work/'source-selections-unchanged.json',selector.read_bytes())
    save(work/'reviewed-scope-audit.json',audit);save(work/'reviewed-scope-verification.json',checked)
    save(work/'reviewed-before.json',before);save(work/'reviewed-after.json',after)
    for name,source in sources.items():write_file(work/'install-files'/name,source.read_bytes())
    ids={p for p,r in targets}
    for pid in ids:write_file(work/'expected-markdown'/(pid+'.md'),(pilot/'problems'/(pid+'.md')).read_bytes())
    names={'corpus/batches/problem_corpus_integrate.py','corpus/batches/problem_corpus_checkpoint.py',
        'corpus/batches/problem_corpus_review.py','corpus/batches/problem_corpus_review_scope.py',
        'corpus/batches/problem_corpus_review_render.py','corpus/batches/problem_corpus_editions.py',
        'tests/corpus/test_problem_corpus_integrate.py','tests/corpus/test_problem_corpus_editions.py'}
    scripts={name:sha(ROOT/name) for name in names}
    for name in scripts:write_file(work/'implementation'/name,(ROOT/name).read_bytes())
    revision={'path':str(selector.relative_to(ROOT)),'before_sha256':sha(selector),
              'after_sha256':sha(selector),'target_ids':[],'role':None,'changed':False}
    plan={'status':'prepared','mode':'markdown-only','corpus':str(corpus),'previous_checkpoint':str(previous),
        'checkpoint_name':args.name,'baseline_manifest_sha256':old['manifest_sha256'],
        'expected_manifest_sha256':hashlib.sha256(json_text(expected).encode()).hexdigest(),
        'target_ids':sorted(ids),'pdf_target_ids':[],
        'reviewed_targets':[{'problem_id':p,'role':r} for p,r in sorted(targets)],
        'review_after_native':False,'source_registry_revision':revision,'source_installs':installs,
        'objects':{},'script_sha256':scripts,'counts':expected['counts'],
        'new_pdf_slots':len(slots(expected)),'unique_pdf_payloads':len({p['sha256'] for p in slots(expected).values()}),
        'active_images':len(images(expected)),'prepared_at':datetime.now(timezone.utc).isoformat(),
        'full_goal_active':True,'full_goal_complete':False}
    save(work/'plan.json',plan)
    print('Prepared Markdown-only integration:',len(targets),'approved roles; every PDF and source selection retained.',flush=True)


def run(work):
    work=work.resolve();plan=read_json(work/'plan.json');corpus=Path(plan['corpus'])
    with global_writer(work,corpus):
        for name,h in plan['script_sha256'].items():
            if sha(ROOT/name)!=h:raise ValueError('Prepared execution code changed: '+name)
        checkpoint=corpus/'checkpoints'/plan['checkpoint_name']
        if checkpoint.exists():
            summary=read_json(checkpoint/'batch-summary.json')
            if (summary['status']!='passed' or sha(corpus/'manifest.json')!=summary['manifest_sha256']
                    or summary['manifest_sha256']!=plan['expected_manifest_sha256']
                    or sha(checkpoint/'verification.json')!=summary['verification_report_sha256']):
                raise ValueError('Existing checkpoint differs from this combined transaction.')
            allowed={sha(checkpoint/'verification.json'),sha(Path(plan['previous_checkpoint'])/'verification.json')}
            if sha(corpus/'verification-current.json') not in allowed:raise ValueError('Current verification changed.')
            write_file(corpus/'verification-current.json',(checkpoint/'verification.json').read_bytes())
            state(work,'complete','combined-integration-verified-and-frozen',checkpoint=str(checkpoint));return
        if shutil.disk_usage(corpus).free<2*(corpus/'manifest.json').stat().st_size+64*1024**2:
            raise ValueError('Insufficient reserve for atomic global export.')
        revision=plan['source_registry_revision'];selector=ROOT/revision['path']
        if plan.get('mode')=='markdown-only' and (
                plan['objects'] or plan['pdf_target_ids']
                or sha(work/'source-selections-unchanged.json')!=sha(selector)
                or revision['before_sha256']!=revision['after_sha256']):
            raise ValueError('Markdown-only installation cannot change native PDFs or source selections.')
        if not (work/'installed.json').exists():
            if (sha(corpus/'manifest.json')!=plan['baseline_manifest_sha256']
                    or sha(selector) not in (revision['before_sha256'],revision['after_sha256'])):
                raise ValueError('The verified global baseline changed before installation.')
            state(work,'running','install-approved-Markdown-inputs' if plan.get('mode')=='markdown-only'
                  else 'install-combined-native-and-approved-Markdown-inputs')
            for fingerprint in plan['objects']:
                destination=corpus/'objects'/(fingerprint+'.pdf')
                source=work/'pdf-component/objects'/(fingerprint+'.pdf')
                if sha(source)!=fingerprint:raise ValueError('A prepared native PDF changed.')
                if destination.exists() and sha(destination)!=fingerprint:raise ValueError('Existing PDF object changed.')
                if not destination.exists():write_file(destination,source.read_bytes())
            for name,h in plan['source_installs'].items():
                source=work/'install-files'/name;destination=ROOT/name
                if sha(source)!=h or destination.exists() and sha(destination)!=h:
                    raise ValueError('A source version changed during combined installation.')
                if not destination.exists():write_file(destination,source.read_bytes())
            if plan.get('mode')!='markdown-only':
                write_file(selector,(work/'pdf-component/source-selections-after.json').read_bytes())
            save(work/'installed.json',{'source_registry_sha256':sha(selector),'transcriptions':plan['source_installs']})
        if sha(selector)!=revision['after_sha256'] or any(sha(ROOT/n)!=h for n,h in plan['source_installs'].items()):
            raise ValueError('An installed input changed.')
        if not (work/'export-completed.json').exists():
            state(work,'running','full-global-export')
            child(work,'export',[sys.executable,'corpus/export_problem_corpus.py','--output',str(corpus),
                '--catalog',str(corpus/'inputs/catalog.json'),'--archive-index',str(corpus/'inputs/archive-index.json'),
                '--extract','--assemble','--scan-visuals'])
            save(work/'export-completed.json',{'manifest_sha256':sha(corpus/'manifest.json'),'successful':True})
        if sha(corpus/'manifest.json')!=plan['expected_manifest_sha256']:raise ValueError('Combined export differs from both checked scopes.')
        hashes=read_json(work/'baseline-markdown-sha256.json')
        changed={Path(n).stem for n,h in hashes.items() if sha(corpus/'problems'/n)!=h}
        if changed!=set(plan['target_ids']):raise ValueError('Unexpected canonical Markdown revisions.')
        for pid in changed:
            if (corpus/'problems'/(pid+'.md')).read_bytes()!=(work/'expected-markdown'/(pid+'.md')).read_bytes():
                raise ValueError('A global body differs from its checked scoped export.')
        if not (work/'check-completed.json').exists():
            state(work,'running','full-global-check')
            child(work,'check',[sys.executable,'corpus/check_problem_corpus.py','--output',str(corpus),'--progress'],
                  work/'global-verification.json')
            save(work/'check-completed.json',{'manifest_sha256':sha(corpus/'manifest.json'),
                'report_sha256':sha(work/'global-verification.json'),'successful':True})
        completed=read_json(work/'check-completed.json')
        if completed['manifest_sha256']!=plan['expected_manifest_sha256'] or completed['report_sha256']!=sha(work/'global-verification.json'):
            raise ValueError('Completed check does not bind the current report and manifest.')
        proof=read_json(work/'global-verification.json');old=read_json(Path(plan['previous_checkpoint'])/'verification.json')
        expected_reviews=old['reviewed_pdf_transcriptions']+len(plan['reviewed_targets'])
        if (proof['counts']!=plan['counts'] or proof['pdf_slots']!=plan['new_pdf_slots']
                or proof['unique_pdf_files']!=plan['unique_pdf_payloads']
                or proof['unique_markdown_images']!=plan['active_images']
                or proof['reviewed_pdf_transcriptions']!=expected_reviews):
            raise ValueError('Combined verification differs from the exact expected outcomes.')
        for key in ('source_receipts','compiled_packets','retained_editorial_versions','preserved_contest_originals','problems','contests'):
            if proof[key]!=old[key]:raise ValueError('An unrelated verification count changed: '+key)
        save(work/'diagnostic-review.json',compare_diagnostics(old,proof))
        state(work,'running','freeze-verified-checkpoint')
        checkpoint=freeze(work,plan,proof)
        state(work,'complete','combined-integration-verified-and-frozen',checkpoint=str(checkpoint))


def main():
    parser=ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    prep=sub.add_parser('prepare')
    prep.add_argument('--pdf-work',type=Path)
    prep.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    prep.add_argument('--previous-checkpoint',type=Path)
    for name in ('review-pilot','approval','transcriptions','work'):prep.add_argument('--'+name,type=Path,required=True)
    prep.add_argument('--name',required=True)
    prep.add_argument('--review-after-native',action='store_true',
        help='Require the reviewed baseline to exactly equal the recovered native scope.')
    execute=sub.add_parser('run');execute.add_argument('--work',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='prepare':prepare(args)
    else:run(args.work)


if __name__=='__main__':main()
