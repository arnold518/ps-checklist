"""Prepare, verify, and checkpoint a batch of recovered PDFs without claiming ready Markdown.

Only a prepared closed-contest pilot may enter this merger. Runtime state and logs
live outside immutable source evidence. There are no model or network calls.
"""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
import copy
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import traceback
import re

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import json_text, read_json, split_problem, write_file
from corpus.problem_corpus_pipeline import sha, single_writer


def save(path, value):
    write_file(Path(path), json_text(value).encode())


def counts(manifest):
    result = Counter()
    for problem in manifest['problems'].values():
        for role, material in problem['materials'].items():
            result['markdown_' + role + '_' + material['markdown_status']] += 1
            if material.get('pdf'):
                result['problem_' + role + '_pdf'] += 1
    for contest in manifest['contests'].values():
        for role, material in contest['materials'].items():
            if material.get('pdf'):
                result['contest_' + role + '_pdf'] += 1
    return dict(sorted(result.items()))


def slots(manifest):
    result = {}
    for family in ('problems', 'contests'):
        for identity, entry in manifest[family].items():
            for role, material in entry['materials'].items():
                for key in ('pdf', 'original_pdf'):
                    if material.get(key):
                        result[family, identity, role, key] = material[key]
                for version in material.get('retained_versions', []):
                    result[family, identity, role, 'retained:' + version['version_id']] = version['pdf']
    return result


def images(manifest):
    return {asset['sha256'] for p in manifest['problems'].values()
            for m in p['materials'].values() for asset in m['assets']}


def merge_pdf_recovery(baseline, pilot, role):
    """An explicit role may gain a PDF; prior bodies, sources and slots are protected."""
    if role not in ('statement', 'editorial'):
        raise ValueError('Unknown recovery role.')
    ids, cids = set(pilot['problems']), set(pilot['contests'])
    if not ids or not cids or not ids <= baseline['problems'].keys() or not cids <= baseline['contests'].keys():
        raise ValueError('Pilot identities are outside the baseline.')
    members = {m['problemId'] for cid in cids for m in baseline['contests'][cid]['problems']}
    if ids != members:
        raise ValueError('Pilot does not close over complete contest memberships.')
    if any({m['contest_id'] for m in baseline['problems'][p]['memberships']} - cids for p in ids):
        raise ValueError('Pilot omits another contest membership.')
    for pid in ids:
        old, new = baseline['problems'][pid], pilot['problems'][pid]
        if {k:v for k,v in old.items() if k != 'materials'} != {k:v for k,v in new.items() if k != 'materials'}:
            raise ValueError('Problem root metadata changed.')
        for other in ('statement', 'editorial'):
            if other != role and old['materials'][other] != new['materials'][other]:
                raise ValueError('An unrelated role changed.')
        a, b = old['materials'][role], new['materials'][role]
        if (a.get('pdf') or not b.get('pdf') or b['pdf']['kind'] != 'excerpt'
                or a['markdown_status'] != 'pending' or b['markdown_status'] != 'partial'):
            raise ValueError('PDF recovery requires missing PDF/pending to excerpt/partial.')
        for key in ('direct_sources', 'shared_candidates', 'excluded_sources', 'assets', 'retained_versions'):
            if a.get(key) != b.get(key):
                raise ValueError('Previously recorded sources, assets or versions changed: ' + key)
    for cid in cids:
        old, new = baseline['contests'][cid], pilot['contests'][cid]
        if {k:v for k,v in old.items() if k != 'materials'} != {k:v for k,v in new.items() if k != 'materials'}:
            raise ValueError('Contest identity or lineup changed.')
        for other in ('statement', 'editorial'):
            if other != role and old['materials'][other] != new['materials'][other]:
                raise ValueError('An unrelated contest material changed.')
        for key in ('pdf', 'original_pdf', 'sources', 'source_coverage_reviews'):
            if old['materials'][role].get(key) != new['materials'][role].get(key):
                raise ValueError('Original contest PDF/source changed.')
    result = copy.deepcopy(baseline)
    result['problems'].update(copy.deepcopy(pilot['problems']))
    result['contests'].update(copy.deepcopy(pilot['contests']))
    result['counts'] = counts(result)
    oldslots, newslots = slots(baseline), slots(result)
    if any(newslots.get(key) != value for key, value in oldslots.items()):
        raise ValueError('An existing PDF slot or its provenance changed.')
    if set(newslots) - set(oldslots) != {('problems', p, role, 'pdf') for p in ids}:
        raise ValueError('Unexpected PDF slots were added.')
    if images(baseline) != images(result):
        raise ValueError('PDF-only recovery changed active image assets.')
    return result


