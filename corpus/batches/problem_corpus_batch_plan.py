"""Plan larger Markdown batches and replay them against completed full exports.

This is a read-only planning/benchmark tool. It does not install Markdown, run
an AI/OCR worker, approve drafts, or substitute its result for a full check.
"""
from argparse import ArgumentParser
import copy
import gzip
import hashlib
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from corpus.export_problem_corpus import json_text, read_json
from corpus.batches.problem_corpus_integrate import compose
from corpus.problem_corpus_pipeline import save, sha


def combine_scopes(baseline, scopes, max_roles=500):
    """Combine independent checked contest closures without repeated full copies."""
    if type(max_roles) is not int or not 1<=max_roles<=500:
        raise ValueError('The publication role budget must be between 1 and 500.')
    before={'problems':{},'contests':{}}
    after={'problems':{},'contests':{}}
    targets=set()
    for scope in scopes:
        old,new=scope['before'],scope['after']
        owned={(row['problem_id'],row['role']) for row in scope['targets']}
        if len(owned)!=len(scope['targets']) or not owned:
            raise ValueError('A scope needs unique approved targets.')
        if before['problems'].keys() & old['problems'].keys() or before['contests'].keys() & old['contests'].keys():
            raise ValueError('Publication scopes must have disjoint complete contest ownership.')
        if len(targets|owned)>max_roles:
            raise ValueError('Publication batch exceeds its approved role budget.')
        for family in ('problems','contests'):
            if any(baseline[family].get(identity)!=record for identity,record in old[family].items()):
                raise ValueError('A scope baseline changed; explicit review/rebase is required.')
        # Validate each complete scope locally first, then compose the global
        # result once. Visual reviews can retain their smaller page/role caps.
        compose(old,None,old,new,owned)
        for family in ('problems','contests'):
            before[family].update(copy.deepcopy(old[family]))
            after[family].update(copy.deepcopy(new[family]))
        targets.update(owned)
    if not targets:
        raise ValueError('A publication batch needs at least one checked scope.')
    return compose(baseline,None,before,after,targets)


def load_scope(work):
    plan=read_json(work/'plan.json')
    audit=read_json(work/'reviewed-scope-audit.json')
    approval=read_json(work/'Markdown-approval.json')
    if (plan.get('mode')!='markdown-only' or not audit['status'].endswith('passed')
            or audit['approval_sha256']!=sha(work/'Markdown-approval.json')
            or audit['new_scoped_ready_roles']!=len(approval['records'])):
        raise ValueError('Replay requires an approved, checked Markdown-only scope.')
    return plan,{'before':read_json(work/'reviewed-before.json'),
                 'after':read_json(work/'reviewed-after.json'),'targets':approval['records']}


def replay(work):
    started=time.monotonic()
    plan,scope=load_scope(work)
    previous=Path(plan['previous_checkpoint'])
    with gzip.open(previous/'manifest.json.gz','rt') as stream:
        import json
        baseline=json.load(stream)
    previous_summary=read_json(previous/'batch-summary.json')
    if (previous_summary['status']!='passed'
            or previous_summary['manifest_sha256']!=plan['baseline_manifest_sha256']):
        raise ValueError('The replay predecessor is not the prepared verified baseline.')
    result=combine_scopes(baseline,[scope])
    digest=hashlib.sha256(json_text(result).encode()).hexdigest()
    checkpoint=Path(plan['corpus'])/'checkpoints'/plan['checkpoint_name']
    summary=read_json(checkpoint/'batch-summary.json')
    if (summary['status']!='passed' or not summary['full_global_export_and_check_passed']
            or digest!=plan['expected_manifest_sha256'] or digest!=summary['manifest_sha256']):
        raise ValueError('The proposed composition differs from its completed full export.')
    with gzip.open(work/'expected-manifest.json.gz','rb') as stream:
        expected_digest=hashlib.file_digest(stream,'sha256').hexdigest()
    if expected_digest!=digest:
        raise ValueError('The retained expected manifest bytes changed.')
    return {'work':str(work),'roles':len(scope['targets']),'manifest_sha256':digest,
            'identical_to_completed_full_export':True,'elapsed_seconds':time.monotonic()-started,
            'unchanged_problem_roles_and_all_PDF_slots_preserved':True}


def replay_combined(works):
    started=time.monotonic()
    loaded=[load_scope(work) for work in works]
    with gzip.open(Path(loaded[0][0]['previous_checkpoint'])/'manifest.json.gz','rt') as stream:
        import json
        baseline=json.load(stream)
    result=combine_scopes(baseline,[scope for _,scope in loaded])
    digest=hashlib.sha256(json_text(result).encode()).hexdigest()
    last=loaded[-1][0]
    checkpoint=Path(last['corpus'])/'checkpoints'/last['checkpoint_name']
    summary=read_json(checkpoint/'batch-summary.json')
    if (summary['status']!='passed' or not summary['full_global_export_and_check_passed']
            or digest!=last['expected_manifest_sha256'] or digest!=summary['manifest_sha256']):
        raise ValueError('Combined scopes do not reproduce the last completed full export.')
    return {'works':[str(w) for w in works],'independent_contest_scopes':len(works),
            'roles':sum(len(scope['targets']) for _,scope in loaded),
            'manifest_sha256':digest,'identical_to_completed_full_export':True,
            'elapsed_seconds':time.monotonic()-started,'canonical_writes':0}


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--replay-work',type=Path,action='append',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--combine-last',type=int,default=0,
                        help='Also replay the last N independent scopes together, requiring exact full-export equivalence.')
    args=parser.parse_args()
    # Keep benchmark outputs outside immutable corpus input/checkpoint trees.
    output=args.output.resolve()
    corpus=(ROOT/'storage/output/problem-corpus').resolve()
    if output.is_relative_to(corpus):
        raise ValueError('Write replay reports outside the canonical/frozen corpus.')
    rows=[replay(work.resolve()) for work in args.replay_work]
    report={'status':'historical-full-export-equivalence-passed','records':rows,
        'roles':sum(row['roles'] for row in rows),'publication_role_budget':500,
        'review_chunk_role_limits_unchanged':True,'canonical_writes':0,'AI_model_calls':0,
        'measured_stage':'manifest composition only',
        'not_measured':['review input pin hashing','source/asset installation','changed-scope verification','fresh PDF transcription'],
        'unattended_PDF_AI_worker_implemented':False,'new_global_ready_roles':0}
    if args.combine_last:
        if not 2<=args.combine_last<=len(args.replay_work):
            raise ValueError('Combined replay needs at least two supplied scopes.')
        report['combined_replay']=replay_combined([w.resolve() for w in args.replay_work[-args.combine_last:]])
    save(output,report)
    print(json_text(report))


if __name__=='__main__':main()
