"""Export/check a complete staged booklet scope without changing the global corpus."""
from argparse import ArgumentParser, Namespace
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fitz

from scripts.export_problem_corpus import (
    DEFAULT_COVERAGE_REVIEWS, DEFAULT_EDITORIAL_VERSIONS, DEFAULT_NATIVE_RESOURCES,
    DEFAULT_PACKET_REVIEWS, DEFAULT_PUBLISHED_PDFS, DEFAULT_REPOSITORY_EDITORIALS,
    DEFAULT_TRANSCRIPTIONS, catalog_records, export, json_text, read_json, write_file,
)
from scripts.check_problem_corpus import check_corpus
from scripts.problem_corpus_merge import compare_markdown, merge_pdf_recovery
from scripts.problem_corpus_pipeline import sha, single_writer
from storage.archive import LOCAL_ROOT


def save(path, value):
    write_file(path, json_text(value).encode())


def run(corpus, stage, output):
    corpus, stage, output = (Path(p).resolve() for p in (corpus, stage, output))
    if output.is_relative_to(corpus) or corpus.is_relative_to(output) or output.is_relative_to(ROOT/'raw'):
        raise ValueError('Use isolated output outside global corpus and raw inputs.')
    report = read_json(stage/'report.json')
    cid = report['contest_id']
    with single_writer(output):
        prepared = output/'preparation.json'
        if not prepared.exists():
            baseline = read_json(corpus/'manifest.json')
            catalog = read_json(corpus/'inputs/catalog.json')
            contests, problems, memberships = catalog_records(catalog,{cid})
            _, _, all_memberships = catalog_records(catalog,set())
            ids = set(problems)
            if not ids or any(memberships[p] != all_memberships[p] for p in ids):
                raise ValueError('The pilot must contain complete problem memberships.')
            if ids != {r['problemId'] for r in report['records']}:
                raise ValueError('Native stage does not match the full scoped contest.')
            selected = read_json(ROOT/'raw/audit/problem-corpus-sources.json')
            proposals = read_json(stage/'source-selection-proposals.json')
            for pid, roles in proposals.items():
                for role, locator in roles.items():
                    if selected.get(pid,{}).get(role):
                        raise ValueError('An existing source selection needs an explicit reconciliation.')
                    selected.setdefault(pid,{})[role]=locator
            scoped = {**baseline,'problems':{p:copy.deepcopy(baseline['problems'][p]) for p in ids},
                      'contests':{cid:copy.deepcopy(baseline['contests'][cid])}}
            save(output/'manifest.json',scoped)
            save(output/'baseline-manifest.json',scoped)
            save(output/'inputs/catalog.json',{'ok':True,'data':{'contests':list(contests.values()),'problems':list(problems.values())}})
            save(output/'inputs/source-selections.json',selected)
            write_file(output/'inputs/archive-index.json',(corpus/'inputs/archive-index.json').read_bytes())
            for pid in ids:
                data=(corpus/'problems'/(pid+'.md')).read_bytes()
                write_file(output/'problems'/(pid+'.md'),data)
                write_file(output/'baseline-markdown'/(pid+'.md'),data)
            save(prepared,{'contest_id':cid,'problem_ids':sorted(ids),'source_stage':str(stage),
                          'source_stage_report_sha256':sha(stage/'report.json'),
                          'baseline_manifest_sha256':sha(output/'baseline-manifest.json'),
                          'source_global_manifest_sha256':sha(corpus/'manifest.json'),
                          'exporter_sha256':sha(ROOT/'scripts/export_problem_corpus.py'),
                          'checker_sha256':sha(ROOT/'scripts/check_problem_corpus.py')})
        prep=read_json(prepared)
        if prep['source_stage_report_sha256']!=sha(stage/'report.json'):
            raise ValueError('Staged source evidence changed after pilot preparation.')
        if prep['exporter_sha256']!=sha(ROOT/'scripts/export_problem_corpus.py') or prep['checker_sha256']!=sha(ROOT/'scripts/check_problem_corpus.py'):
            raise ValueError('Pilot implementation changed; create a new scoped run.')
        args=Namespace(output=output,archive=LOCAL_ROOT,archive_index=output/'inputs/archive-index.json',
            selections=output/'inputs/source-selections.json',coverage_reviews=DEFAULT_COVERAGE_REVIEWS,
            packet_reviews=DEFAULT_PACKET_REVIEWS,native_resources=DEFAULT_NATIVE_RESOURCES,
            transcriptions=DEFAULT_TRANSCRIPTIONS,published_pdfs=DEFAULT_PUBLISHED_PDFS,
            repository_editorials=DEFAULT_REPOSITORY_EDITORIALS,editorial_versions=DEFAULT_EDITORIAL_VERSIONS,
            contest=[cid],extract=True,assemble=True,scan_visuals=True,check_pages=False,progress=False)
        fitz.TOOLS.mupdf_display_errors(False);fitz.TOOLS.mupdf_display_warnings(False)
        exported=output/'export-completed.json'
        if not exported.exists():
            export(args,read_json(output/'inputs/catalog.json'),{})
            save(exported,{'manifest_sha256':sha(output/'manifest.json'),'successful':True})
        if read_json(exported)['manifest_sha256']!=sha(output/'manifest.json'):
            raise ValueError('Pilot manifest changed after its export receipt.')
        checked=output/'check-completed.json'
        if not checked.exists():
            fitz.TOOLS.mupdf_warnings(reset=True)
            save(output/'verification.json',check_corpus(args))
            save(checked,{'manifest_sha256':sha(output/'manifest.json'),'report_sha256':sha(output/'verification.json'),'successful':True})
        if read_json(checked)['report_sha256']!=sha(output/'verification.json'):
            raise ValueError('Pilot checker report changed after completion.')
        before, after = read_json(output/'baseline-manifest.json'), read_json(output/'manifest.json')
        merge_pdf_recovery(before,after,'editorial')
        by_id={r['problemId']:r for r in report['records']}
        for pid in prep['problem_ids']:
            compare_markdown((output/'baseline-markdown'/(pid+'.md')).read_text(),
                             (output/'problems'/(pid+'.md')).read_text(),pid,'editorial')
            if after['problems'][pid]['materials']['editorial']['pdf']['sha256'] != by_id[pid]['PDF_sha256']:
                raise ValueError('Exported editorial differs from native stage proof.')
        proof=read_json(output/'verification.json')
        audit={'status':'native-editorial-PDF-scoped-export-check-and-preservation-passed',
            'contest_id':cid,'counts':after['counts'],'new_problem_editorial_PDFs':len(prep['problem_ids']),
            'PDF_slots_checked':proof['pdf_slots'],'all_statement_materials_bodies_and_root_metadata_unchanged':True,
            'both_original_contest_PDFs_unchanged':True,'all_new_PDFs_match_source_compared_staging':True,
            'native_region_comparisons_reused':report['regions_compared'],
            'new_checker_page_comparisons':0,'model_calls':0,'global_install_performed':False,
            'completed_at':datetime.now(timezone.utc).isoformat(),'full_goal_active':True,'full_goal_complete':False}
        save(output/'preservation-audit.json',audit)
        print(json.dumps(audit,ensure_ascii=False),flush=True)
        return audit


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    parser.add_argument('--stage',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();run(args.corpus,args.stage,args.output)


if __name__=='__main__':main()
