"""Publish checked linked editorial PDFs as one exact, resumable corpus batch."""
from argparse import ArgumentParser
import copy
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.export_problem_corpus import read_json, json_text, write_file
from corpus.problem_corpus_pipeline import save, sha
from corpus.batches.problem_corpus_merge import (
    compare_markdown, merge_pdf_recovery, validate_selector_delta, slots, images,
    child, global_writer, runtime, state, compare_diagnostics,
)
from corpus.batches.problem_corpus_checkpoint import worklists
from collections import Counter


def verified_contest_counters(before,after,old,fresh,contest_ids):
    """Accept only the source-proved order/coverage upgrades for this exact batch."""
    result={}
    for report_key,field in [('contest_pdf_order','order_status'),('contest_pdf_coverage','coverage_status')]:
        def histogram(manifest):
            values=Counter(m[field] for c in manifest['contests'].values() for m in c['materials'].values())
            if set(values)-{'verified','unverified','missing'}:raise ValueError('Unknown contest verification status.')
            return {status:values[status] for status in ('verified','unverified','missing')}
        changes={(cid,role):(m[field],after['contests'][cid]['materials'][role][field])
            for cid,c in before['contests'].items() for role,m in c['materials'].items()
            if m[field]!=after['contests'][cid]['materials'][role][field]}
        expected={(cid,'editorial'):('unverified','verified') for cid in contest_ids}
        if changes!=expected or old[report_key]!=histogram(before) or fresh[report_key]!=histogram(after):
            raise ValueError('Contest order/coverage differs from the exact source-proved editorial upgrades.')
        result[report_key]={'before':histogram(before),'after':histogram(after),
            'changed_editorial_contest_ids':sorted(contest_ids),'all_other_statuses_unchanged':True}
    return result


def retain_tree(source, destination):
    for path in source.rglob('*'):
        if path.is_file():
            target = destination / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(path, target)


