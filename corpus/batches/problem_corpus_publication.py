"""Accumulate disjoint, approved review scopes into one checked publication stage.

Small visual review batches remain bounded at twenty roles. This local stage
does not install canonical files or grant any additional review approvals.
"""
from argparse import ArgumentParser
from pathlib import Path
import hashlib
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from corpus.export_problem_corpus import json_text,read_json,write_file
from corpus.batches.problem_corpus_batch_plan import combine_scopes
from corpus.batches.problem_corpus_merge import counts
from corpus.problem_corpus_pipeline import save,sha,single_writer
from corpus.batches.problem_corpus_review_scope import preserve_scope,run


def scoped_manifest(manifest,scopes):
    """Apply the exporter's contest selection to records and review registries."""
    ids={pid for scope in scopes for pid in scope['before']['problems']}
    cids={cid for scope in scopes for cid in scope['before']['contests']}
    result={**manifest,'problems':{p:manifest['problems'][p] for p in ids},
            'contests':{c:manifest['contests'][c] for c in cids},
            'source_coverage_reviews':[r for r in manifest.get('source_coverage_reviews',[]) if r['contest_id'] in cids]}
    packets=[r for r in manifest.get('packet_equivalence_reviews',[]) if r['contest_id'] in cids]
    result.pop('packet_equivalence_reviews',None)
    if packets:result['packet_equivalence_reviews']=packets
    result['counts']=counts(result)
    return result


def load_component(corpus,component,baseline_hash):
    pilot,approval_path,transcriptions=(Path(component[k]).resolve() for k in ('pilot','approval','transcriptions'))
    approval=read_json(approval_path);rows=approval['records']
    targets={(r['problem_id'],r['role']) for r in rows}
    before,after=read_json(pilot/'baseline-manifest.json'),read_json(pilot/'manifest.json')
    audit=read_json(pilot/'preservation-audit.json');checked=read_json(pilot/'verification.json')
    prep=read_json(pilot/'preparation.json')
    if (not rows or len(rows)>20 or len(rows)!=len(targets) or approval['baseline_manifest_sha256']!=baseline_hash
            or prep['approval_sha256']!=sha(approval_path)
            or read_json(pilot/'export-completed.json')['manifest_sha256']!=sha(pilot/'manifest.json')
            or read_json(pilot/'check-completed.json')['report_sha256']!=sha(pilot/'verification.json')
            or not audit['status'].endswith('passed') or audit['approval_sha256']!=sha(approval_path)
            or audit['new_scoped_ready_roles']!=len(rows) or audit['counts']!=after['counts']
            or checked['counts']!=after['counts']
            or (pilot/'inputs/source-selections.json').read_bytes()!=(ROOT/'raw/audit/problem-corpus-sources.json').read_bytes()):
        raise ValueError('A component lacks matching approved export, check or baseline evidence.')
    preserve_scope(before,after,targets,pilot/'baseline-markdown',pilot,transcriptions)
    for row in rows:
        prefix=transcriptions/'problems'/(row['problem_id']+'.'+row['role'])
        if (sha(Path(str(prefix)+'.md'))!=row['markdown_sha256']
                or sha(Path(str(prefix)+'.json'))!=row['review_sha256']
                or read_json(Path(str(prefix)+'.json'))['status']!='ready'):
            raise ValueError('A component approved transcription changed.')
    receipt={k:sha(path) for k,path in {
        'approval_sha256':approval_path,'before_sha256':pilot/'baseline-manifest.json',
        'after_sha256':pilot/'manifest.json','audit_sha256':pilot/'preservation-audit.json',
        'verification_sha256':pilot/'verification.json','preparation_sha256':pilot/'preparation.json'}.items()}
    return {'before':before,'after':after,'targets':rows},receipt,transcriptions


