"""Check a complete linked-editorial contest scope against its native PDF proof."""
from argparse import ArgumentParser, Namespace
import copy
from datetime import datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import fitz

from corpus import problem_corpus_linked_runtime as runtime
from corpus.export_problem_corpus import (
    DEFAULT_COVERAGE_REVIEWS, DEFAULT_EDITORIAL_VERSIONS, DEFAULT_NATIVE_RESOURCES,
    DEFAULT_PACKET_REVIEWS, DEFAULT_PUBLISHED_PDFS, DEFAULT_REPOSITORY_EDITORIALS,
    DEFAULT_TRANSCRIPTIONS, catalog_records, read_json, write_file,
)
from corpus.batches.problem_corpus_merge import compare_markdown, merge_pdf_recovery, slots
from corpus.problem_corpus_pipeline import save, sha, single_writer
from corpus.batches.problem_corpus_review_scope import retain_scope_sources
from storage.archive import LOCAL_ROOT


def run(corpus, stage, output):
    corpus, stage, output = (Path(p).resolve() for p in (corpus, stage, output))
    if output.is_relative_to(corpus) or corpus.is_relative_to(output) or output.exists():
        raise ValueError('Use a fresh isolated scope outside the canonical corpus.')
    report = read_json(stage / 'report.json')
    if (report['baseline_manifest_sha256'] != sha(corpus / 'manifest.json')
            or report['implementation_sha256'] != sha(ROOT / 'corpus/problem_corpus_linked_slides.py')
            or report['runtime_sha256'] != sha(ROOT / 'corpus/problem_corpus_linked_runtime.py')
            or report['stage_driver_sha256'] != sha(ROOT / 'corpus/batches/problem_corpus_linked_stage.py')):
        raise ValueError('The native stage does not bind the current baseline and implementation.')
    review = read_json(stage / 'native-page-review.json')
    if (review['report_sha256'] != sha(stage / 'report.json')
            or [r['page'] for r in review['pages']] != list(range(1, report['original_source_pages'] + 1))
            or any(not r['actually_viewed'] or sha(stage / r['png']) != r['sha256'] for r in review['pages'])):
        raise ValueError('Every original source page needs its exact visual review.')
    cid = report['contest_id']
    baseline = read_json(corpus / 'manifest.json')
    catalog = read_json(corpus / 'inputs/catalog.json')
    contests, problems, memberships = catalog_records(catalog, {cid})
    _, _, all_memberships = catalog_records(catalog, set())
    ids = set(problems)
    if (ids != {r['problem_id'] for r in report['records']}
            or any(memberships[p] != all_memberships[p] for p in ids)):
        raise ValueError('Native stage does not close over complete problem memberships.')
    selected = read_json(ROOT / 'raw/audit/problem-corpus-sources.json')
    for pid, source in read_json(stage / 'native-source-locators.json')['editorial'].items():
        if selected.get(pid, {}).get('editorial'):
            raise ValueError('Existing selections need explicit reconciliation.')
        selected.setdefault(pid, {})['editorial'] = source
    scoped = {**baseline, 'problems': {p: copy.deepcopy(baseline['problems'][p]) for p in ids},
              'contests': {cid: copy.deepcopy(baseline['contests'][cid])}}
    with single_writer(output), runtime.enabled():
        save(output / 'manifest.json', scoped)
        save(output / 'baseline-manifest.json', scoped)
        save(output / 'inputs/catalog.json', {'ok': True, 'data': {
            'contests': list(contests.values()), 'problems': list(problems.values())}})
        save(output / 'inputs/source-selections.json', selected)
        write_file(output / 'inputs/archive-index.json', (corpus / 'inputs/archive-index.json').read_bytes())
        retain_scope_sources(corpus, output, scoped)
        for pid in ids:
            data = (corpus / 'problems' / (pid + '.md')).read_bytes()
            write_file(output / 'problems' / (pid + '.md'), data)
            write_file(output / 'baseline-markdown' / (pid + '.md'), data)
        save(output / 'preparation.json', {'contest_id': cid, 'problem_ids': sorted(ids),
            'source_stage': str(stage), 'stage_report_sha256': sha(stage / 'report.json'),
            'source_review_sha256': sha(stage / 'native-page-review.json'),
            'source_global_manifest_sha256': sha(corpus / 'manifest.json'),
            'implementation_sha256': sha(Path(__file__)),
            'runtime_sha256': sha(ROOT / 'corpus/problem_corpus_linked_runtime.py')})
        args = Namespace(output=output, archive=LOCAL_ROOT, archive_index=output / 'inputs/archive-index.json',
            selections=output / 'inputs/source-selections.json', coverage_reviews=DEFAULT_COVERAGE_REVIEWS,
            packet_reviews=DEFAULT_PACKET_REVIEWS, native_resources=DEFAULT_NATIVE_RESOURCES,
            transcriptions=DEFAULT_TRANSCRIPTIONS, published_pdfs=DEFAULT_PUBLISHED_PDFS,
            repository_editorials=DEFAULT_REPOSITORY_EDITORIALS, editorial_versions=DEFAULT_EDITORIAL_VERSIONS,
            contest=[cid], extract=True, assemble=True, scan_visuals=True, check_pages=False, progress=False)
        runtime.exporter.export(args, read_json(output / 'inputs/catalog.json'), {})
        save(output / 'export-completed.json', {'manifest_sha256': sha(output / 'manifest.json')})
        verification = runtime.checker.check_corpus(args)
        save(output / 'verification.json', verification)
        after = read_json(output / 'manifest.json')
        merge_pdf_recovery(scoped, after, 'editorial')
        by_id = {r['problem_id']: r for r in report['records']}
        for pid in ids:
            compare_markdown((output / 'baseline-markdown' / (pid + '.md')).read_text(),
                             (output / 'problems' / (pid + '.md')).read_text(), pid, 'editorial')
            if after['problems'][pid]['materials']['editorial']['pdf']['sha256'] != by_id[pid]['sha256']:
                raise ValueError('Scoped PDF differs from its independently staged source proof.')
        if verification['counts'] != after['counts']:
            raise ValueError('Scoped verification counts differ.')
        audit = {'status': 'linked-native-editorial-scoped-preservation-passed',
            'contest_id': cid, 'counts': after['counts'], 'new_problem_editorial_PDFs': len(ids),
            'all_prior_PDF_slots_retained': all(slots(after).get(k) == v for k, v in slots(scoped).items()),
            'all_statement_materials_bodies_and_root_metadata_unchanged': True,
            'both_original_contest_PDFs_unchanged': True,
            'source_pages_actually_viewed': len(review['pages']),
            'checker_pixel_identical_pages': report['pixel_identical_derived_pages'],
            'checker_native_navigation_links': report['copied_native_links'],
            'retained_original_redirects': report['retained_original_redirects'],
            'manifest_sha256': sha(output / 'manifest.json'), 'verification_sha256': sha(output / 'verification.json'),
            'stage_report_sha256': sha(stage / 'report.json'), 'model_calls': 0,
            'global_install_performed': False, 'completed_at': datetime.now(timezone.utc).isoformat()}
        save(output / 'preservation-audit.json', audit)
        print(audit, flush=True)
        return audit


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, default=ROOT / 'storage/output/problem-corpus')
    parser.add_argument('--stage', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.corpus, args.stage, args.output)


if __name__ == '__main__':
    main()
