"""Install checked native source repairs, retaining retired PDFs and input bytes.

This is a distinct transaction from missing-PDF recovery and Markdown-only work.
It uses the existing exporter/checker and freezes only after their full passes.
"""
from argparse import ArgumentParser
from datetime import datetime, timezone
import copy
import gzip
import hashlib
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import DEFAULT_TRANSCRIPTIONS, json_text, read_json, write_file
from corpus.batches.problem_corpus_checkpoint import worklists
from corpus.batches.problem_corpus_merge import child, compare_diagnostics, global_writer, images, slots, state
from corpus.problem_corpus_pipeline import save, sha
from corpus.batches.problem_corpus_source_transition import compose, retained_slots
from storage.archive import LOCAL_ROOT


def prepare(args):
    corpus, previous, stage, work = (p.resolve() for p in
                                    (args.corpus, args.previous_checkpoint, args.stage, args.work))
    if (work.exists() or not work.is_relative_to(corpus/'inputs')
            or Path(args.name).name != args.name or args.name in ('.', '..')):
        raise ValueError('Use a new corpus input directory and one checkpoint name.')
    old = read_json(previous/'batch-summary.json')
    receipt = read_json(stage/'scope-completed.json')
    if (old['status'] != 'passed' or sha(corpus/'manifest.json') != old['manifest_sha256']
            or old['manifest_sha256'] != receipt['dependency_expected_manifest_sha256']
            or (corpus/'verification-current.json').read_bytes() != (previous/'verification.json').read_bytes()
            or receipt['manifest_sha256'] != sha(stage/'scope/manifest.json')
            or receipt['verification_sha256'] != sha(stage/'scope/verification.json')):
        raise ValueError('The replacement scope needs its exact completed, verified predecessor.')
    baseline = read_json(corpus/'manifest.json')
    before, after = (read_json(stage/'scope'/name) for name in ('baseline-manifest.json', 'manifest.json'))
    vault = read_json(stage/'retained-originals/versions.json')
    cid = vault['contest_id']; targets = {r['problem_id'] for r in vault['problems']}
    material = read_json(stage/'scope/inputs/catalog.json')['data']['contests'][0]['materials'][0]
    url, aid = material['url'], material['archiveId']
    after_archives = read_json(stage/'scope/inputs/archive-index.json')
    fingerprint = after_archives[aid]['sha256']
    expected = compose(baseline, before, after, targets, cid, 'statement', url, fingerprint)
    retired = read_json(stage/'retired-slot-index.json')['records']
    retained_slots(baseline, expected, retired)
    for row in retired:
        if sha(stage/'retained-originals'/row['payload']) != row['pdf']['sha256']:
            raise ValueError('A retired native PDF changed.')
    hashes = read_json(previous/'markdown-sha256.json')
    if set(hashes) != {p.name for p in (corpus/'problems').glob('*.md')} or any(
            sha(corpus/'problems'/name) != h for name, h in hashes.items()):
        raise ValueError('Canonical Markdown changed after verification.')
    for pid in targets:
        if sha(stage/'retained-originals/problems'/(pid+'.md')) != hashes[pid+'.md']:
            raise ValueError('The retired Markdown is not the exact verified original.')
    pins = read_json(previous/'review-input-sha256.json')
    for name, h in pins.items():
        if sha(ROOT/name) != h:
            raise ValueError('A previously pinned input changed: '+name)
    # Construct the full catalog by adding only this actual native publication.
    catalog_path = corpus/'inputs/catalog.json'
    catalog = read_json(catalog_path); new_catalog = copy.deepcopy(catalog)
    found = [c for c in new_catalog['data']['contests'] if c['id'] == cid]
    if len(found) != 1 or material in found[0]['materials']:
        raise ValueError('The complete publication must be one new contest material.')
    found[0]['materials'].insert(0, material)
    old_archives = read_json(corpus/'inputs/archive-index.json')
    if aid in old_archives or after_archives != {**old_archives, aid: after_archives[aid]}:
        raise ValueError('Archive metadata may add only the checked native publication.')
    selectors_path = ROOT/'raw/audit/problem-corpus-sources.json'
    selectors, new_selectors = read_json(selectors_path), read_json(stage/'scope/inputs/source-selections.json')
    reconstructed = copy.deepcopy(selectors)
    for pid in targets:
        selection = new_selectors[pid]['statement']
        prior = selectors[pid]['statement']
        if selection != {**prior, 'url': url, 'source_sha256': fingerprint, 'language': 'en'}:
            raise ValueError('A replacement source changed an unrelated selection or locator.')
        reconstructed[pid]['statement'] = selection
    if reconstructed != new_selectors:
        raise ValueError('An unrelated source selection changed.')
    coverage_path = ROOT/'raw/audit/problem-corpus-coverage.json'
    coverage, new_coverage = read_json(coverage_path), read_json(stage/'scope/inputs/coverage-reviews.json')
    if ({k: v for k, v in coverage.items() if k != 'sources'} != {
            k: v for k, v in new_coverage.items() if k != 'sources'}
            or new_coverage['sources'][:-1] != coverage['sources']
            or (new_coverage['sources'][-1]['contest_id'], new_coverage['sources'][-1]['role'],
                new_coverage['sources'][-1]['url'], new_coverage['sources'][-1]['source_sha256'])
            != (cid, 'statement', url, fingerprint)):
        raise ValueError('Only one checked complete native coverage/order review may be added.')
    revisions = {str(path.relative_to(ROOT)): value for path, value in (
        (catalog_path, new_catalog), (corpus/'inputs/archive-index.json', after_archives),
        (selectors_path, new_selectors), (coverage_path, new_coverage))}
    new_archive = stage/'archive'/fingerprint
    if sha(new_archive) != fingerprint:
        raise ValueError('The complete native publication payload changed.')
    work.mkdir()
    input_revisions = {}
    for name, value in revisions.items():
        write_file(work/'before'/name, (ROOT/name).read_bytes())
        save(work/'after'/name, value)
        input_revisions[name] = {'before_sha256': sha(work/'before'/name),
                                 'after_sha256': sha(work/'after'/name)}
    installs = {}
    reviews = []
    for pid in sorted(targets):
        prefix = Path('problems')/(pid+'.statement')
        md, js = Path(str(prefix)+'.md'), Path(str(prefix)+'.json')
        review = read_json(stage/'scope/inputs/transcriptions'/js)
        files = [md, js] + [Path('assets')/Path(a['path']).name for a in review['assets']]
        if review['status'] != 'ready' or review['markdown_sha256'] != sha(stage/'scope/inputs/transcriptions'/md):
            raise ValueError('A replacement transcription is not its checked ready body.')
        for relative in files:
            source = stage/'scope/inputs/transcriptions'/relative
            destination = DEFAULT_TRANSCRIPTIONS/relative
            h = sha(source); name = str(destination.relative_to(ROOT))
            if destination.exists() and sha(destination) != h:
                raise ValueError('An existing source transcription requires another explicit reconciliation.')
            write_file(work/'install-files'/name, source.read_bytes()); installs[name] = h
        write_file(work/'expected-markdown'/(pid+'.md'), (stage/'scope/problems'/(pid+'.md')).read_bytes())
        reviews.append({'problem_id': pid, 'role': 'statement',
                        'markdown_sha256': sha(stage/'scope/inputs/transcriptions'/md),
                        'review_sha256': sha(stage/'scope/inputs/transcriptions'/js)})
    shutil.copytree(stage/'retained-originals', work/'retained-originals')
    write_file(work/'retired-slot-index.json', (stage/'retired-slot-index.json').read_bytes())
    for name in ('scope-completed.json', 'global-composition-preview.json', 'prepare.py'):
        write_file(work/'scoped-evidence'/name, (stage/name).read_bytes())
    for name in ('manifest.json', 'baseline-manifest.json', 'verification.json'):
        write_file(work/'scoped-evidence'/name, (stage/'scope'/name).read_bytes())
    write_file(work/'new-archives'/fingerprint, new_archive.read_bytes())
    write_file(work/'baseline-markdown-sha256.json', (previous/'markdown-sha256.json').read_bytes())
    write_file(work/'expected-manifest.json.gz', gzip.compress(json_text(expected).encode(), mtime=0))
    save(work/'Markdown-approval.json', {'status': 'checked-native-source-transition', 'records': reviews,
        'original_source_render_approval': str((ROOT/receipt['dependency_work']/'retained-source-and-render-evidence/source-render-approval.json').relative_to(ROOT)),
        'only_source_archive_identity_adapted_to_checked_local_publication': True})
    names = ['corpus/batches/problem_corpus_replace.py', 'corpus/batches/problem_corpus_source_transition.py',
             'corpus/batches/problem_corpus_checkpoint.py', 'corpus/batches/problem_corpus_merge.py',
             'tests/corpus/test_problem_corpus_source_transition.py', 'tests/corpus/test_problem_corpus_replace.py']
    scripts = {name: sha(ROOT/name) for name in names}
    for name in names: write_file(work/'implementation'/name, (ROOT/name).read_bytes())
    plan = {'status': 'prepared', 'mode': 'native-source-version-replacement', 'corpus': str(corpus),
        'previous_checkpoint': str(previous), 'checkpoint_name': args.name, 'contest_id': cid,
        'baseline_manifest_sha256': old['manifest_sha256'],
        'expected_manifest_sha256': hashlib.sha256(json_text(expected).encode()).hexdigest(),
        'target_ids': sorted(targets), 'input_revisions': input_revisions, 'source_installs': installs,
        'archive_installs': [fingerprint], 'reviewed_targets': reviews, 'script_sha256': scripts,
        'retired_slot_index_sha256': sha(work/'retired-slot-index.json'),
        'retired_version_index_sha256': sha(work/'retained-originals/versions.json'),
        'counts': expected['counts'], 'pdf_slots': len(slots(expected)),
        'unique_pdf_files': len({p['sha256'] for p in slots(expected).values()}),
        'unique_markdown_images': len(images(expected)), 'prepared_at': datetime.now(timezone.utc).isoformat(),
        'full_goal_active': True, 'full_goal_complete': False}
    save(work/'plan.json', plan)
    save(work/'prepared-inputs.json', {str(p.relative_to(work)): sha(p) for p in work.rglob('*') if p.is_file()})
    print('Prepared four native source repairs with exact retired PDF/Markdown versions.', flush=True)


