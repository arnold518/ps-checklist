"""Install one checked missing editorial publication and reviewed statements.

Explicit input revisions are retained on both sides. One durable global writer
exports and checks the exact composed corpus before freezing a new checkpoint.
Existing exporters, checkers and previous frozen workflows are untouched.
"""
from argparse import ArgumentParser
from datetime import datetime,timezone
from pathlib import Path
import copy,gzip,hashlib,os,sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import fitz
from corpus.export_problem_corpus import DEFAULT_TRANSCRIPTIONS,PdfStore,json_text,read_json,write_file
from corpus.check_problem_corpus import same_region,same_region_links
from corpus.batches.problem_corpus_checkpoint import worklists
from corpus.batches.problem_corpus_merge import child,compare_diagnostics,global_writer,images,slots,state
from corpus.problem_corpus_pipeline import save,sha
from corpus.batches.problem_corpus_source_addition import compose,input_revisions
from storage.archive import LOCAL_ROOT


def validate_report(plan,old,fresh):
    expected={'counts':plan['counts'],'pdf_slots':plan['pdf_slots'],'unique_pdf_files':plan['unique_pdf_files'],
        'unique_markdown_images':plan['unique_markdown_images'],
        'reviewed_pdf_transcriptions':old['reviewed_pdf_transcriptions']+len(plan['reviewed_targets']),
        'source_coverage_reviews':old['source_coverage_reviews']+1}
    if any(fresh.get(k)!=v for k,v in expected.items()):raise ValueError('Global verification differs from the exact source-addition outcomes.')
    for key,value in fresh.items():
        if key not in expected and key!='pdf_diagnostics' and old.get(key)!=value:
            raise ValueError('An unrelated global verification field changed: '+key)
    return compare_diagnostics(old,fresh)