def compare_markdown(old, new, pid, role):
    om, ot, ob = split_problem(old, pid)
    nm, nt, nb = split_problem(new, pid)
    if ot != nt or {k:v for k,v in om.items() if k not in ('statement','editorial')} != {
            k:v for k,v in nm.items() if k not in ('statement','editorial')}:
        raise ValueError('Canonical title/root metadata changed.')
    other = 'statement' if role == 'editorial' else 'editorial'
    if om[other] != nm[other] or ob[other] != nb[other]:
        raise ValueError('Previously retained Markdown in the other role changed.')
    if ob[role].strip() or nm[role]['status'] != 'partial' or not nb[role].strip():
        raise ValueError('An existing role body was replaced or an unreviewed role became ready.')


def validate_selector_delta(before, after, ids, role):
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    if changed != ids:
        raise ValueError('Selector revision does not match the exact target problem set.')
    for pid in ids:
        old, new = before.get(pid, {}), after.get(pid, {})
        if old.get(role) or not new.get(role) or {k:v for k,v in new.items() if k != role} != old:
            raise ValueError('Existing source selection changed or an unrelated role was revised.')


def verify_archive(path, receipt):
    if sha(path) != receipt['archive_sha256']:
        raise ValueError('The staged source archive changed.')
    with tarfile.open(path, 'r:gz') as archive:
        actual = {}
        for member in archive:
            if member.isfile():
                if member.name in actual:
                    raise ValueError('Duplicate archive payload path.')
                actual[member.name] = hashlib.sha256(archive.extractfile(member).read()).hexdigest()
    if actual != receipt['payload_sha256']:
        raise ValueError('Staging archive member hashes differ from their source receipt.')


def compare_diagnostics(before, after):
    """Preserve raw diagnostics, allowing only repetition counts to change."""
    identity = lambda r: tuple((k, r[k]) for k in sorted(r) if k != 'messages')
    a = {identity(r): r for r in before.get('pdf_diagnostics', [])}
    b = {identity(r): r for r in after.get('pdf_diagnostics', [])}
    if len(a) != len(before.get('pdf_diagnostics', [])) or len(b) != len(after.get('pdf_diagnostics', [])) or a.keys() != b.keys():
        raise ValueError('PDF diagnostic identity changed; inspect its source before accepting.')
    unique = lambda ms: list(dict.fromkeys(m for m in ms if not re.fullmatch(r'\.\.\. repeated \d+ times\.\.\.', m)))
    for key in a:
        if unique(a[key]['messages']) != unique(b[key]['messages']):
            raise ValueError('PDF diagnostic text changed; isolate its origin before accepting.')
    return {'status':'passed','raw_reports_preserved':True,'diagnostic_identities':len(a),
            'ordered_unique_messages_unchanged':True,'only_repetition_counts_may_differ':True}