def freeze(work, plan, fresh):
    corpus, previous = Path(plan['corpus']), Path(plan['previous_checkpoint'])
    checkpoint = corpus/'checkpoints'/plan['checkpoint_name']; pending = checkpoint.with_name(checkpoint.name+'.staging')
    if checkpoint.exists() or pending.exists():
        raise ValueError('The source-transition checkpoint destination already exists.')
    if sha(corpus/'manifest.json') != plan['expected_manifest_sha256']:
        raise ValueError('The checked transition manifest changed.')
    if hashlib.sha256(gzip.decompress((work/'expected-manifest.json.gz').read_bytes())).hexdigest() != plan['expected_manifest_sha256']:
        raise ValueError('The retained expected manifest differs from the checked export.')
    manifest = read_json(corpus/'manifest.json'); old = read_json(previous/'verification.json')
    proof = {**copy.deepcopy(old), **copy.deepcopy(fresh)}
    proof.pop('combined_batch_preservation_evidence', None)
    proof['reused_pdf_content_verification'] = {
        **copy.deepcopy(old['reused_pdf_content_verification']),
        'mode': 'retained-prior-proofs-plus-checked-native-source-transition',
        'previous_corpus_report': {'path': str((previous/'verification.json').relative_to(corpus)),
                                   'sha256': sha(previous/'verification.json')},
        'new_problem_PDFs': 0, 'replaced_problem_PDFs': len(plan['target_ids']),
        'replaced_contest_PDFs': 1,
        'source_stage_receipt': str((work/'scoped-evidence/scope-completed.json').relative_to(corpus))}
    if (sha(work/'retired-slot-index.json') != plan['retired_slot_index_sha256']
            or sha(work/'retained-originals/versions.json') != plan['retired_version_index_sha256']):
        raise ValueError('The prepared retired version records changed.')
    retired = read_json(work/'retired-slot-index.json')['records']
    for row in retired:
        if sha(work/'retained-originals'/row['payload']) != row['pdf']['sha256']:
            raise ValueError('A retained native PDF changed before freezing.')
    hashes = read_json(previous/'markdown-sha256.json')
    for pid in plan['target_ids']:
        if sha(work/'retained-originals/problems'/(pid+'.md')) != hashes[pid+'.md']:
            raise ValueError('A retained original Markdown version changed.')
    proof['native_source_version_transition_evidence'] = {
        'retired_slot_index': {'path': str((work/'retired-slot-index.json').relative_to(corpus)),
                               'sha256': sha(work/'retired-slot-index.json')},
        'input_revisions': plan['input_revisions'], 'retired_PDF_payloads_rehashed': len(retired),
        'retired_statement_graphics_incomplete': True, 'retired_problem_Markdown_versions': len(plan['target_ids']),
        'all_unrelated_PDF_slots_and_source_versions_unchanged': True,
        'all_prior_PDF_payloads_retained': True, 'all_unrelated_Markdown_and_assets_unchanged': True,
        'scoped_native_page_comparisons': {'path': str((work/'scoped-evidence/verification.json').relative_to(corpus)),
                                         'sha256': sha(work/'scoped-evidence/verification.json')},
        'previous_verification': {'path': str((previous/'verification.json').relative_to(corpus)),
                                  'sha256': sha(previous/'verification.json')}}
    fingerprint = sha(corpus/'manifest.json')
    queues, pending_roles = worklists(work, corpus, manifest, fingerprint, checkpoint)
    write_file(work/'RESUME.md', b'# Verified native source transition\n\nGlobal ICPC/Olympiad goal ACTIVE and INCOMPLETE.\nRetired defective sources are preserved in retained-originals, with their actual\nsource identities and exact Markdown bytes. Continue in a new work folder.\n')
    pins = read_json(previous/'review-input-sha256.json')
    for name, old_hash in list(pins.items()):
        h = plan['input_revisions'].get(name, {}).get('after_sha256', old_hash)
        if sha(ROOT/name) != h: raise ValueError('A previously pinned input changed: '+name)
        pins[name] = h
    for name, h in plan['source_installs'].items():
        if sha(ROOT/name) != h: raise ValueError('An installed transcription changed.')
        pins[name] = h
    for name, h in plan['script_sha256'].items():
        if sha(ROOT/name) != h: raise ValueError('The prepared transition implementation changed.')
    for p in work.rglob('*'):
        if p.is_file(): pins[str(p.relative_to(ROOT))] = sha(p)
    pending.mkdir()
    for p in work.iterdir():
        if p.is_file() and p.suffix in ('.json', '.gz', '.md'): os.link(p, pending/p.name)
    os.link(work/'expected-manifest.json.gz', pending/'manifest.json.gz')
    save(pending/'verification.json', proof)
    save(pending/'markdown-sha256.json', {p.name: sha(p) for p in (corpus/'problems').glob('*.md')})
    save(pending/'review-input-sha256.json', pins)
    summary = {'status': 'passed', 'full_global_export_and_check_passed': True,
        'exact_closed_scope_global_merge': True, 'mode': plan['mode'],
        'checkpoint_created_at': datetime.now(timezone.utc).isoformat(), 'counts': manifest['counts'],
        'manifest_sha256': fingerprint, 'verification_report_sha256': sha(pending/'verification.json'),
        'new_problem_PDFs': 0, 'new_contest_PDFs': 0,
        'replaced_problem_PDFs': len(plan['target_ids']), 'replaced_contest_PDFs': 1,
        'new_ready_statement_sections': len(plan['target_ids']), 'new_ready_editorial_sections': 0,
        'updated_whole_Markdown_files': len(plan['target_ids']),
        'unchanged_whole_Markdown_files': len(manifest['problems'])-len(plan['target_ids']),
        'both_sections_ready': sum(all(p['materials'][r]['markdown_status'] == 'ready' for r in ('statement', 'editorial'))
                                   for p in manifest['problems'].values()),
        'all_prior_PDF_payloads_retained': True, 'retired_native_PDF_versions': len(retired),
        'all_unrelated_roles_and_root_metadata_unchanged': True, 'immutable_review_input_files': len(pins),
        'ready_statement_unready_editorial_queue': queues['editorial'],
        'ready_editorial_unready_statement_queue': queues['statement'],
        'pending_editorial_roles_with_unmapped_saved_contest_PDF_candidate': pending_roles,
        'retained_source_work_root': str(work.relative_to(corpus)), 'full_goal_active': True, 'full_goal_complete': False}
    save(pending/'batch-summary.json', summary)
    os.replace(pending, checkpoint)
    write_file(corpus/'verification-current.json', (checkpoint/'verification.json').read_bytes())
    return checkpoint