def prepare(args):
    corpus,previous,scope,statements,work=(p.resolve() for p in (args.corpus,args.previous_checkpoint,args.scope,args.statements,args.work))
    if work.exists() or not work.is_relative_to(corpus/'inputs') or Path(args.name).name!=args.name:
        raise ValueError('Use a new corpus input directory and one checkpoint name.')
    summary=read_json(previous/'batch-summary.json');prep=read_json(scope/'preparation.json');cid=next(iter(read_json(scope/'manifest.json')['contests']))
    if (summary['status']!='passed' or sha(corpus/'manifest.json')!=summary['manifest_sha256']
            or prep['source_global_manifest_sha256']!=summary['manifest_sha256']
            or (corpus/'verification-current.json').read_bytes()!=(previous/'verification.json').read_bytes()
            or read_json(scope/'export-completed.json')['manifest_sha256']!=sha(scope/'manifest.json')
            or read_json(scope/'check-completed.json')['report_sha256']!=sha(scope/'verification.json')):
        raise ValueError('The new-source scope needs its exact verified global predecessor and completed check.')
    for key,path in [('exporter_sha256','corpus/export_problem_corpus.py'),('checker_sha256','corpus/check_problem_corpus.py')]:
        if prep[key]!=sha(ROOT/path):raise ValueError('A scoped implementation changed.')
    if prep['implementation_sha256']!=sha(scope.parent/'prepare-source-addition-scope.py'):
        raise ValueError('The native source-addition preparation changed.')
    approval_path=statements/'source-render-approval.json';approval=read_json(approval_path)
    if prep['statement_approval_sha256']!=sha(approval_path) or approval['baseline_manifest_sha256']!=summary['manifest_sha256']:
        raise ValueError('The checked source/render approval changed.')
    baseline,before,after=(read_json(p) for p in (corpus/'manifest.json',scope/'baseline-manifest.json',scope/'manifest.json'))
    native=read_json(scope/'native-PDF-proof.json');approved=read_json(statements/'closed-scope/manifest.json')
    expected=compose(baseline,before,after,cid,native,approved);ids=set(after['problems'])
    if read_json(scope/'verification.json')['counts']!=after['counts']:raise ValueError('Scope checker counts changed.')
    if read_json(statements/'closed-scope/preservation-audit.json')['approval_sha256']!=sha(approval_path):
        raise ValueError('Original statement scope no longer binds the source/render approval.')
    material=prep['material'];metadata=prep['archive_metadata'];aid=prep['archive_id'];original=scope.parent/'official-review.pdf'
    if sha(original)!=metadata['sha256'] or original.stat().st_size!=metadata['size']:
        raise ValueError('The complete new original source changed.')
    catalog_path=corpus/'inputs/catalog.json';catalog=read_json(catalog_path);new_catalog=copy.deepcopy(catalog)
    matched=[c for c in new_catalog['data']['contests'] if c['id']==cid];assert len(matched)==1
    matched[0]['materials'].append(material)
    archive_path=corpus/'inputs/archive-index.json';selector_path=ROOT/'raw/audit/problem-corpus-sources.json';coverage_path=ROOT/'raw/audit/problem-corpus-coverage.json'
    new_archives,new_selectors,new_coverage=(read_json(scope/'inputs'/name) for name in ('archive-index.json','source-selections.json','coverage-reviews.json'))
    input_revisions(catalog,new_catalog,read_json(archive_path),new_archives,read_json(selector_path),new_selectors,
        read_json(coverage_path),new_coverage,contest_id=cid,material=material,metadata=metadata,ids=ids)
    store=PdfStore(scope,Path(LOCAL_ROOT),new_archives)
    with fitz.open(original) as full:
        for row in native['records']:
            pdf=after['problems'][row['problem_id']]['materials']['editorial']['pdf'];path=scope/pdf['path']
            if sha(path)!=pdf['sha256'] or row['PDF_sha256']!=pdf['sha256']:raise ValueError('A scoped native excerpt changed.')
            anchor=row['native_heading_binding']
            if hashlib.sha256(full.xref_stream(anchor['xref'])).hexdigest()!=anchor['image_stream_sha256'] or not anchor['heading_actually_viewed']:
                raise ValueError('The source-viewed native raster heading binding changed.')
            statement_pdf=baseline['problems'][row['problem_id']]['materials']['statement']['pdf']
            if anchor['native_statement_PDF_sha256']!=statement_pdf['sha256']:raise ValueError('Native task identity lost its original statement binding.')
            with fitz.open(path) as selected:
                if len(selected)!=len(row['comparisons']):raise ValueError('An excerpt page count changed.')
                for copied,proof in zip(selected,row['comparisons']):
                    region=proof['region']
                    if not (same_region(copied,full,region) and same_region_links(copied,full[region['page']-1],region,material['url'])):
                        raise ValueError('A copied slide or shared credit cover differs from the complete original.')
    installs={};sources={}
    for row in approval['records']:
        pid=row['problem_id'];prefix=Path('problems')/(pid+'.statement');md,meta=Path(str(prefix)+'.md'),Path(str(prefix)+'.json')
        source=statements/'ready-transcriptions';review=read_json(source/meta)
        if (row['role']!='statement' or pid not in ids or review['status']!='ready'
                or sha(source/md)!=row['markdown_sha256'] or sha(source/meta)!=row['review_sha256']
                or sha(source/md)!=review['markdown_sha256']):raise ValueError('A ready statement changed after source/render approval.')
        for relative in [md,meta,*[Path('assets')/Path(a['path']).name for a in review['assets']]]:
            path=source/relative;destination=DEFAULT_TRANSCRIPTIONS/relative;fingerprint=sha(path)
            if destination.exists() and sha(destination)!=fingerprint:raise ValueError('A transcription version needs explicit reconciliation.')
            name=str(destination.relative_to(ROOT));installs[name]=fingerprint;sources[name]=path
        if sha(scope/'inputs/transcriptions'/md)!=sha(source/md) or sha(scope/'inputs/transcriptions'/meta)!=sha(source/meta):
            raise ValueError('The source-addition scope did not use the original approved statement.')
    pins=read_json(previous/'review-input-sha256.json')
    for n,(name,fingerprint) in enumerate(pins.items(),1):
        if sha(ROOT/name)!=fingerprint:raise ValueError('Previously pinned input changed: '+name)
        if n%20000==0:print('Previous input pins checked',n,'of',len(pins),flush=True)
    hashes=read_json(previous/'markdown-sha256.json')
    if set(hashes)!={p.name for p in (corpus/'problems').glob('*.md')} or any(sha(corpus/'problems'/n)!=h for n,h in hashes.items()):
        raise ValueError('Canonical Markdown differs from the verified predecessor.')
    work.mkdir();revisions={}
    for path,value in ((catalog_path,new_catalog),(archive_path,new_archives),(selector_path,new_selectors),(coverage_path,new_coverage)):
        name=str(path.relative_to(ROOT));write_file(work/'before'/name,path.read_bytes());save(work/'after'/name,value)
        revisions[name]={'before_sha256':sha(work/'before'/name),'after_sha256':sha(work/'after'/name)}
    write_file(work/'new-archives'/metadata['sha256'],original.read_bytes())
    write_file(work/'baseline-markdown-sha256.json',(previous/'markdown-sha256.json').read_bytes())
    write_file(work/'expected-manifest.json.gz',gzip.compress(json_text(expected).encode(),mtime=0))
    write_file(work/'Markdown-approval.json',approval_path.read_bytes())
    for name,path in sources.items():write_file(work/'install-files'/name,path.read_bytes())
    for pid in ids:
        write_file(work/'expected-markdown'/(pid+'.md'),(scope/'problems'/(pid+'.md')).read_bytes())
        write_file(work/'before-markdown'/(pid+'.md'),(corpus/'problems'/(pid+'.md')).read_bytes())
    for name in ('manifest.json','baseline-manifest.json','verification.json','native-PDF-proof.json','preparation.json','export-completed.json','check-completed.json'):
        write_file(work/'scoped-evidence'/name,(scope/name).read_bytes())
    # Retain source/render closure, not the many unrelated review overlays.
    evidence=[]
    for source,label,allowed in ((statements,'statements',{'native-source','native-source-search','native-samples','cpu-drafts','rendered-mathjax'}),
                                (scope.parent,'editorials',{'staged-pdfs'})):
        for path in sorted(source.rglob('*')):
            if not path.is_file() or path.is_symlink():continue
            relative=path.relative_to(source)
            if len(relative.parts)>1 and relative.parts[0] not in allowed:continue
            destination=Path('source-render-evidence')/label/relative;write_file(work/destination,path.read_bytes())
            evidence.append({'path':str(destination),'sha256':sha(work/destination)})
    names=['corpus/batches/problem_corpus_addition.py','corpus/batches/problem_corpus_source_addition.py','tests/corpus/test_problem_corpus_source_addition.py',
        'corpus/batches/problem_corpus_native_samples.py','corpus/batches/problem_corpus_review_mathjax.py']
    scripts={name:sha(ROOT/name) for name in names}
    for name in names:write_file(work/'implementation'/name,(ROOT/name).read_bytes())
    save(work/'source-render-evidence-index.json',{'records':evidence,'all_retained_bytes_rehashed':True})
    plan={'status':'prepared','mode':'missing-editorial-publication-and-reviewed-statements','corpus':str(corpus),'previous_checkpoint':str(previous),
        'checkpoint_name':args.name,'contest_id':cid,'baseline_manifest_sha256':summary['manifest_sha256'],
        'expected_manifest_sha256':hashlib.sha256(json_text(expected).encode()).hexdigest(),'target_ids':sorted(ids),
        'input_revisions':revisions,'source_installs':installs,'archive_installs':[metadata['sha256']],
        'reviewed_targets':approval['records'],'script_sha256':scripts,'counts':expected['counts'],
        'pdf_slots':len(slots(expected)),'unique_pdf_files':len({v['sha256'] for v in slots(expected).values()}),
        'unique_markdown_images':len(images(expected)),'new_problem_PDFs':len(ids),'new_contest_PDFs':1,
        'prepared_at':datetime.now(timezone.utc).isoformat(),'full_goal_active':True,'full_goal_complete':False}
    save(work/'plan.json',plan)
    save(work/'prepared-inputs.json',{str(p.relative_to(work)):sha(p) for p in work.rglob('*') if p.is_file()})
    print('Prepared exact source addition:',len(ids),'statement approvals;',len(ids)+1,'new editorial PDF slots.',flush=True)