def prepare(corpus, previous, scopes, work, name):
    corpus, previous, work = (Path(p).resolve() for p in (corpus, previous, work))
    if (work.exists() or not work.is_relative_to(corpus / 'inputs')
            or Path(name).name != name or name in ('.', '..')):
        raise ValueError('Use a fresh corpus input folder and checkpoint name.')
    summary = read_json(previous / 'batch-summary.json')
    if (summary['status'] != 'passed' or summary['manifest_sha256'] != sha(corpus / 'manifest.json')
            or (previous / 'verification.json').read_bytes() != (corpus / 'verification-current.json').read_bytes()):
        raise ValueError('Requested baseline is not the current verified checkpoint.')
    baseline = read_json(corpus / 'manifest.json')
    combined = {**baseline, 'problems': {}, 'contests': {}}
    selected = read_json(ROOT / 'raw/audit/problem-corpus-sources.json')
    components = []
    for scope in map(lambda p: Path(p).resolve(), scopes):
        prep = read_json(scope / 'preparation.json')
        stage = Path(prep['source_stage'])
        audit = read_json(scope / 'preservation-audit.json')
        report = read_json(stage / 'report.json')
        manifest = read_json(scope / 'manifest.json')
        before = read_json(scope / 'baseline-manifest.json')
        if (prep['source_global_manifest_sha256'] != sha(corpus / 'manifest.json')
                or audit['status'] != 'linked-native-editorial-scoped-preservation-passed'
                or audit['manifest_sha256'] != sha(scope / 'manifest.json')
                or audit['verification_sha256'] != sha(scope / 'verification.json')
                or audit['stage_report_sha256'] != sha(stage / 'report.json')
                or prep['stage_report_sha256'] != sha(stage / 'report.json')
                or prep['source_review_sha256'] != sha(stage / 'native-page-review.json')
                or prep['implementation_sha256'] != sha(ROOT / 'corpus/batches/problem_corpus_linked_scope.py')
                or prep['runtime_sha256'] != sha(ROOT / 'corpus/problem_corpus_linked_runtime.py')
                or report['implementation_sha256'] != sha(ROOT / 'corpus/problem_corpus_linked_slides.py')
                or report['stage_driver_sha256'] != sha(ROOT / 'corpus/batches/problem_corpus_linked_stage.py')):
            raise ValueError('A component no longer matches its checked source/code evidence.')
        if set(combined['problems']) & set(manifest['problems']) or set(combined['contests']) & set(manifest['contests']):
            raise ValueError('Publication components overlap.')
        for family in ('problems', 'contests'):
            if any(value != baseline[family][key] for key, value in before[family].items()):
                raise ValueError('A component baseline differs from the current corpus.')
            combined[family].update(copy.deepcopy(manifest[family]))
        merge_pdf_recovery(baseline, manifest, 'editorial')
        proposals = read_json(scope / 'inputs/source-selections.json')
        for pid in manifest['problems']:
            compare_markdown((corpus / 'problems' / (pid + '.md')).read_text(),
                             (scope / 'problems' / (pid + '.md')).read_text(), pid, 'editorial')
            selected.setdefault(pid, {})['editorial'] = copy.deepcopy(proposals[pid]['editorial'])
        components.append((scope, stage, audit))
    expected = merge_pdf_recovery(baseline, combined, 'editorial')
    ids = set(combined['problems'])
    validate_selector_delta(read_json(ROOT / 'raw/audit/problem-corpus-sources.json'), selected, ids, 'editorial')
    pins = read_json(previous / 'review-input-sha256.json')
    for number, (path, fingerprint) in enumerate(pins.items(), 1):
        if sha(ROOT / path) != fingerprint:
            raise ValueError('Previously pinned input changed: ' + path)
        if number % 20000 == 0:
            print('Prior input pins checked', number, 'of', len(pins), flush=True)
    hashes = read_json(previous / 'markdown-sha256.json')
    if (len(hashes) != len(baseline['problems'])
            or any(sha(corpus / 'problems' / path) != value for path, value in hashes.items())):
        raise ValueError('Previously checked canonical Markdown changed.')
    work.mkdir(parents=True)
    save(work / 'source-selections-after.json', selected)
    write_file(work / 'source-selections-before.json', (ROOT / 'raw/audit/problem-corpus-sources.json').read_bytes())
    save(work / 'baseline-markdown-sha256.json', hashes)
    write_file(work / 'expected-manifest.json.gz', gzip.compress(json_text(expected).encode(), mtime=0))
    objects = set()
    component_rows = []
    for number, (scope, stage, audit) in enumerate(components, 1):
        retain_tree(stage, work / 'components' / str(number) / 'source-stage')
        retain_tree(scope, work / 'components' / str(number) / 'checked-scope')
        scoped = read_json(scope / 'manifest.json')
        for pid in scoped['problems']:
            write_file(work / 'pilot-markdown' / (pid + '.md'), (scope / 'problems' / (pid + '.md')).read_bytes())
            pdf = scoped['problems'][pid]['materials']['editorial']['pdf']
            path = scope / pdf['path']
            if sha(path) != pdf['sha256']:
                raise ValueError('Checked component PDF bytes changed.')
            write_file(work / 'objects' / (pdf['sha256'] + '.pdf'), path.read_bytes())
            objects.add(pdf['sha256'])
        original = read_json(stage / 'report.json')['original_PDF_sha256']
        path = stage / 'objects' / (original + '.pdf')
        if sha(path) != original:
            raise ValueError('Retained original presentation changed.')
        write_file(work / 'objects' / (original + '.pdf'), path.read_bytes())
        objects.add(original)
        component_rows.append(audit)
    scripts = [
        'corpus/batches/problem_corpus_linked_publication.py', 'corpus/problem_corpus_linked_slides.py',
        'corpus/problem_corpus_linked_runtime.py', 'corpus/batches/problem_corpus_linked_scope.py',
        'corpus/batches/problem_corpus_linked_stage.py', 'corpus/problem_corpus_pipeline.py',
        'corpus/batches/problem_corpus_merge.py', 'corpus/batches/problem_corpus_checkpoint.py',
        'corpus/export_problem_corpus.py', 'corpus/check_problem_corpus.py',
        'corpus/packet_corpus_equivalence.py', 'corpus/presentation_corpus_navigation.py',
        'tests/corpus/test_problem_corpus_linked_slides.py', 'tests/corpus/test_problem_corpus_linked_runtime.py',
    ]
    revision = {'path': 'raw/audit/problem-corpus-sources.json',
        'before_sha256': sha(work / 'source-selections-before.json'),
        'after_sha256': sha(work / 'source-selections-after.json'), 'target_ids': sorted(ids), 'role': 'editorial'}
    save(work / 'plan.json', {'status': 'prepared', 'corpus': str(corpus), 'previous_checkpoint': str(previous),
        'checkpoint_name': name, 'target_ids': sorted(ids), 'contest_ids': sorted(combined['contests']),
        'baseline_manifest_sha256': sha(corpus / 'manifest.json'),
        'expected_manifest_sha256': hashlib.sha256(json_text(expected).encode()).hexdigest(),
        'source_registry_revision': revision, 'objects': sorted(objects), 'counts': expected['counts'],
        'script_sha256': {path: sha(ROOT / path) for path in scripts},
        'new_pdf_slots': len(slots(expected)), 'unique_pdf_payloads': len({p['sha256'] for p in slots(expected).values()}),
        'active_images': len(images(expected)), 'components': component_rows,
        'new_navigation_links': sum(c['checker_native_navigation_links'] for c in component_rows),
        'pixel_identical_pages': sum(c['checker_pixel_identical_pages'] for c in component_rows),
        'source_pages_actually_viewed': sum(c['source_pages_actually_viewed'] for c in component_rows),
        'full_goal_active': True, 'full_goal_complete': False})
    print('Prepared', len(ids), 'new editorial PDFs; all', len(pins), 'prior input pins checked.', flush=True)


