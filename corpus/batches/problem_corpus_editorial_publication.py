"""Install a checked native editorial publication and its approved Markdown.

The source and transcription stages keep separate closed-scope proofs. A single
global export/check verifies their exact composition; all prior statements, PDF
slots, source evidence and unrelated metadata remain unchanged.
"""
from argparse import ArgumentParser
from datetime import datetime,timezone
from pathlib import Path
import copy,gzip,hashlib,os,sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import fitz
from corpus.export_problem_corpus import DEFAULT_TRANSCRIPTIONS,json_text,read_json,split_problem,write_file
from corpus.check_problem_corpus import same_region,same_region_links
from corpus.batches.problem_corpus_checkpoint import worklists
from corpus.batches.problem_corpus_merge import child,global_writer,images,slots,state
from corpus.problem_corpus_pipeline import save,sha
from corpus.batches.problem_corpus_review_scope import preserve_scope
from corpus.batches.problem_corpus_source_addition import input_revisions
from corpus.batches.problem_corpus_editorial_source import compose_publication,contest_status_counts,validate_report
from storage.archive import LOCAL_ROOT


def checked_scope(path):
    manifest=read_json(path/'manifest.json');report=read_json(path/'verification.json')
    if (read_json(path/'export-completed.json')['manifest_sha256']!=sha(path/'manifest.json')
            or read_json(path/'check-completed.json')['report_sha256']!=sha(path/'verification.json')
            or report['counts']!=manifest['counts']):
        raise ValueError('A source or Markdown scope lost its completed export/check binding.')
    return manifest,report


def preserve_statement_bytes(corpus,pilot,pid,approved_body):
    old=split_problem((corpus/'problems'/(pid+'.md')).read_text(),pid)
    new=split_problem((pilot/'problems'/(pid+'.md')).read_text(),pid)
    if (old[1]!=new[1] or old[0]['statement']!=new[0]['statement'] or old[2]['statement']!=new[2]['statement']
            or {k:v for k,v in old[0].items() if k not in ('statement','editorial')}
            !={k:v for k,v in new[0].items() if k not in ('statement','editorial')}
            or new[0]['editorial']['status']!='ready'
            or new[2]['editorial'].strip('\n')!=approved_body.strip('\n')):
        raise ValueError('Canonical statement/root bytes or the approved editorial body changed.')