def run(work):
    work = work.resolve(); plan = read_json(work/'plan.json'); corpus = Path(plan['corpus'])
    with global_writer(work, corpus):
        for name, h in read_json(work/'prepared-inputs.json').items():
            if sha(work/name) != h: raise ValueError('A sealed preparation input changed: '+name)
        for name, h in plan['script_sha256'].items():
            if sha(ROOT/name) != h: raise ValueError('The prepared implementation changed: '+name)
        checkpoint = corpus/'checkpoints'/plan['checkpoint_name']
        if checkpoint.exists():
            summary = read_json(checkpoint/'batch-summary.json')
            if (summary['manifest_sha256'] != sha(corpus/'manifest.json')
                    or summary['manifest_sha256'] != plan['expected_manifest_sha256']
                    or sha(checkpoint/'verification.json') != summary['verification_report_sha256']):
                raise ValueError('The existing source-transition checkpoint differs from this transaction.')
            current = sha(corpus/'verification-current.json')
            if current not in (sha(checkpoint/'verification.json'), sha(Path(plan['previous_checkpoint'])/'verification.json')):
                raise ValueError('The current verification changed.')
            write_file(corpus/'verification-current.json', (checkpoint/'verification.json').read_bytes())
            state(work, 'complete', 'native-source-transition-verified-and-frozen', checkpoint=str(checkpoint)); return
        if shutil.disk_usage(corpus).free < 2*(corpus/'manifest.json').stat().st_size+64*1024**2:
            raise ValueError('Insufficient disk reserve for atomic global export.')
        if not (work/'installed.json').exists():
            if sha(corpus/'manifest.json') != plan['baseline_manifest_sha256']:
                raise ValueError('The verified predecessor changed before installation.')
            state(work, 'running', 'install-explicit-source-revisions-and-approved-Markdown')
            for name, revision in plan['input_revisions'].items():
                if (sha(ROOT/name) not in revision.values()
                        or sha(work/'before'/name) != revision['before_sha256']
                        or sha(work/'after'/name) != revision['after_sha256']):
                    raise ValueError('A prepared input revision changed: '+name)
            for h in plan['archive_installs']:
                source, destination = work/'new-archives'/h, LOCAL_ROOT/h
                if sha(source) != h or destination.exists() and sha(destination) != h:
                    raise ValueError('The native archive payload changed.')
                if not destination.exists(): write_file(destination, source.read_bytes())
            for name, h in plan['source_installs'].items():
                source, destination = work/'install-files'/name, ROOT/name
                if sha(source) != h or destination.exists() and sha(destination) != h:
                    raise ValueError('An installed transcription would overwrite another version.')
                if not destination.exists(): write_file(destination, source.read_bytes())
            for name in plan['input_revisions']:
                write_file(ROOT/name, (work/'after'/name).read_bytes())
            save(work/'installed.json', {'input_revisions': plan['input_revisions'], 'source_installs': plan['source_installs']})
        for name, revision in plan['input_revisions'].items():
            if sha(ROOT/name) != revision['after_sha256']: raise ValueError('An installed input changed.')
        for name, h in plan['source_installs'].items():
            if sha(ROOT/name) != h: raise ValueError('An installed source transcription changed.')
        if not (work/'export-completed.json').exists():
            state(work, 'running', 'full-global-export')
            child(work, 'export', [sys.executable, 'corpus/export_problem_corpus.py', '--output', str(corpus),
                '--catalog', str(corpus/'inputs/catalog.json'), '--archive-index', str(corpus/'inputs/archive-index.json'),
                '--extract', '--assemble', '--scan-visuals'])
            save(work/'export-completed.json', {'manifest_sha256': sha(corpus/'manifest.json')})
        if sha(corpus/'manifest.json') != plan['expected_manifest_sha256']:
            raise ValueError('The global export differs from the checked source-transition scope.')
        hashes = read_json(work/'baseline-markdown-sha256.json')
        changed = {Path(n).stem for n, h in hashes.items() if sha(corpus/'problems'/n) != h}
        if changed != set(plan['target_ids']) or any(
                (corpus/'problems'/(pid+'.md')).read_bytes() != (work/'expected-markdown'/(pid+'.md')).read_bytes()
                for pid in changed):
            raise ValueError('Unexpected canonical Markdown changes.')
        if not (work/'check-completed.json').exists():
            state(work, 'running', 'full-global-check')
            child(work, 'check', [sys.executable, 'corpus/check_problem_corpus.py', '--output', str(corpus), '--progress'],
                  work/'global-verification.json')
            save(work/'check-completed.json', {'manifest_sha256': sha(corpus/'manifest.json'),
                                               'report_sha256': sha(work/'global-verification.json')})
        completed = read_json(work/'check-completed.json')
        if (completed['manifest_sha256'] != plan['expected_manifest_sha256']
                or completed['report_sha256'] != sha(work/'global-verification.json')):
            raise ValueError('The completed global check changed.')
        proof, old = read_json(work/'global-verification.json'), read_json(Path(plan['previous_checkpoint'])/'verification.json')
        if proof['counts'] != plan['counts'] or any(proof[key] != plan[key] for key in
                ('pdf_slots', 'unique_pdf_files', 'unique_markdown_images')):
            raise ValueError('The source-transition result counts differ from the checked scope.')
        if (proof['reviewed_pdf_transcriptions'] != old['reviewed_pdf_transcriptions']+len(plan['target_ids'])
                or proof['source_coverage_reviews'] != old['source_coverage_reviews']+1):
            raise ValueError('The native source/transcription review count changed unexpectedly.')
        for key in ('source_receipts', 'compiled_packets', 'retained_editorial_versions',
                    'preserved_contest_originals', 'problems', 'contests'):
            if proof[key] != old[key]: raise ValueError('An unrelated verification count changed: '+key)
        save(work/'diagnostic-review.json', compare_diagnostics(old, proof))
        state(work, 'running', 'freeze-verified-source-transition')
        checkpoint = freeze(work, plan, proof)
        state(work, 'complete', 'native-source-transition-verified-and-frozen', checkpoint=str(checkpoint))


def main():
    parser = ArgumentParser(description=__doc__); commands = parser.add_subparsers(dest='command', required=True)
    prep = commands.add_parser('prepare')
    prep.add_argument('--corpus', type=Path, default=ROOT/'storage/output/problem-corpus')
    for name in ('previous-checkpoint', 'stage', 'work'): prep.add_argument('--'+name, type=Path, required=True)
    prep.add_argument('--name', required=True)
    execute = commands.add_parser('run'); execute.add_argument('--work', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'prepare': prepare(args)
    else: run(args.work)


if __name__ == '__main__':
    main()