def prepare(args):
    work, corpus, checkpoint, pilot = (p.resolve() for p in (args.work, args.corpus, args.checkpoint, args.pilot))
    if not work.is_relative_to(corpus / 'inputs') or Path(args.name).name != args.name or args.name in ('.', '..'):
        raise ValueError('Use corpus inputs for evidence and a single checkpoint name.')
    if work.exists():
        raise ValueError('Use a new immutable evidence directory for preparation.')
    summary = read_json(checkpoint / 'batch-summary.json')
    if (summary['status'] != 'passed' or sha(corpus / 'manifest.json') != summary['manifest_sha256']
            or (corpus / 'verification-current.json').read_bytes() != (checkpoint / 'verification.json').read_bytes()):
        raise ValueError('Current corpus is not the requested verified baseline.')
    baseline, scoped = read_json(corpus / 'manifest.json'), read_json(pilot / 'manifest.json')
    expected = merge_pdf_recovery(baseline, scoped, args.role)
    ids, cids = set(scoped['problems']), set(scoped['contests'])
    checked = read_json(pilot / 'verification.json')
    if checked['counts'] != scoped['counts'] or checked['counts'] != counts(scoped):
        raise ValueError('Scoped verification counts differ from the pilot manifest.')
    audit = read_json(pilot / 'preservation-audit.json')
    if audit.get('counts') != scoped['counts'] or not audit.get('status', '').endswith('passed'):
        raise ValueError('The pilot needs a successful preservation audit with the same counts.')
    selectors = ROOT / 'raw/audit/problem-corpus-sources.json'
    before, after = read_json(selectors), read_json(pilot / 'inputs/source-selections.json')
    validate_selector_delta(before, after, ids, args.role)
    receipt = read_json(args.source_archive.with_suffix('.receipt.json'))
    verify_archive(args.source_archive, receipt)
    with tarfile.open(args.source_archive, 'r:gz') as archive:
        stage = json.loads(archive.extractfile('report.json').read())
        if {r['problemId'] for r in stage['records']} != ids or set(cids) != {stage['contest_id']}:
            raise ValueError('Native source stage does not close over the scoped pilot.')
        for row in stage['records']:
            pdf = scoped['problems'][row['problemId']]['materials'][args.role]['pdf']
            checks = json.loads(archive.extractfile(row['artifact_root'] + '/native-region-checks.json').read())
            if (row['PDF_sha256'] != pdf['sha256'] or row['source'] != pdf['source']
                    or len(checks) != row['regions_checked'] or not checks
                    or not all(c['native_comparison_passed'] for c in checks)):
                raise ValueError('Scoped PDFs differ from independent native source checks.')
    pins = read_json(checkpoint / 'review-input-sha256.json')
    for i, (name, fingerprint) in enumerate(pins.items(), 1):
        if sha(ROOT / name) != fingerprint:
            raise ValueError('Previously pinned input changed: ' + name)
        if i % 20000 == 0:
            print('Previous input pins checked', i, 'of', len(pins), flush=True)
    hashes = read_json(checkpoint / 'markdown-sha256.json')
    if len(hashes) != len(baseline['problems']) or any(sha(corpus / 'problems' / n) != h for n,h in hashes.items()):
        raise ValueError('A previously verified canonical Markdown file changed.')
    for pid in ids:
        compare_markdown((corpus / 'problems' / (pid + '.md')).read_text(),
                         (pilot / 'problems' / (pid + '.md')).read_text(), pid, args.role)
    work.mkdir(parents=True)
    write_file(work / 'source-selections-before.json', selectors.read_bytes())
    write_file(work / 'source-selections-after.json', (pilot / 'inputs/source-selections.json').read_bytes())
    write_file(work / 'native-staging.tar.gz', args.source_archive.read_bytes())
    save(work / 'native-staging-receipt.json', receipt)
    save(work / 'scoped-verification.json', checked)
    save(work / 'scoped-preservation-audit.json', audit)
    save(work / 'baseline-markdown-sha256.json', hashes)
    write_file(work / 'expected-manifest.json.gz', gzip.compress(json_text(expected).encode(), mtime=0))
    write_file(work / 'pilot-manifest.json.gz', gzip.compress(json_text(scoped).encode(), mtime=0))
    objects = {}
    for pid in ids:
        write_file(work / 'pilot-markdown' / (pid + '.md'), (pilot / 'problems' / (pid + '.md')).read_bytes())
        pdf = scoped['problems'][pid]['materials'][args.role]['pdf']
        incoming = (pilot / pdf['path']).resolve()
        if sha(incoming) != pdf['sha256']:
            raise ValueError('A scoped PDF payload changed.')
        write_file(work / 'objects' / (pdf['sha256'] + '.pdf'), incoming.read_bytes())
        objects[pdf['sha256']] = sha(incoming)
    scripts = {str(p.relative_to(ROOT)):sha(p) for p in [Path(__file__),
        ROOT / 'corpus/problem_corpus_pipeline.py', ROOT / 'corpus/batches/problem_corpus_shared_book.py',
        ROOT / 'tests/corpus/test_problem_corpus_merge.py', ROOT / 'corpus/export_problem_corpus.py',
        ROOT / 'corpus/check_problem_corpus.py']}
    revisions = {'path':str(selectors.relative_to(ROOT)), 'before_sha256':sha(work / 'source-selections-before.json'),
                 'after_sha256':sha(work / 'source-selections-after.json'), 'target_ids':sorted(ids), 'role':args.role}
    save(work / 'intentional-input-revisions.json', {'prior_pins_checked':len(pins),
        'all_previous_pins_unchanged_before_install':True, 'changed_previously_pinned_inputs':{revisions['path']:revisions}})
    save(work / 'plan.json', {'status':'prepared', 'corpus':str(corpus), 'previous_checkpoint':str(checkpoint),
        'checkpoint_name':args.name, 'role':args.role, 'target_ids':sorted(ids), 'contest_ids':sorted(cids),
        'baseline_manifest_sha256':summary['manifest_sha256'], 'expected_manifest_sha256':hashlib.sha256(json_text(expected).encode()).hexdigest(),
        'source_registry_revision':revisions, 'objects':objects, 'counts':expected['counts'],
        'script_sha256':scripts, 'old_pdf_slots':len(slots(baseline)), 'new_pdf_slots':len(slots(expected)),
        'unique_pdf_payloads':len({p['sha256'] for p in slots(expected).values()}),
        'active_images':len(images(expected)), 'new_ready_roles':0,
        'prepared_at':datetime.now(timezone.utc).isoformat(), 'full_goal_active':True, 'full_goal_complete':False})
    print('Prepared reusable global merge:', len(ids), 'new native PDFs;', len(pins), 'prior pins checked.', flush=True)