def prepare(args):
    corpus,previous,scope,editorials,pilot,original,work=(path.resolve() for path in (
        args.corpus,args.previous_checkpoint,args.source_stage,args.editorials,args.checked_editorials,args.original,args.work))
    if work.exists() or not work.is_relative_to(corpus/'inputs') or Path(args.name).name!=args.name or args.name in ('.','..'):
        raise ValueError('Use a new corpus input directory and one checkpoint name.')
    summary=read_json(previous/'batch-summary.json');prep=read_json(scope/'preparation.json')
    if (summary['status']!='passed' or sha(corpus/'manifest.json')!=summary['manifest_sha256']
            or prep['source_global_manifest_sha256']!=summary['manifest_sha256']
            or (corpus/'verification-current.json').read_bytes()!=(previous/'verification.json').read_bytes()
            or sha(previous/'verification.json')!=summary['verification_report_sha256']):
        raise ValueError('The source publication needs its exact verified global predecessor.')
    confirmation=read_json(args.baseline_confirmation)
    if (confirmation['status']!='incoming-global-baseline-verified'
            or confirmation['manifest_sha256']!=summary['manifest_sha256']
            or confirmation['checkpoint_verification_sha256']!=summary['verification_report_sha256']
            or confirmation['source_stage_preparation_sha256']!=sha(scope/'preparation.json')):
        raise ValueError('The earlier staged source has no matching verified baseline reconciliation.')
    for key,name in [('exporter_sha256','corpus/export_problem_corpus.py'),('checker_sha256','corpus/check_problem_corpus.py')]:
        if prep[key]!=sha(ROOT/name):raise ValueError('A native scope implementation changed.')
    if prep['implementation_sha256']!=sha(scope.parent/'prepare-source-addition-scope.py'):
        raise ValueError('The native source preparation changed.')
    native_after,_=checked_scope(scope);reviewed_after,_=checked_scope(pilot)
    before=read_json(scope/'baseline-manifest.json');reviewed_before=read_json(pilot/'baseline-manifest.json')
    cid=next(iter(before['contests']));ids=set(before['problems']);native=read_json(scope/'native-PDF-proof.json')
    approval_path=editorials/'source-render-approval.json';approval=read_json(approval_path)
    rows=approval['records'];targets={(row['problem_id'],row['role']) for row in rows}
    audit=read_json(pilot/'preservation-audit.json');review_prep=read_json(pilot/'preparation.json')
    if (not rows or len(rows)>20 or len(targets)!=len(rows)
            or approval['baseline_manifest_sha256']!=sha(scope/'manifest.json')
            or review_prep['approval_sha256']!=sha(approval_path)
            or review_prep['implementation_sha256']!=sha(ROOT/'corpus/batches/problem_corpus_review_scope.py')
            or review_prep['exporter_sha256']!=sha(ROOT/'corpus/export_problem_corpus.py')
            or review_prep['checker_sha256']!=sha(ROOT/'corpus/check_problem_corpus.py')
            or not audit['status'].endswith('passed') or audit['approval_sha256']!=sha(approval_path)
            or audit['new_scoped_ready_roles']!=len(rows) or audit['counts']!=reviewed_after['counts']):
        raise ValueError('Editorial approvals lack their exact checked source/render scope.')
    configured=read_json(pilot/'configured-source-inputs.json')
    if (configured['coverage_registry_sha256']!=sha(scope/'inputs/coverage-reviews.json')
            or configured['coverage_registry_sha256']!=sha(pilot/'configured-coverage-reviews.json')
            or configured['source_selectors_sha256']!=sha(scope/'inputs/source-selections.json')
            or configured['source_selectors_sha256']!=sha(pilot/'inputs/source-selections.json')
            or configured['corpus_manifest_sha256']!=sha(scope/'manifest.json')
            or configured['approval_sha256']!=sha(approval_path)
            or configured['wrapper_sha256']!=sha(scope.parent/'check-editorial-scope.py')
            or configured['unchanged_scope_helper_sha256']!=sha(ROOT/'corpus/batches/problem_corpus_review_scope.py')):
        raise ValueError('The staged coverage/selector configuration changed.')
    preserve_scope(reviewed_before,reviewed_after,targets,pilot/'baseline-markdown',pilot,editorials/'ready-transcriptions')
    baseline=read_json(corpus/'manifest.json')
    expected=compose_publication(baseline,before,native_after,cid,native,reviewed_before,reviewed_after,targets)
    old_report=read_json(previous/'verification.json')
    histograms={}
    for field,status in [('contest_pdf_order','order_status'),('contest_pdf_coverage','coverage_status')]:
        old_counts=contest_status_counts(baseline,status);new_counts=contest_status_counts(expected,status)
        if old_counts!=old_report[field] or new_counts!={**old_counts,'verified':old_counts['verified']+1,'missing':old_counts['missing']-1}:
            raise ValueError('Contest order/coverage differs from one exact new publication.')
        histograms[field]=new_counts
    prior_work=corpus/summary['retained_source_work_root'];raw_report=read_json(prior_work/'global-verification.json')
    if read_json(prior_work/'check-completed.json')['report_sha256']!=sha(prior_work/'global-verification.json'):
        raise ValueError('The predecessor raw check schema has no exact completed receipt.')
    material,metadata,aid=prep['material'],prep['archive_metadata'],prep['archive_id']
    if sha(original)!=metadata['sha256'] or original.stat().st_size!=metadata['size'] or native['source_original_sha256']!=metadata['sha256']:
        raise ValueError('The new original source changed.')
    render=read_json(editorials/'rendered-mathjax/report.json');preview=editorials/'rendered-mathjax'/render['combined_preview']['artifact_root']
    if (sha(editorials/'rendered-mathjax/report.json')!=approval['render_report_sha256']
            or render['manifest_sha256']!=sha(scope/'manifest.json')
            or sha(preview/'batch.pdf')!=approval['preview_sha256']
            or render['combined_preview']['preview_sha256']!=approval['preview_sha256']
            or sha(scope.parent/'editorial-profile.py')!=approval['source_profile_sha256']
            or len(render['records'])!=len(rows)):
        raise ValueError('Source/render approval lost its exact preview or source-profile evidence.')
    for number,digest in enumerate(approval['preview_page_hashes'],1):
        if sha(preview/('page-%02d.png'%number))!=digest:raise ValueError('A source-viewed preview page changed.')
    catalog_path=corpus/'inputs/catalog.json';catalog=read_json(catalog_path);new_catalog=copy.deepcopy(catalog)
    matched=[contest for contest in new_catalog['data']['contests'] if contest['id']==cid]
    if len(matched)!=1:raise ValueError('The native contest identity changed.')
    matched[0]['materials'].append(material)
    archive_path=corpus/'inputs/archive-index.json';selector_path=ROOT/'raw/audit/problem-corpus-sources.json';coverage_path=ROOT/'raw/audit/problem-corpus-coverage.json'
    new_archives,new_selectors,new_coverage=(read_json(scope/'inputs'/name) for name in ('archive-index.json','source-selections.json','coverage-reviews.json'))
    input_revisions(catalog,new_catalog,read_json(archive_path),new_archives,read_json(selector_path),new_selectors,
                    read_json(coverage_path),new_coverage,contest_id=cid,material=material,metadata=metadata,ids=ids)
    prior_inputs=read_json(scope.parent/'source-input-before/receipt.json')['files']
    if set(prior_inputs)!={str(path.relative_to(ROOT)) for path in (catalog_path,archive_path,selector_path,coverage_path)}:
        raise ValueError('The prior source input capture must contain exactly four inputs.')
    for name,digest in prior_inputs.items():
        if sha(ROOT/name)!=digest or sha(scope.parent/'source-input-before'/name)!=digest:
            raise ValueError('A prior source input changed since native staging.')
    with fitz.open(original) as full:
        if len(full)!=len(ids)+1:raise ValueError('This native profile needs one cover and one distinct slide per problem.')
        for row in native['records']:
            pid=row['problem_id'];pdf=native_after['problems'][pid]['materials']['editorial']['pdf'];path=scope/pdf['path'];anchor=row['native_heading_binding']
            if sha(path)!=pdf['sha256'] or row['PDF_sha256']!=pdf['sha256']:
                raise ValueError('A native excerpt changed.')
            if (hashlib.sha256(full.xref_stream(anchor['xref'])).hexdigest()!=anchor['image_stream_sha256']
                    or not anchor['heading_actually_viewed']
                    or anchor['native_statement_PDF_sha256']!=baseline['problems'][pid]['materials']['statement']['pdf']['sha256']
                    or sha(scope.parent/'native-source'/('page-%02d.png'%row['source']['locator']['pages'][0]))!=anchor['source_page_png_sha256']):
                raise ValueError('A native raster task heading lost its source-viewed statement binding.')
            with fitz.open(path) as selected:
                if len(selected)!=len(row['comparisons']):raise ValueError('An excerpt page count changed.')
                for page,proof in zip(selected,row['comparisons']):
                    region=proof['region']
                    if not same_region(page,full,region) or not same_region_links(page,full[region['page']-1],region,material['url']):
                        raise ValueError('A copied own slide or shared credit cover changed.')
    sources={};installs={}
    for row in rows:
        pid=row['problem_id'];prefix=Path('problems')/(pid+'.editorial');md,meta=Path(str(prefix)+'.md'),Path(str(prefix)+'.json')
        source=editorials/'ready-transcriptions';review=read_json(source/meta);pdf=native_after['problems'][pid]['materials']['editorial']['pdf']
        if (review['status']!='ready' or review['source']!=pdf['source'] or review['pdf_sha256']!=pdf['sha256']
                or row['pdf_sha256']!=pdf['sha256']
                or sha(source/md)!=row['markdown_sha256'] or sha(source/meta)!=row['review_sha256']
                or sha(source/md)!=review['markdown_sha256']):raise ValueError('An approved editorial changed.')
        evidence=review['source_render_review']
        if (evidence['native_conversion_sha256']!=sha(editorials/'native-conversion.json')
                or evidence['native_comparison_sha256']!=sha(editorials/'native-content-comparison.json')
                or evidence['render_report_sha256']!=sha(editorials/'rendered-mathjax/report.json')
                or evidence['full_original_source_sha256']!=metadata['sha256']
                or not any(item['problem_id']==pid and item['markdown_sha256']==sha(source/md) for item in render['records'])):
            raise ValueError('An editorial lost its native conversion, comparison or rendered-body binding.')
        if (scope/'baseline-markdown'/(pid+'.md')).read_bytes()!=(corpus/'problems'/(pid+'.md')).read_bytes():
            raise ValueError('The staged baseline Markdown differs from the verified predecessor.')
        preserve_statement_bytes(corpus,pilot,pid,(source/md).read_text())
        for relative in [md,meta,*[Path('assets')/Path(asset['path']).name for asset in review['assets']]]:
            path=source/relative;destination=DEFAULT_TRANSCRIPTIONS/relative;digest=sha(path)
            if destination.exists() and sha(destination)!=digest:raise ValueError('An existing transcription version needs explicit reconciliation.')
            name=str(destination.relative_to(ROOT));sources[name]=path;installs[name]=digest
    pins=read_json(previous/'review-input-sha256.json')
    for ordinal,(name,digest) in enumerate(pins.items(),1):
        if sha(ROOT/name)!=digest:raise ValueError('Previously pinned input changed: '+name)
        if ordinal%20000==0:print('Previous input pins checked',ordinal,'of',len(pins),flush=True)
    hashes=read_json(previous/'markdown-sha256.json')
    if set(hashes)!={path.name for path in (corpus/'problems').glob('*.md')} or any(sha(corpus/'problems'/name)!=digest for name,digest in hashes.items()):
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
        write_file(work/'expected-markdown'/(pid+'.md'),(pilot/'problems'/(pid+'.md')).read_bytes())
        write_file(work/'before-markdown'/(pid+'.md'),(corpus/'problems'/(pid+'.md')).read_bytes())
    for label,folder in [('native',scope),('editorials',pilot)]:
        for name in ('manifest.json','baseline-manifest.json','verification.json','preparation.json','export-completed.json','check-completed.json','preservation-audit.json','native-PDF-proof.json','configured-source-inputs.json','configured-coverage-reviews.json'):
            if (folder/name).exists():write_file(work/'scoped-evidence'/label/name,(folder/name).read_bytes())
    evidence=[];base=scope.parent
    selected=[*base.glob('*.py'),*base.glob('*.json'),*base.glob('*.png'),*base.glob('official-*'),*(base/'native-source').rglob('*'),*(base/'staged-pdfs').rglob('*')]
    render=read_json(editorials/'rendered-mathjax/report.json');preview=editorials/'rendered-mathjax'/render['combined_preview']['artifact_root']
    selected.extend([*editorials.glob('*.json'),editorials/'rendered-mathjax/report.json',*preview.rglob('*')])
    for path in sorted(set(selected)):
        if not path.is_file() or path.is_symlink():continue
        relative=path.relative_to(base);destination=work/'source-render-evidence'/relative
        write_file(destination,path.read_bytes());evidence.append({'path':str(destination.relative_to(work)),'sha256':sha(destination)})
    save(work/'source-render-evidence-index.json',{'records':evidence,'all_retained_bytes_rehashed':True})
    names=['corpus/batches/problem_corpus_editorial_publication.py','corpus/batches/problem_corpus_editorial_source.py',
           'tests/corpus/test_problem_corpus_editorial_source.py','tests/corpus/test_problem_corpus_editorial_publication.py','corpus/batches/problem_corpus_source_addition.py',
           'corpus/batches/problem_corpus_integrate.py','corpus/batches/problem_corpus_review_scope.py','corpus/batches/problem_corpus_review_mathjax.py']
    scripts={name:sha(ROOT/name) for name in names}
    for name in names:write_file(work/'implementation'/name,(ROOT/name).read_bytes())
    plan={'status':'prepared','mode':'native-editorial-publication-and-approved-editorials','corpus':str(corpus),'previous_checkpoint':str(previous),
          'checkpoint_name':args.name,'contest_id':cid,'baseline_manifest_sha256':summary['manifest_sha256'],
          'expected_manifest_sha256':hashlib.sha256(json_text(expected).encode()).hexdigest(),'target_ids':sorted(ids),
          'input_revisions':revisions,'source_installs':installs,'archive_installs':[metadata['sha256']],
          'reviewed_targets':rows,'script_sha256':scripts,'counts':expected['counts'],'fresh_report_keys':sorted(raw_report),
          'pdf_slots':len(slots(expected)),'unique_pdf_files':len({value['sha256'] for value in slots(expected).values()}),
          'unique_markdown_images':len(images(expected)),'new_problem_PDFs':len(ids),'new_contest_PDFs':1,
          'new_ready_statement_sections':0,'new_ready_editorial_sections':len(rows),**histograms,
          'prior_PDF_slots':len(slots(baseline)),'baseline_confirmation_sha256':sha(args.baseline_confirmation),
          'prepared_at':datetime.now(timezone.utc).isoformat(),'full_goal_active':True,'full_goal_complete':False}
    save(work/'plan.json',plan);save(work/'prepared-inputs.json',{str(path.relative_to(work)):sha(path) for path in work.rglob('*') if path.is_file()})
    print('Prepared',len(rows),'approved editorials and',len(ids)+1,'native editorial PDF slots; all statements retained.',flush=True)