def freeze(work,plan,fresh):
    corpus,previous=Path(plan['corpus']),Path(plan['previous_checkpoint']);checkpoint=corpus/'checkpoints'/plan['checkpoint_name'];pending=checkpoint.with_name(checkpoint.name+'.staging')
    if checkpoint.exists() or pending.exists():raise ValueError('Checkpoint destination exists.')
    if sha(corpus/'manifest.json')!=plan['expected_manifest_sha256']:raise ValueError('The completed global manifest changed.')
    old=read_json(previous/'verification.json');proof={**copy.deepcopy(old),**copy.deepcopy(fresh)}
    proof['reused_pdf_content_verification']={**copy.deepcopy(old['reused_pdf_content_verification']),
        'mode':'retained-prior-proofs-plus-new-native-publication-and-reviewed-statements',
        'previous_corpus_report':{'path':str((previous/'verification.json').relative_to(corpus)),'sha256':sha(previous/'verification.json')},
        'new_problem_PDFs':plan['new_problem_PDFs'],'new_contest_PDFs':1,'new_global_page_content_comparisons':0,
        'source_stage_receipt':str((work/'scoped-evidence/native-PDF-proof.json').relative_to(corpus))}
    proof['native_source_addition_evidence']={'input_revisions':plan['input_revisions'],'new_problem_editorial_PDFs':plan['new_problem_PDFs'],
        'new_contest_original_editorial_PDFs':1,'new_ready_statement_sections':len(plan['reviewed_targets']),
        'new_ready_editorial_sections':0,'all_prior_PDF_slots_and_provenance_unchanged':True,
        'native_page_comparisons':{'path':str((work/'scoped-evidence/native-PDF-proof.json').relative_to(corpus)),'sha256':sha(work/'scoped-evidence/native-PDF-proof.json')},
        'source_render_approval_sha256':sha(work/'Markdown-approval.json')}
    manifest=read_json(corpus/'manifest.json');fingerprint=sha(corpus/'manifest.json');queues,remaining=worklists(work,corpus,manifest,fingerprint,checkpoint)
    write_file(work/'RESUME.md',b'Global ICPC/Olympiad goal ACTIVE and INCOMPLETE.\nVerified missing native editorial publication plus twelve reviewed statements.\nThis source folder is immutable after checkpoint creation; runtime is in its sibling .runtime folder.\n')
    pins=read_json(previous/'review-input-sha256.json')
    for name,old_hash in list(pins.items()):
        revision=plan['input_revisions'].get(name);expected=revision['after_sha256'] if revision else old_hash
        if revision and revision['before_sha256']!=old_hash:raise ValueError('An intentional input revision lost its original pin.')
        if sha(ROOT/name)!=expected:raise ValueError('Previously pinned input changed: '+name)
        pins[name]=expected
    for name,fingerprint in plan['source_installs'].items():
        if sha(ROOT/name)!=fingerprint:raise ValueError('An installed approved statement changed.')
        pins[name]=fingerprint
    for name,fingerprint in plan['script_sha256'].items():
        if sha(ROOT/name)!=fingerprint:raise ValueError('The prepared transaction implementation changed.')
    for path in work.rglob('*'):
        if path.is_file():pins[str(path.relative_to(ROOT))]=sha(path)
    pending.mkdir()
    for path in work.iterdir():
        if path.is_file() and path.suffix in ('.json','.gz','.md'):os.link(path,pending/path.name)
    os.link(work/'expected-manifest.json.gz',pending/'manifest.json.gz');save(pending/'verification.json',proof)
    save(pending/'markdown-sha256.json',{p.name:sha(p) for p in (corpus/'problems').glob('*.md')});save(pending/'review-input-sha256.json',pins)
    summary={'status':'passed','full_global_export_and_check_passed':True,'exact_closed_scope_global_merge':True,'mode':plan['mode'],
        'checkpoint_created_at':datetime.now(timezone.utc).isoformat(),'counts':manifest['counts'],'manifest_sha256':sha(corpus/'manifest.json'),
        'verification_report_sha256':sha(pending/'verification.json'),'new_problem_PDFs':plan['new_problem_PDFs'],'new_contest_PDFs':1,
        'new_ready_statement_sections':len(plan['reviewed_targets']),'new_ready_editorial_sections':0,'updated_whole_Markdown_files':len(plan['target_ids']),
        'unchanged_whole_Markdown_files':len(manifest['problems'])-len(plan['target_ids']),
        'both_sections_ready':sum(all(p['materials'][r]['markdown_status']=='ready' for r in ('statement','editorial')) for p in manifest['problems'].values()),
        'all_prior_PDF_slots_and_payloads_retained':True,'all_unrelated_roles_and_root_metadata_unchanged':True,'immutable_review_input_files':len(pins),
        'ready_statement_unready_editorial_queue':queues['editorial'],'ready_editorial_unready_statement_queue':queues['statement'],
        'pending_editorial_roles_with_unmapped_saved_contest_PDF_candidate':remaining,'retained_source_work_root':str(work.relative_to(corpus)),
        'full_goal_active':True,'full_goal_complete':False}
    save(pending/'batch-summary.json',summary);os.replace(pending,checkpoint);write_file(corpus/'verification-current.json',(checkpoint/'verification.json').read_bytes())
    return checkpoint