def runtime(work):
    return work.with_name(work.name + '.runtime')


def state(work, status, phase, **extra):
    save(runtime(work) / 'state.json', {'status':status, 'phase':phase, 'pid':os.getpid(),
         'time':datetime.now(timezone.utc).isoformat(), **extra})
    print(status, phase, flush=True)


def process_alive(pid):
    return Path('/proc', str(pid)).exists()


@contextmanager
def global_writer(work, corpus):
    with single_writer(corpus), single_writer(runtime(work)):
        try:
            yield
        except BaseException:
            state(work,'failed','inspect-before-resuming',traceback=traceback.format_exc())
            raise


def recover_interrupted_check(work):
    """Explicitly retain a dead check's records before allowing a fresh check."""
    work = work.resolve()
    plan = read_json(work / 'plan.json')
    with single_writer(Path(plan['corpus'])), single_writer(runtime(work)):
        record_path = runtime(work) / 'check-process.json'
        record = read_json(record_path)
        if record['status'] != 'running' or any(process_alive(record[k]) for k in ('pid', 'parent_pid')):
            raise ValueError('Recovery requires a confirmed absent check and parent process.')
        if (work / 'check-completed.json').exists():
            raise ValueError('A completed check must be reused, not restarted.')
        report = work / 'global-verification.json'
        if report.exists() and report.stat().st_size:
            raise ValueError('Inspect the retained nonempty report before recovering this check.')
        if sha(Path(plan['corpus']) / 'manifest.json') != plan['expected_manifest_sha256']:
            raise ValueError('The saved export changed before check recovery.')
        archived = runtime(work) / ('interrupted-check-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
        archived.mkdir()
        for path in [record_path, runtime(work) / 'check.log', report, runtime(work) / 'state.json']:
            if path.exists():
                os.replace(path, archived / path.name)
        save(archived / 'recovery-audit.json', {'status':'confirmed-stopped-check-retained-for-recovery',
            'check_pid':record['pid'], 'parent_pid':record['parent_pid'],
            'both_processes_absent':True, 'completed_check_receipt_absent':True,
            'manifest_sha256':plan['expected_manifest_sha256'],
            'reuses_successful_export':True, 'recorded_at':datetime.now(timezone.utc).isoformat()})
        state(work, 'interrupted', 'saved-export-ready-for-check-resume', retained_records=str(archived))
        return archived


def reviewed_test_revisions(work, pins):
    """Permit only explicit test-only changes with both original byte versions retained."""
    path = work / 'reviewed-test-input-revisions.json'
    if not path.exists():
        return {}
    rows = read_json(path)['revisions']
    result = {}
    for row in rows:
        name = row['path']
        relative = Path(name)
        if (relative.is_absolute() or not relative.parts or '..' in relative.parts or relative.parts[0] != 'tests'
                or relative.suffix != '.py' or name in result or not row.get('reason')):
            raise ValueError('An unrelated test revision must name one reviewed Python test file.')
        if pins.get(name) != row['before_sha256']:
            raise ValueError('The test revision does not match its previous input pin.')
        for key, fingerprint in [('previous_bytes',row['before_sha256']), ('current_bytes',row['after_sha256'])]:
            retained = (work / row[key]).resolve()
            if not retained.is_relative_to(work.resolve()) or sha(retained) != fingerprint:
                raise ValueError('Both test byte versions must be retained under this evidence directory.')
        if sha(ROOT / name) != row['after_sha256']:
            raise ValueError('The reviewed test changed again after its revision was recorded.')
        result[name] = row
    return result


def child(work, label, command, report=None):
    record_path = runtime(work) / (label + '-process.json')
    if record_path.exists():
        previous = read_json(record_path)
        if process_alive(previous['pid']) or previous['status'] != 'complete':
            raise ValueError('Inspect the previous ' + label + ' process before resuming.')
    log_path = runtime(work) / (label + '.log')
    with log_path.open('x') as log:
        output = report.open('x') if report else log
        try:
            process = subprocess.Popen(command, stdout=output, stderr=log)
            record = {'pid':process.pid, 'parent_pid':os.getpid(), 'status':'running', 'command':command}
            save(record_path, record)
            code = process.wait()
        finally:
            if report:
                output.close()
    record.update(status='complete' if code == 0 else 'failed', returncode=code)
    save(record_path, record)
    if code:
        raise subprocess.CalledProcessError(code, command)


def freeze(work, plan, manifest, verification):
    corpus, previous = Path(plan['corpus']), Path(plan['previous_checkpoint'])
    checkpoint = corpus / 'checkpoints' / plan['checkpoint_name']
    pending = checkpoint.with_name(checkpoint.name + '.staging')
    if checkpoint.exists() or pending.exists():
        raise ValueError('Checkpoint destination already exists.')
    old = read_json(previous / 'verification.json')
    proof = copy.deepcopy(verification)
    for key, value in old.items():
        if key.endswith('_preservation_evidence') or key in ('native_embedded_image_component_verification','known_source_completeness_findings'):
            proof[key] = copy.deepcopy(value)
    manifest_hash = sha(corpus / 'manifest.json')
    reference = {'path':str((checkpoint / 'manifest.json.gz').relative_to(corpus)),
                 'uncompressed_sha256':manifest_hash, 'format':'gzip-json'}
    remaining, gaps = {}, {}
    for role in ('statement','editorial'):
        unfinished, missing = [], []
        for pid, problem in manifest['problems'].items():
            material = problem['materials'][role]
            row = {'problem_id':pid,'title':problem['title'],'memberships':problem['memberships'],
                   'markdown_status':material['markdown_status'],'pdf_sha256':(material.get('pdf') or {}).get('sha256'),
                   'source_url':(material.get('preferred_source') or {}).get('url'),'active_image_count':len(material['assets'])}
            if material['markdown_status'] != 'ready':unfinished.append(row)
            if not material.get('pdf'):missing.append(row)
        absent_contests = [{'contest_id':cid,'title':c['title']} for cid,c in manifest['contests'].items() if not c['materials'][role].get('pdf')]
        remaining[role] = {'unfinished':len(unfinished),'statuses':dict(Counter(r['markdown_status'] for r in unfinished)),'candidates':unfinished}
        gaps[role] = {'problem_pdf_missing':len(missing),'contest_pdf_missing':len(absent_contests),
                      'problem_candidates':missing,'contest_candidates':absent_contests,'missing_recorded_source_does_not_establish_nonexistence':True}
    save(work / 'remaining-markdown-work.json', {'manifest_sha256':manifest_hash,'complete_source_and_PDF_metadata':reference,'roles':remaining,'full_goal_active':True})
    save(work / 'remaining-pdf-gaps.json', {'manifest_sha256':manifest_hash,'complete_source_and_PDF_metadata':reference,'roles':gaps})
    queue_sizes = {}
    for role, other in [('editorial','statement'),('statement','editorial')]:
        name = 'next-' + role + '-queue.json'
        queue = read_json(previous / name)
        ids = {pid for pid,p in manifest['problems'].items() if p['materials'][other]['markdown_status']=='ready' and p['materials'][role]['markdown_status']!='ready'}
        if ids != {r['problem_id'] for r in queue['candidates']}:
            raise ValueError('PDF-only recovery unexpectedly changed a ready-role queue.')
        if any(r[role + '_pdf'] != manifest['problems'][r['problem_id']]['materials'][role]['pdf'] for r in queue['candidates']):
            raise ValueError('Queue PDF metadata needs an explicit updater for this recovery.')
        queue['manifest_sha256'] = manifest_hash
        save(work / name, queue);queue_sizes[role] = len(ids)
    books = defaultdict(set)
    for pid,p in manifest['problems'].items():
        material = p['materials']['editorial']
        if material['markdown_status'] != 'pending':continue
        for source in material['shared_candidates']:
            cid = source['contest_id']
            for key in ('pdf','original_pdf'):
                pdf = manifest['contests'][cid]['materials']['editorial'].get(key)
                if pdf and pdf['sha256'] == source.get('source_sha256'):books[cid,key].add(pid)
    book_rows = [{'contest_id':cid,'contest_title':manifest['contests'][cid]['title'],
                  'source_pdf':manifest['contests'][cid]['materials']['editorial'][key],
                  'pending_problem_ids':sorted(ids),'pending_editorial_roles':len(ids),
                  'ready_statement_roles':sum(manifest['problems'][p]['materials']['statement']['markdown_status']=='ready' for p in ids)} for (cid,key),ids in books.items()]
    pending_roles = len(set().union(*books.values())) if books else 0
    save(work / 'local-pending-editorial-candidate-inventory.json', {'manifest_sha256':manifest_hash,
        'pending_editorial_roles':manifest['counts'].get('markdown_editorial_pending',0),
        'pending_roles_with_candidate_in_retained_contest_PDF_slot':pending_roles,
        'retained_contest_source_pairs':len(book_rows),'candidates':book_rows,
        'source_candidates_do_not_establish_problem_coverage_or_complete_editorials':True})
    proof['reused_pdf_content_verification'] = {**old['reused_pdf_content_verification'],
        'mode':'prior-native-proofs-retained-plus-source-compared-recovered-PDFs',
        'previous_corpus_report':{'path':str((previous/'verification.json').relative_to(corpus)),'sha256':sha(previous/'verification.json')},
        'new_problem_PDFs':len(plan['target_ids']),'new_global_page_content_comparisons':0,
        'source_stage_receipt':str((work/'native-staging-receipt.json').relative_to(corpus))}
    proof['batch_PDF_recovery_preservation_evidence'] = {'source_registry_revision':plan['source_registry_revision'],
        'new_problem_PDFs':len(plan['target_ids']),'all_prior_PDF_slots_retained':True,
        'all_other_role_bodies_metadata_and_assets_retained':True,'no_new_ready_Markdown_claims':True,
        'scoped_preservation_audit':str((work/'scoped-preservation-audit.json').relative_to(corpus)),
        'source_stage_archive_sha256':sha(work/'native-staging.tar.gz')}
    write_file(work/'RESUME.md', ('# Verified PDF recovery batch\n\nFull Global ICPC/Olympiad goal ACTIVE and INCOMPLETE.\nRead plan.json and remaining-markdown-work.json. This source folder is immutable\nafter the checkpoint exists. Continue using the reusable pipeline in a new folder.\nUnreviewed PDF Markdown stays partial; native errors/context/assets/versions remain.\nRuntime logs and process receipts are outside this pinned folder.\n').encode())
    pending.mkdir(parents=True)
    for file in work.iterdir():
        if file.is_file() and file.suffix in ('.json','.gz','.md'):
            os.link(file, pending / file.name)
    os.link(work/'expected-manifest.json.gz', pending/'manifest.json.gz')
    save(pending/'verification.json',proof)
    save(pending/'markdown-sha256.json',{p.name:sha(p) for p in (corpus/'problems').glob('*.md')})
    pins = read_json(previous/'review-input-sha256.json')
    test_revisions = reviewed_test_revisions(work, pins)
    if test_revisions:
        proof['unrelated_test_input_revision_preservation_evidence'] = {
            'previous_evidence':copy.deepcopy(old.get('unrelated_test_input_revision_preservation_evidence')),
            'revisions':test_revisions, 'historical_test_results_are_not_rerun_claims':True}
        save(pending/'verification.json',proof)
    revision = plan['source_registry_revision']
    for name, fingerprint in list(pins.items()):
        expected = (revision['after_sha256'] if name == revision['path'] else
                    test_revisions[name]['after_sha256'] if name in test_revisions else fingerprint)
        if sha(ROOT/name) != expected:raise ValueError('Pinned source changed before freeze: '+name)
        pins[name] = expected
    for file in work.rglob('*'):
        if file.is_file():pins[str(file.relative_to(ROOT))]=sha(file)
    pins.update(plan['script_sha256'])
    save(pending/'review-input-sha256.json',pins)
    summary = {'status':'passed','full_global_export_and_check_passed':True,'exact_closed_scope_global_merge':True,
        'checkpoint_created_at':datetime.now(timezone.utc).isoformat(),'counts':manifest['counts'],
        'manifest_sha256':manifest_hash,'verification_report_sha256':sha(pending/'verification.json'),
        'new_problem_PDFs':len(plan['target_ids']),'new_contest_PDFs':0,'new_ready_statement_sections':0,'new_ready_editorial_sections':0,
        'updated_whole_Markdown_files':len(plan['target_ids']),'unchanged_whole_Markdown_files':len(manifest['problems'])-len(plan['target_ids']),
        'both_sections_ready':sum(all(p['materials'][r]['markdown_status']=='ready' for r in ('statement','editorial')) for p in manifest['problems'].values()),
        'all_prior_PDF_slots_and_payloads_retained':True,'all_unrelated_roles_and_root_metadata_unchanged':True,
        'immutable_review_input_files':len(pins),'ready_statement_unready_editorial_queue':queue_sizes['editorial'],
        'ready_editorial_unready_statement_queue':queue_sizes['statement'],
        'pending_editorial_roles_with_unmapped_saved_contest_PDF_candidate':pending_roles,
        'retained_source_work_root':str(work.relative_to(corpus)), 'previous_goal_turn_classification':'progress',
        'full_goal_active':True,'full_goal_complete':False}
    save(pending/'batch-summary.json',summary)
    os.replace(pending,checkpoint)
    write_file(corpus/'verification-current.json',(checkpoint/'verification.json').read_bytes())
    return checkpoint


def run(work):
    work = work.resolve();runtime(work).mkdir(parents=True,exist_ok=True)
    plan = read_json(work/'plan.json');corpus = Path(plan['corpus'])
    with global_writer(work, corpus):
        for name,fingerprint in plan['script_sha256'].items():
            if sha(ROOT/name)!=fingerprint:raise ValueError('Prepared execution code changed: '+name)
        checkpoint = corpus / 'checkpoints' / plan['checkpoint_name']
        if checkpoint.exists():
            summary = read_json(checkpoint / 'batch-summary.json')
            if (summary['status'] != 'passed' or sha(corpus/'manifest.json') != plan['expected_manifest_sha256']
                    or summary['manifest_sha256'] != plan['expected_manifest_sha256']
                    or sha(checkpoint/'verification.json') != summary['verification_report_sha256']):
                raise ValueError('An existing checkpoint does not match this completed merge.')
            current = corpus/'verification-current.json'
            allowed = {sha(checkpoint/'verification.json'), sha(Path(plan['previous_checkpoint'])/'verification.json')}
            if sha(current) not in allowed:
                raise ValueError('The current report changed outside this checkpoint transaction.')
            if current.read_bytes() != (checkpoint/'verification.json').read_bytes():
                write_file(current,(checkpoint/'verification.json').read_bytes())
            state(work,'complete','integrated-verified-and-frozen',checkpoint=str(checkpoint))
            return
        if shutil.disk_usage(corpus).free < 2*(corpus/'manifest.json').stat().st_size + 64*1024**2:
            raise ValueError('Insufficient disk space for atomic global export.')
        revision = plan['source_registry_revision'];selector = ROOT/revision['path']
        if not (work/'installed.json').exists():
            if sha(corpus/'manifest.json') != plan['baseline_manifest_sha256'] or sha(selector) != revision['before_sha256']:
                raise ValueError('Global baseline or source registry changed before installation.')
            state(work,'running','install-reviewed-PDF-source-selections')
            for fingerprint in plan['objects']:
                path = corpus/'objects'/(fingerprint+'.pdf')
                if path.exists():
                    if sha(path)!=fingerprint:raise ValueError('Existing content-addressed object changed.')
                else:write_file(path,(work/'objects'/(fingerprint+'.pdf')).read_bytes())
            write_file(selector,(work/'source-selections-after.json').read_bytes())
            save(work/'installed.json',{'source_registry_sha256':sha(selector),'new_PDF_objects':list(plan['objects'])})
        if sha(selector)!=revision['after_sha256']:raise ValueError('Installed source registry changed.')
        if not (work/'export-completed.json').exists():
            state(work,'running','full-global-export')
            child(work,'export',[sys.executable,'corpus/export_problem_corpus.py','--output',str(corpus),'--catalog',str(corpus/'inputs/catalog.json'),'--archive-index',str(corpus/'inputs/archive-index.json'),'--extract','--assemble','--scan-visuals'])
            save(work/'export-completed.json',{'manifest_sha256':sha(corpus/'manifest.json'),'successful':True})
        if sha(corpus/'manifest.json')!=plan['expected_manifest_sha256']:
            raise ValueError('Global export differs from the exact approved pilot merge.')
        current = read_json(corpus/'manifest.json')
        hashes = read_json(work/'baseline-markdown-sha256.json')
        changed = {Path(n).stem for n,h in hashes.items() if sha(corpus/'problems'/n)!=h}
        if changed != set(plan['target_ids']):raise ValueError('Unexpected canonical Markdown revisions.')
        for pid in changed:
            if (corpus/'problems'/(pid+'.md')).read_bytes()!=(work/'pilot-markdown'/(pid+'.md')).read_bytes():
                raise ValueError('Global role differs from the checked pilot Markdown.')
        if not (work/'check-completed.json').exists():
            state(work,'running','full-global-check')
            child(work,'check',[sys.executable,'corpus/check_problem_corpus.py','--output',str(corpus),'--progress'],work/'global-verification.json')
            save(work/'check-completed.json',{'manifest_sha256':sha(corpus/'manifest.json'),'report_sha256':sha(work/'global-verification.json'),'successful':True})
        completed = read_json(work/'check-completed.json')
        if (completed['manifest_sha256'] != plan['expected_manifest_sha256'] or
                completed['report_sha256'] != sha(work/'global-verification.json')):
            raise ValueError('The completed check receipt does not match its report and manifest.')
        proof = read_json(work/'global-verification.json');previous = Path(plan['previous_checkpoint'])
        old = read_json(previous/'verification.json')
        if proof['counts']!=plan['counts'] or proof['pdf_slots']!=plan['new_pdf_slots'] or proof['unique_pdf_files']!=plan['unique_pdf_payloads'] or proof['unique_markdown_images']!=plan['active_images']:
            raise ValueError('Global verification counts differ from the checked merge.')
        for key in ('reviewed_pdf_transcriptions','source_receipts','compiled_packets','retained_editorial_versions','preserved_contest_originals','problems','contests'):
            if proof[key]!=old[key]:raise ValueError('Unrelated verification count changed: '+key)
        save(work/'diagnostic-review.json',compare_diagnostics(old,proof))
        state(work,'running','freeze-verified-checkpoint')
        checkpoint=freeze(work,plan,current,proof)
        state(work,'complete','integrated-verified-and-frozen',checkpoint=str(checkpoint))


def main():
    parser=ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    prep=sub.add_parser('prepare')
    prep.add_argument('--corpus',type=Path,required=True);prep.add_argument('--checkpoint',type=Path,required=True)
    prep.add_argument('--pilot',type=Path,required=True);prep.add_argument('--source-archive',type=Path,required=True)
    prep.add_argument('--role',choices=['statement','editorial'],default='editorial')
    prep.add_argument('--work',type=Path,required=True);prep.add_argument('--name',required=True)
    execute=sub.add_parser('run');execute.add_argument('--work',type=Path,required=True)
    recover=sub.add_parser('recover-interrupted-check');recover.add_argument('--work',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='prepare':prepare(args)
    elif args.command=='recover-interrupted-check':recover_interrupted_check(args.work)
    else:run(args.work)


if __name__=='__main__':
    main()