def publication(corpus,batch_path,output):
    corpus,output=Path(corpus).resolve(),Path(output).resolve()
    if (output.is_relative_to(corpus) or corpus.is_relative_to(output) or output.is_relative_to(ROOT/'raw')):
        raise ValueError('Use isolated publication staging outside the corpus and source registries.')
    batch=read_json(batch_path);baseline_hash=sha(corpus/'manifest.json')
    if batch['baseline_manifest_sha256']!=baseline_hash or not 2<=len(batch['components'])<=20:
        raise ValueError('A publication needs two to twenty checked scopes on the current baseline.')
    baseline=read_json(corpus/'manifest.json');loaded=[]
    for component in batch['components']:
        for field in ('pilot','approval','transcriptions'):
            path=Path(component[field]).resolve()
            if output==path or output.is_relative_to(path) or path.is_relative_to(output):
                raise ValueError('Publication output must be separate from every component.')
        loaded.append(load_component(corpus,component,baseline_hash))
    expected=combine_scopes(baseline,[scope for scope,_,_ in loaded],max_roles=500)
    expected_hash=hashlib.sha256(json_text(expected).encode()).hexdigest()
    scoped_expected=scoped_manifest(expected,[scope for scope,_,_ in loaded])
    scoped_hash=hashlib.sha256(json_text(scoped_expected).encode()).hexdigest()
    with single_writer(output):
        receipts={'batch_sha256':sha(batch_path),'baseline_manifest_sha256':baseline_hash,
                  'components':[receipt for _,receipt,_ in loaded],
                  'implementation_sha256':sha(Path(__file__)),'scope_helper_sha256':sha(ROOT/'corpus/batches/problem_corpus_review_scope.py')}
        receipt_path=output/'publication-inputs.json'
        if receipt_path.exists() and read_json(receipt_path)!=receipts:
            raise ValueError('Publication inputs changed; use a new staging directory.')
        save(receipt_path,receipts)
        records=[];installed={}
        for scope,_,transcriptions in loaded:
            for row in scope['targets']:
                prefix=Path('problems')/(row['problem_id']+'.'+row['role'])
                md,meta=Path(str(prefix)+'.md'),Path(str(prefix)+'.json')
                review=read_json(transcriptions/meta)
                relatives=[md,meta]+[Path('assets')/Path(a['path']).name for a in review['assets']]
                for relative in relatives:
                    source=transcriptions/relative;fingerprint=sha(source)
                    if relative in installed and installed[relative]!=fingerprint:
                        raise ValueError('Components contain conflicting approved files.')
                    installed[relative]=fingerprint
                    destination=output/'transcriptions'/relative
                    if destination.exists() and sha(destination)!=fingerprint:
                        raise ValueError('A staged publication transcription changed.')
                    write_file(destination,source.read_bytes())
                records.append(row)
        approval={'schema_version':1,'status':'combined-existing-source-and-render-approvals',
                  'baseline_manifest_sha256':baseline_hash,'publication_role_budget':500,
                  'records':records,'component_evidence':receipts['components'],'new_approvals_granted':0}
        save(output/'approval.json',approval)
        run(corpus,output/'transcriptions',output/'approval.json',output/'checked-scope',role_budget=500)
        if read_json(output/'checked-scope/manifest.json')!=scoped_expected:
            raise ValueError('The combined fresh export differs from the checked component composition.')
        result={'status':'combined-approved-publication-scope-export-check-and-composition-passed',
                'components':len(loaded),'approved_roles':len(records),'new_approvals_granted':0,
                'expected_manifest_sha256':expected_hash,'new_global_ready_roles':0,
                'checked_scoped_manifest_sha256':sha(output/'checked-scope/manifest.json'),
                'expected_scoped_serialization_sha256':scoped_hash,
                'scope_values_identical_to_component_composition':True,
                'global_install_performed':False,'all_PDF_slots_and_unrelated_roles_preserved':True}
        save(output/'report.json',result);print(result,flush=True)
        return result


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    parser.add_argument('--batch',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();publication(args.corpus,args.batch,args.output)

if __name__=='__main__':main()