def run(work):
    work=work.resolve();plan=read_json(work/'plan.json');corpus=Path(plan['corpus']);previous=Path(plan['previous_checkpoint'])
    with global_writer(work,corpus):
        for name,fingerprint in plan['script_sha256'].items():
            if sha(ROOT/name)!=fingerprint:raise ValueError('Prepared transaction code changed.')
        checkpoint=corpus/'checkpoints'/plan['checkpoint_name']
        if checkpoint.exists():
            completed=read_json(checkpoint/'batch-summary.json')
            if completed['status']!='passed' or sha(corpus/'manifest.json')!=completed['manifest_sha256'] or completed['manifest_sha256']!=plan['expected_manifest_sha256']:
                raise ValueError('Existing checkpoint differs from this transaction.')
            if sha(checkpoint/'verification.json')!=completed['verification_report_sha256']:raise ValueError('Checkpoint verification changed.')
            write_file(corpus/'verification-current.json',(checkpoint/'verification.json').read_bytes());state(work,'complete','source-addition-verified-and-frozen',checkpoint=str(checkpoint));return
        if not (work/'installed.json').exists():
            if sha(corpus/'manifest.json')!=plan['baseline_manifest_sha256']:raise ValueError('Verified baseline changed before installation.')
            for relative,fingerprint in read_json(work/'prepared-inputs.json').items():
                if sha(work/relative)!=fingerprint:raise ValueError('Prepared evidence changed: '+relative)
            state(work,'running','install-checked-native-publication-and-approved-statements')
            for fingerprint in plan['archive_installs']:
                source=work/'new-archives'/fingerprint;destination=Path(LOCAL_ROOT)/fingerprint
                if sha(source)!=fingerprint or destination.exists() and sha(destination)!=fingerprint:raise ValueError('New original archive bytes changed.')
                if not destination.exists():write_file(destination,source.read_bytes())
            for name,revision in plan['input_revisions'].items():
                if sha(ROOT/name) not in (revision['before_sha256'],revision['after_sha256']) or sha(work/'after'/name)!=revision['after_sha256']:
                    raise ValueError('An intentional source input revision changed.')
            for name,fingerprint in plan['source_installs'].items():
                source=work/'install-files'/name;destination=ROOT/name
                if sha(source)!=fingerprint or destination.exists() and sha(destination)!=fingerprint:raise ValueError('Approved transcription changed.')
                if not destination.exists():write_file(destination,source.read_bytes())
            for name in plan['input_revisions']:write_file(ROOT/name,(work/'after'/name).read_bytes())
            save(work/'installed.json',{'input_revisions':plan['input_revisions'],'source_installs':plan['source_installs']})
        if any(sha(ROOT/name)!=r['after_sha256'] for name,r in plan['input_revisions'].items()) or any(sha(ROOT/n)!=h for n,h in plan['source_installs'].items()):
            raise ValueError('An installed source input changed.')
        if not (work/'export-completed.json').exists():
            state(work,'running','full-global-export');child(work,'export',[sys.executable,'corpus/export_problem_corpus.py','--output',str(corpus),
                '--catalog',str(corpus/'inputs/catalog.json'),'--archive-index',str(corpus/'inputs/archive-index.json'),'--extract','--assemble','--scan-visuals'])
            save(work/'export-completed.json',{'manifest_sha256':sha(corpus/'manifest.json')})
        if sha(corpus/'manifest.json')!=plan['expected_manifest_sha256']:raise ValueError('The full export differs from the exact checked composition.')
        before=read_json(work/'baseline-markdown-sha256.json');changed={Path(n).stem for n,h in before.items() if sha(corpus/'problems'/n)!=h}
        if changed!=set(plan['target_ids']) or any((corpus/'problems'/(p+'.md')).read_bytes()!=(work/'expected-markdown'/(p+'.md')).read_bytes() for p in changed):
            raise ValueError('Canonical Markdown differs from the exact source/statement scope.')
        if not (work/'check-completed.json').exists():
            state(work,'running','full-global-check');child(work,'check',[sys.executable,'corpus/check_problem_corpus.py','--output',str(corpus),'--progress'],work/'global-verification.json')
            save(work/'check-completed.json',{'manifest_sha256':sha(corpus/'manifest.json'),'report_sha256':sha(work/'global-verification.json')})
        completed=read_json(work/'check-completed.json')
        if completed['manifest_sha256']!=plan['expected_manifest_sha256'] or completed['report_sha256']!=sha(work/'global-verification.json'):
            raise ValueError('The completed check lost its exact manifest/report binding.')
        fresh=read_json(work/'global-verification.json');save(work/'diagnostic-review.json',validate_report(plan,read_json(previous/'verification.json'),fresh))
        state(work,'running','freeze-verified-source-addition');checkpoint=freeze(work,plan,fresh)
        state(work,'complete','source-addition-verified-and-frozen',checkpoint=str(checkpoint))


def main():
    p=ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True);prep=sub.add_parser('prepare')
    prep.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    for name in ('previous-checkpoint','scope','statements','work'):prep.add_argument('--'+name,type=Path,required=True)
    prep.add_argument('--name',required=True);execute=sub.add_parser('run');execute.add_argument('--work',type=Path,required=True)
    a=p.parse_args();prepare(a) if a.command=='prepare' else run(a.work)

if __name__=='__main__':main()