def freeze(work, plan, proof):
    corpus, previous = Path(plan['corpus']), Path(plan['previous_checkpoint'])
    checkpoint = corpus / 'checkpoints' / plan['checkpoint_name']
    pending = checkpoint.with_name(checkpoint.name + '.staging')
    if checkpoint.exists() or pending.exists():
        raise ValueError('Checkpoint destination already exists.')
    manifest = read_json(corpus / 'manifest.json')
    old = read_json(previous / 'verification.json')
    fresh = {**copy.deepcopy(old), **copy.deepcopy(proof)}
    for key, value in old.items():
        if key.endswith('_preservation_evidence') or key in (
                'native_embedded_image_component_verification', 'known_source_completeness_findings',
                'native_source_addition_counter_recovery', 'native_source_addition_evidence',
                'native_editorial_publication_evidence'):
            fresh[key] = copy.deepcopy(value)
    fresh['linked_native_editorial_preservation_evidence'] = {
        'source_registry_revision': plan['source_registry_revision'], 'new_problem_editorial_PDFs': len(plan['target_ids']),
        'pixel_identical_pages': plan['pixel_identical_pages'], 'native_navigation_links': plan['new_navigation_links'],
        'source_pages_actually_viewed': plan['source_pages_actually_viewed'],
        'retained_original_objects': True, 'all_prior_PDF_slots_and_payloads_retained': True,
        'all_statement_bodies_and_unrelated_roles_retained': True, 'no_new_Markdown_readiness_claims': True,
        'components': plan['components'], 'previous_verification_sha256': sha(previous / 'verification.json')}
    fresh['reused_pdf_content_verification'] = {**old['reused_pdf_content_verification'],
        'mode': 'prior-native-proofs-plus-pixel-identical-linked-native-excerpts',
        'previous_corpus_report': {'path': str((previous / 'verification.json').relative_to(corpus)),
                                   'sha256': sha(previous / 'verification.json')},
        'new_problem_PDFs': len(plan['target_ids']),
        'new_global_page_content_comparisons': plan['pixel_identical_pages']}
    queues, pending_roles = worklists(work, corpus, manifest, plan['expected_manifest_sha256'], checkpoint)
    write_file(work / 'RESUME.md', b'Full Global ICPC/Olympiad goal ACTIVE and INCOMPLETE.\nThis folder is immutable once its checkpoint exists. Continue in a fresh folder.\nUse problem_corpus_linked_runtime.py for future exports/checks: the successor navigation policy is explicit.\nLinked native PDFs are verified; their Markdown remains partial.\n')
    pins = read_json(previous / 'review-input-sha256.json')
    revision = plan['source_registry_revision']
    for name, fingerprint in list(pins.items()):
        expected = revision['after_sha256'] if name == revision['path'] else fingerprint
        if sha(ROOT / name) != expected:
            raise ValueError('Previously pinned input changed before freeze: ' + name)
        pins[name] = expected
    for name, fingerprint in plan['script_sha256'].items():
        if sha(ROOT / name) != fingerprint:
            raise ValueError('Prepared implementation changed before freeze.')
        pins[name] = fingerprint
    for path in work.rglob('*'):
        if path.is_file():
            pins[str(path.relative_to(ROOT))] = sha(path)
    pending.mkdir()
    for path in work.iterdir():
        if path.is_file() and path.suffix in ('.json', '.gz', '.md'):
            os.link(path, pending / path.name)
    os.link(work / 'expected-manifest.json.gz', pending / 'manifest.json.gz')
    save(pending / 'verification.json', fresh)
    save(pending / 'markdown-sha256.json', {p.name: sha(p) for p in (corpus / 'problems').glob('*.md')})
    save(pending / 'review-input-sha256.json', pins)
    save(pending / 'batch-summary.json', {'status': 'passed', 'full_global_export_and_check_passed': True,
        'exact_closed_scope_global_merge': True, 'checkpoint_created_at': datetime.now(timezone.utc).isoformat(),
        'counts': manifest['counts'], 'manifest_sha256': plan['expected_manifest_sha256'],
        'verification_report_sha256': sha(pending / 'verification.json'),
        'new_problem_PDFs': len(plan['target_ids']), 'new_contest_PDFs': 0,
        'new_ready_statement_sections': 0, 'new_ready_editorial_sections': 0,
        'updated_whole_Markdown_files': len(plan['target_ids']),
        'unchanged_whole_Markdown_files': len(manifest['problems']) - len(plan['target_ids']),
        'both_sections_ready': sum(all(p['materials'][r]['markdown_status'] == 'ready' for r in ('statement','editorial'))
                                   for p in manifest['problems'].values()),
        'all_prior_PDF_slots_and_payloads_retained': True, 'all_unrelated_roles_and_root_metadata_unchanged': True,
        'immutable_review_input_files': len(pins), 'ready_statement_unready_editorial_queue': queues['editorial'],
        'ready_editorial_unready_statement_queue': queues['statement'],
        'pending_editorial_roles_with_unmapped_saved_contest_PDF_candidate': pending_roles,
        'retained_source_work_root': str(work.relative_to(corpus)), 'full_goal_active': True, 'full_goal_complete': False})
    os.replace(pending, checkpoint)
    write_file(corpus / 'verification-current.json', (checkpoint / 'verification.json').read_bytes())
    return checkpoint