def freeze(work,plan,fresh):
    corpus,previous=Path(plan['corpus']),Path(plan['previous_checkpoint']);checkpoint=corpus/'checkpoints'/plan['checkpoint_name'];pending=checkpoint.with_name(checkpoint.name+'.staging')
    if checkpoint.exists() or pending.exists():raise ValueError('Checkpoint destination exists.')
    if sha(corpus/'manifest.json')!=plan['expected_manifest_sha256']:raise ValueError('The completed global manifest changed.')
    old=read_json(previous/'verification.json');proof={**copy.deepcopy(old),**copy.deepcopy(fresh)}
    proof['reused_pdf_content_verification']={**copy.deepcopy(old['reused_pdf_content_verification']),
        'mode':'retained-prior-proofs-plus-new-native-publication-and-approved-editorials',
        'previous_corpus_report':{'path':str((previous/'verification.json').relative_to(corpus)),'sha256':sha(previous/'verification.json')},
        'new_problem_PDFs':plan['new_problem_PDFs'],'new_contest_PDFs':1,'new_global_page_content_comparisons':0,
        'source_stage_receipt':str((work/'scoped-evidence/native/native-PDF-proof.json').relative_to(corpus))}
    proof['native_editorial_publication_evidence']={'input_revisions':plan['input_revisions'],'new_problem_editorial_PDFs':plan['new_problem_PDFs'],
        'new_contest_original_editorial_PDFs':1,'new_ready_statement_sections':plan['new_ready_statement_sections'],
        'new_ready_editorial_sections':plan['new_ready_editorial_sections'],'all_prior_PDF_slots_and_provenance_unchanged':True,
        'native_page_comparisons':{'path':str((work/'scoped-evidence/native/native-PDF-proof.json').relative_to(corpus)),'sha256':sha(work/'scoped-evidence/native/native-PDF-proof.json')},
        'source_render_approval_sha256':sha(work/'Markdown-approval.json')}
    manifest=read_json(corpus/'manifest.json');fingerprint=sha(corpus/'manifest.json');queues,remaining=worklists(work,corpus,manifest,fingerprint,checkpoint)
    write_file(work/'RESUME.md',b'Global ICPC/Olympiad goal ACTIVE and INCOMPLETE.\nVerified missing native editorial publication plus twelve approved editorial sections.\nThis source folder is immutable after checkpoint creation; runtime is in its sibling .runtime folder.\n')
    pins=read_json(previous/'review-input-sha256.json')
    for name,old_hash in list(pins.items()):
        revision=plan['input_revisions'].get(name);expected=revision['after_sha256'] if revision else old_hash
        if revision and revision['before_sha256']!=old_hash:raise ValueError('An intentional input revision lost its original pin.')
        if sha(ROOT/name)!=expected:raise ValueError('Previously pinned input changed: '+name)
        pins[name]=expected
    for name,fingerprint in plan['source_installs'].items():
        if sha(ROOT/name)!=fingerprint:raise ValueError('An installed approved editorial changed.')
        pins[name]=fingerprint
    for name,fingerprint in plan['script_sha256'].items():
        if sha(ROOT/name)!=fingerprint:raise ValueError('The prepared transaction implementation changed.')
        pins[name]=fingerprint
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
        'new_ready_statement_sections':plan['new_ready_statement_sections'],'new_ready_editorial_sections':plan['new_ready_editorial_sections'],'updated_whole_Markdown_files':len(plan['target_ids']),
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
            write_file(corpus/'verification-current.json',(checkpoint/'verification.json').read_bytes());state(work,'complete','editorial-publication-verified-and-frozen',checkpoint=str(checkpoint));return
        if not (work/'installed.json').exists():
            if sha(corpus/'manifest.json')!=plan['baseline_manifest_sha256']:raise ValueError('Verified baseline changed before installation.')
            for relative,fingerprint in read_json(work/'prepared-inputs.json').items():
                if sha(work/relative)!=fingerprint:raise ValueError('Prepared evidence changed: '+relative)
            state(work,'running','install-checked-native-publication-and-approved-editorials')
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
            raise ValueError('Canonical Markdown differs from the exact source/editorial scope.')
        if not (work/'check-completed.json').exists():
            state(work,'running','full-global-check');child(work,'check',[sys.executable,'corpus/check_problem_corpus.py','--output',str(corpus),'--progress'],work/'global-verification.json')
            save(work/'check-completed.json',{'manifest_sha256':sha(corpus/'manifest.json'),'report_sha256':sha(work/'global-verification.json')})
        completed=read_json(work/'check-completed.json')
        if completed['manifest_sha256']!=plan['expected_manifest_sha256'] or completed['report_sha256']!=sha(work/'global-verification.json'):
            raise ValueError('The completed check lost its exact manifest/report binding.')
        fresh=read_json(work/'global-verification.json');save(work/'diagnostic-review.json',validate_report(plan,read_json(previous/'verification.json'),fresh))
        state(work,'running','freeze-verified-editorial-publication');checkpoint=freeze(work,plan,fresh)
        state(work,'complete','editorial-publication-verified-and-frozen',checkpoint=str(checkpoint))



def main():
    parser=ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    prep=sub.add_parser('prepare');prep.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    for name in ('previous-checkpoint','source-stage','editorials','checked-editorials','original','baseline-confirmation','work'):
        prep.add_argument('--'+name,type=Path,required=True)
    prep.add_argument('--name',required=True)
    execute=sub.add_parser('run');execute.add_argument('--work',type=Path,required=True)
    args=parser.parse_args();prepare(args) if args.command=='prepare' else run(args.work)

if __name__=='__main__':main()
