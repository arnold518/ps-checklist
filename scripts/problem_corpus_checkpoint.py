"""Freeze verified combined corpus changes with complete remaining-work queues."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import copy
import os
from pathlib import Path

import fitz

from scripts.export_problem_corpus import read_json, write_file
from scripts.problem_corpus_pipeline import save, sha

ROOT=Path(__file__).resolve().parents[1]


def worklists(work, corpus, manifest, manifest_hash, checkpoint):
    reference={'path':str((checkpoint/'manifest.json.gz').relative_to(corpus)),
               'uncompressed_sha256':manifest_hash,'format':'gzip-json'}
    remaining,gaps={},{}
    queues={}
    for role,other in [('statement','editorial'),('editorial','statement')]:
        unfinished,missing,candidates=[],[],[]
        for pid,p in manifest['problems'].items():
            material=p['materials'][role];pdf=material.get('pdf')
            row={'problem_id':pid,'title':p['title'],'memberships':p['memberships'],
                 'markdown_status':material['markdown_status'],'pdf_sha256':(pdf or {}).get('sha256'),
                 'source_url':(material.get('preferred_source') or {}).get('url'),
                 'active_image_count':len(material['assets'])}
            if material['markdown_status']!='ready':unfinished.append(row)
            if not pdf:missing.append(row)
            if material['markdown_status']!='ready' and p['materials'][other]['markdown_status']=='ready':
                pages=0
                if pdf:
                    with fitz.open(corpus/pdf['path']) as document:pages=len(document)
                candidates.append({'problem_id':pid,'title':p['title'],'memberships':p['memberships'],
                    role+'_markdown_status':material['markdown_status'],role+'_pdf':pdf,role+'_pdf_pages':pages})
        remaining[role]={'unfinished':len(unfinished),'statuses':dict(Counter(r['markdown_status'] for r in unfinished)),
                         'candidates':unfinished}
        absent=[{'contest_id':cid,'title':c['title']} for cid,c in manifest['contests'].items()
                if not c['materials'][role].get('pdf')]
        gaps[role]={'problem_pdf_missing':len(missing),'contest_pdf_missing':len(absent),
                    'problem_candidates':missing,'contest_candidates':absent,
                    'missing_recorded_source_does_not_establish_nonexistence':True}
        groups=defaultdict(list)
        for row in candidates:
            for member in row['memberships']:groups[member['contest_id']].append(row['problem_id'])
        queue={'manifest_sha256':manifest_hash,'scope':['ICPC','Olympiad'],
            'candidate_only_not_a_readiness_or_completeness_review':True,
            'problems_with_ready_'+other+'s_and_unready_'+role+'s':len(candidates),
            'candidate_'+role+'_statuses':dict(Counter(r[role+'_markdown_status'] for r in candidates)),
            'candidates_with_'+role+'_pdfs':sum(bool(r[role+'_pdf']) for r in candidates),
            'candidate_'+role+'_pdf_pages':sum(r[role+'_pdf_pages'] for r in candidates),
            role+'_pdf_kinds':dict(Counter(r[role+'_pdf']['kind'] for r in candidates if r[role+'_pdf'])),
            'candidates':candidates,'contest_groups':[
                {'contest_id':cid,'title':manifest['contests'][cid]['title'],'problem_ids':ids}
                for cid,ids in sorted(groups.items())]}
        save(work/('next-'+role+'-queue.json'),queue);queues[role]=len(candidates)
    save(work/'remaining-markdown-work.json',{'manifest_sha256':manifest_hash,
        'complete_source_and_PDF_metadata':reference,'roles':remaining,'full_goal_active':True})
    save(work/'remaining-pdf-gaps.json',{'manifest_sha256':manifest_hash,
        'complete_source_and_PDF_metadata':reference,'roles':gaps})
    books=defaultdict(set)
    for pid,p in manifest['problems'].items():
        material=p['materials']['editorial']
        if material['markdown_status']!='pending':continue
        for source in material['shared_candidates']:
            cid=source['contest_id']
            for key in ('pdf','original_pdf'):
                pdf=manifest['contests'][cid]['materials']['editorial'].get(key)
                if pdf and pdf['sha256']==source.get('source_sha256'):books[cid,key].add(pid)
    rows=[{'contest_id':cid,'contest_title':manifest['contests'][cid]['title'],
           'source_pdf':manifest['contests'][cid]['materials']['editorial'][key],
           'pending_problem_ids':sorted(ids),'pending_editorial_roles':len(ids),
           'ready_statement_roles':sum(manifest['problems'][p]['materials']['statement']['markdown_status']=='ready'
                                       for p in ids)} for (cid,key),ids in books.items()]
    pending=len(set().union(*books.values())) if books else 0
    save(work/'local-pending-editorial-candidate-inventory.json',{'manifest_sha256':manifest_hash,
        'pending_editorial_roles':manifest['counts'].get('markdown_editorial_pending',0),
        'pending_roles_with_candidate_in_retained_contest_PDF_slot':pending,
        'retained_contest_source_pairs':len(rows),'candidates':rows,
        'source_candidates_do_not_establish_problem_coverage_or_complete_editorials':True})
    return queues,pending


def freeze(work, plan, fresh):
    corpus,previous=Path(plan['corpus']),Path(plan['previous_checkpoint'])
    checkpoint=corpus/'checkpoints'/plan['checkpoint_name']
    pending=checkpoint.with_name(checkpoint.name+'.staging')
    if checkpoint.exists() or pending.exists():raise ValueError('Checkpoint destination exists.')
    manifest=read_json(corpus/'manifest.json');fingerprint=sha(corpus/'manifest.json')
    if fingerprint!=plan['expected_manifest_sha256']:raise ValueError('Manifest changed before freeze.')
    old=read_json(previous/'verification.json')
    proof={**copy.deepcopy(old),**copy.deepcopy(fresh)}
    markdown_only=plan.get('mode')=='markdown-only'
    if markdown_only and (plan['pdf_target_ids'] or plan['objects']
            or plan['source_registry_revision']['before_sha256']!=plan['source_registry_revision']['after_sha256']):
        raise ValueError('Markdown-only freeze cannot claim changed native PDFs or source selections.')
    proof['reused_pdf_content_verification']={**old['reused_pdf_content_verification'],
        'mode':('retained-native-proofs-plus-scoped-Markdown-approvals' if markdown_only
                else 'retained-native-proofs-plus-scoped-PDF-and-Markdown-approvals'),
        'previous_corpus_report':{'path':str((previous/'verification.json').relative_to(corpus)),
                                 'sha256':sha(previous/'verification.json')},
        'new_problem_PDFs':len(plan['pdf_target_ids']),'new_global_page_content_comparisons':0,
        'source_stage_receipt':None if markdown_only else str((work/'pdf-component/native-staging-receipt.json').relative_to(corpus))}
    proof['combined_batch_preservation_evidence']={
        'source_registry_revision':plan['source_registry_revision'],
        'new_problem_PDFs':len(plan['pdf_target_ids']),'new_reviewed_Markdown_roles':len(plan['reviewed_targets']),
        'all_prior_PDF_slots_and_payloads_retained':True,
        'all_unrelated_roles_and_metadata_retained':True,
        'native_PDF_audit':None if markdown_only else str((work/'pdf-component/scoped-preservation-audit.json').relative_to(corpus)),
        'integration_mode':plan.get('mode','native-PDF-and-Markdown'),
        'source_selections_byte_identical':markdown_only,
        'Markdown_scope_audit':str((work/'reviewed-scope-audit.json').relative_to(corpus)),
        'source_render_approval':{'path':str((work/'Markdown-approval.json').relative_to(corpus)),
                                  'sha256':sha(work/'Markdown-approval.json')}}
    queues,pending_roles=worklists(work,corpus,manifest,fingerprint,checkpoint)
    write_file(work/'RESUME.md',b'# Verified combined corpus batch\n\nFull Global ICPC/Olympiad goal ACTIVE and INCOMPLETE.\nRead plan.json, remaining-markdown-work.json and remaining-pdf-gaps.json.\nThis source folder is immutable after its checkpoint exists. Runtime records\nremain in the sibling .runtime folder. Continue in a new evidence folder.\n')
    pins=read_json(previous/'review-input-sha256.json')
    revision=plan['source_registry_revision']
    for name,old_hash in list(pins.items()):
        expected=revision['after_sha256'] if name==revision['path'] else old_hash
        if sha(ROOT/name)!=expected:raise ValueError('Previously pinned input changed: '+name)
        pins[name]=expected
    for name,expected in plan['source_installs'].items():
        if sha(ROOT/name)!=expected:raise ValueError('Approved transcription changed before freeze.')
        pins[name]=expected
    for name,expected in plan['script_sha256'].items():
        if sha(ROOT/name)!=expected:raise ValueError('Prepared implementation changed before freeze.')
    for p in work.rglob('*'):
        if p.is_file():pins[str(p.relative_to(ROOT))]=sha(p)
    pending.mkdir()
    for p in work.iterdir():
        if p.is_file() and p.suffix in ('.json','.gz','.md'):os.link(p,pending/p.name)
    os.link(work/'expected-manifest.json.gz',pending/'manifest.json.gz')
    save(pending/'verification.json',proof)
    save(pending/'markdown-sha256.json',{p.name:sha(p) for p in (corpus/'problems').glob('*.md')})
    save(pending/'review-input-sha256.json',pins)
    ready=Counter(r['role'] for r in plan['reviewed_targets'])
    summary={'status':'passed','full_global_export_and_check_passed':True,'exact_closed_scope_global_merge':True,
        'checkpoint_created_at':datetime.now(timezone.utc).isoformat(),'counts':manifest['counts'],
        'manifest_sha256':fingerprint,'verification_report_sha256':sha(pending/'verification.json'),
        'new_problem_PDFs':len(plan['pdf_target_ids']),'new_contest_PDFs':0,
        'new_ready_statement_sections':ready['statement'],'new_ready_editorial_sections':ready['editorial'],
        'updated_whole_Markdown_files':len(plan['target_ids']),
        'unchanged_whole_Markdown_files':len(manifest['problems'])-len(plan['target_ids']),
        'both_sections_ready':sum(all(p['materials'][r]['markdown_status']=='ready' for r in ('statement','editorial'))
                                  for p in manifest['problems'].values()),
        'all_prior_PDF_slots_and_payloads_retained':True,'all_unrelated_roles_and_root_metadata_unchanged':True,
        'immutable_review_input_files':len(pins),'ready_statement_unready_editorial_queue':queues['editorial'],
        'ready_editorial_unready_statement_queue':queues['statement'],
        'pending_editorial_roles_with_unmapped_saved_contest_PDF_candidate':pending_roles,
        'retained_source_work_root':str(work.relative_to(corpus)),
        'full_goal_active':True,'full_goal_complete':False}
    save(pending/'batch-summary.json',summary)
    os.replace(pending,checkpoint)
    write_file(corpus/'verification-current.json',(checkpoint/'verification.json').read_bytes())
    return checkpoint