def run(work):
    work = Path(work).resolve()
    runtime(work).mkdir(parents=True, exist_ok=True)
    plan = read_json(work / 'plan.json')
    corpus = Path(plan['corpus'])
    with global_writer(work, corpus):
        for name, fingerprint in plan['script_sha256'].items():
            if sha(ROOT / name) != fingerprint:
                raise ValueError('Prepared code changed: ' + name)
        if (corpus / 'checkpoints' / plan['checkpoint_name']).exists():
            raise ValueError('Batch already has a checkpoint; inspect it before continuing.')
        revision = plan['source_registry_revision']
        registry = ROOT / revision['path']
        if not (work / 'installed.json').exists():
            if (sha(corpus / 'manifest.json') != plan['baseline_manifest_sha256']
                    or sha(registry) != revision['before_sha256']):
                raise ValueError('Corpus baseline or registry changed before installation.')
            state(work, 'running', 'install-linked-native-editorial-objects-and-selectors')
            for digest in plan['objects']:
                source = work / 'objects' / (digest + '.pdf')
                target = corpus / 'objects' / (digest + '.pdf')
                if sha(source) != digest or (target.exists() and sha(target) != digest):
                    raise ValueError('Content-addressed PDF changed before installation.')
                if not target.exists():
                    write_file(target, source.read_bytes())
            write_file(registry, (work / 'source-selections-after.json').read_bytes())
            save(work / 'installed.json', {'source_registry_sha256': sha(registry), 'objects': plan['objects']})
        if sha(registry) != revision['after_sha256']:
            raise ValueError('Installed source registry changed.')
        if not (work / 'export-completed.json').exists():
            state(work, 'running', 'full-global-linked-runtime-export')
            child(work, 'export', [sys.executable, 'corpus/problem_corpus_linked_runtime.py', 'export',
                '--output', str(corpus), '--catalog', str(corpus / 'inputs/catalog.json'),
                '--archive-index', str(corpus / 'inputs/archive-index.json'), '--extract', '--assemble', '--scan-visuals'])
            save(work / 'export-completed.json', {'manifest_sha256': sha(corpus / 'manifest.json')})
        if sha(corpus / 'manifest.json') != plan['expected_manifest_sha256']:
            raise ValueError('Global export differs from the exact checked scope merge.')
        changed = {Path(p).stem for p, h in read_json(work / 'baseline-markdown-sha256.json').items()
                   if sha(corpus / 'problems' / p) != h}
        if changed != set(plan['target_ids']):
            raise ValueError('Unexpected canonical Markdown revisions.')
        for pid in changed:
            if (corpus / 'problems' / (pid + '.md')).read_bytes() != (work / 'pilot-markdown' / (pid + '.md')).read_bytes():
                raise ValueError('Canonical Markdown differs from its checked scope.')
        if not (work / 'check-completed.json').exists():
            state(work, 'running', 'full-global-linked-runtime-check')
            child(work, 'check', [sys.executable, 'corpus/problem_corpus_linked_runtime.py', 'check',
                '--output', str(corpus), '--progress'], work / 'global-verification.json')
            save(work / 'check-completed.json', {'manifest_sha256': sha(corpus / 'manifest.json'),
                'report_sha256': sha(work / 'global-verification.json')})
        proof = read_json(work / 'global-verification.json')
        receipt = read_json(work / 'check-completed.json')
        old = read_json(Path(plan['previous_checkpoint']) / 'verification.json')
        if (receipt['manifest_sha256'] != plan['expected_manifest_sha256']
                or receipt['report_sha256'] != sha(work / 'global-verification.json')
                or proof['counts'] != plan['counts'] or proof['pdf_slots'] != plan['new_pdf_slots']
                or proof['unique_pdf_files'] != plan['unique_pdf_payloads']
                or proof['unique_markdown_images'] != plan['active_images']
                or proof['reviewed_navigation_excerpts'] != old['reviewed_navigation_excerpts'] + len(plan['target_ids'])
                or proof['reviewed_navigation_links'] != old['reviewed_navigation_links'] + plan['new_navigation_links']):
            raise ValueError('Global verification differs from approved counts or native link evidence.')
        for key in ('reviewed_pdf_transcriptions', 'source_receipts', 'compiled_packets', 'retained_editorial_versions',
                    'preserved_contest_originals', 'problems', 'contests'):
            if proof[key] != old[key]:
                raise ValueError('Unrelated verification count changed: ' + key)
        before=json.loads(gzip.decompress((Path(plan['previous_checkpoint'])/'manifest.json.gz').read_bytes()))
        after=read_json(corpus/'manifest.json')
        counter_review=verified_contest_counters(before,after,old,proof,plan['contest_ids'])
        save(work/'verified-contest-counter-upgrades.json',counter_review)
        proof={**proof,'linked_contest_counter_preservation_evidence':counter_review}
        save(work / 'diagnostic-review.json', compare_diagnostics(old, proof))
        state(work, 'running', 'freeze-linked-native-editorial-checkpoint')
        checkpoint = freeze(work, plan, proof)
        state(work, 'complete', 'integrated-verified-and-frozen', checkpoint=str(checkpoint))


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='operation', required=True)
    prep = commands.add_parser('prepare')
    prep.add_argument('--corpus', type=Path, default=ROOT / 'storage/output/problem-corpus')
    prep.add_argument('--previous', type=Path, required=True)
    prep.add_argument('--scope', type=Path, action='append', required=True)
    prep.add_argument('--work', type=Path, required=True)
    prep.add_argument('--name', required=True)
    run_parser = commands.add_parser('run')
    run_parser.add_argument('--work', type=Path, required=True)
    args = parser.parse_args()
    if args.operation == 'prepare':
        prepare(args.corpus, args.previous, args.scope, args.work, args.name)
    else:
        run(args.work)


if __name__ == '__main__':
    main()
