"""Freeze a completed full check after tracing a new native-font warning.

The legacy diagnostic guard stays unchanged. This finite recovery revalidates
all newly approved figures, reproduces the exact font metric warning from an
unchanged selected PDF, preserves both raw reports and rehashes current payloads.
It never repeats export/checking or suppresses an unrecognized diagnostic.
"""
from argparse import ArgumentParser
from pathlib import Path
import copy
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import fitz
from scripts.check_problem_corpus import check_pdf_figure
from scripts.export_problem_corpus import PdfStore,read_json,write_file
from scripts.problem_corpus_checkpoint import freeze
from scripts.problem_corpus_freeze_recovery import refresh_payload_hashes
from scripts.problem_corpus_merge import compare_diagnostics,global_writer,process_alive,runtime,state
from scripts.problem_corpus_pipeline import save,sha
from storage.archive import LOCAL_ROOT

MESSAGE='bogus font ascent/descent values (0 / -1400)'


def reviewed_diagnostics(before,after,reproduced):
    identity=lambda row:tuple((key,row[key]) for key in sorted(row) if key!='messages')
    unique=lambda messages:list(dict.fromkeys(m for m in messages if not re.fullmatch(r'\.\.\. repeated \d+ times\.\.\.',m)))
    old={identity(row):row for row in before.get('pdf_diagnostics',[])}
    adjusted=copy.deepcopy(after);additions=[]
    for row in adjusted.get('pdf_diagnostics',[]):
        key=identity(row)
        if key not in old:raise ValueError('A diagnostic identity changed.')
        added=set(unique(row['messages']))-set(unique(old[key]['messages']))
        if added:
            if added!={MESSAGE} or MESSAGE not in reproduced:
                raise ValueError('A new diagnostic has no supported, reproduced native-font origin.')
            additions.append({'collector_identity':dict(key),'added_messages':sorted(added)})
            row['messages']=[message for message in row['messages'] if message not in added]
    compare_diagnostics(before,adjusted)
    if not additions:raise ValueError('This recovery needs a specifically reproduced new font warning.')
    return {'status':'passed-after-reproduced-native-font-diagnostic-review','additions':additions,
            'all_prior_ordered_unique_messages_unchanged':True,'raw_reports_preserved':True,
            'unrecognized_diagnostics_accepted':False}


def reproduce_figures(corpus,manifest,plan):
    store=PdfStore(corpus,LOCAL_ROOT,read_json(corpus/'inputs/archive-index.json'));rows=[];fonts=[]
    fitz.TOOLS.mupdf_display_errors(False);fitz.TOOLS.mupdf_display_warnings(False)
    inspected=set()
    for target in plan['reviewed_targets']:
        pid,role=target['problem_id'],target['role'];material=manifest['problems'][pid]['materials'][role];pdf=material['pdf']
        for asset in material['assets']:
            fitz.TOOLS.mupdf_warnings(reset=True);check_pdf_figure(store,pdf,asset)
            warnings=fitz.TOOLS.mupdf_warnings(reset=True).splitlines()
            rows.append({'problem_id':pid,'role':role,'source_PDF_sha256':pdf['sha256'],
                         'asset':asset,'source_figure_regeneration_passed':True,'warnings':warnings})
            if MESSAGE not in warnings or pdf['sha256'] in inspected:continue
            path=corpus/pdf['path'];assert sha(path)==pdf['sha256'];objects=[]
            with fitz.open(path) as document:
                for xref in range(1,document.xref_length()):
                    source=document.xref_object(xref)
                    if (document.xref_get_key(xref,'Type')==('name','/FontDescriptor')
                            and document.xref_get_key(xref,'Ascent')==('int','0')
                            and document.xref_get_key(xref,'Descent')==('int','-1400')):
                        objects.append({'xref':xref,'object':source})
                fitz.TOOLS.mupdf_warnings(reset=True)
                document[asset['locator']['page']-1].get_svg_image(text_as_path=True)
                full_page_warnings=fitz.TOOLS.mupdf_warnings(reset=True).splitlines()
            if not objects or MESSAGE not in full_page_warnings:
                raise ValueError('The added warning was not traced to native font descriptors and page rendering.')
            fonts.append({'problem_id':pid,'role':role,'source_PDF_sha256':pdf['sha256'],
                          'native_font_descriptors':objects,'native_page_warnings':full_page_warnings,
                          'native_PDF_bytes_unchanged':True})
            inspected.add(pdf['sha256'])
    return {'figures':rows,'native_font_origins':fonts,'figures_revalidated':len(rows),
            'reproduced_messages':[MESSAGE] if fonts else [],'canonical_files_modified':False}


def recover(work):
    work=Path(work).resolve();plan=read_json(work/'plan.json');corpus=Path(plan['corpus']);previous=Path(plan['previous_checkpoint'])
    with global_writer(work,corpus):
        checkpoint=corpus/'checkpoints'/plan['checkpoint_name']
        if checkpoint.exists():
            summary=read_json(checkpoint/'batch-summary.json')
            if (summary['status']!='passed' or sha(corpus/'manifest.json')!=summary['manifest_sha256']
                    or summary['manifest_sha256']!=plan['expected_manifest_sha256']
                    or sha(checkpoint/'verification.json')!=summary['verification_report_sha256']):
                raise ValueError('Existing checkpoint differs from current corpus.')
            state(work,'complete','combined-integration-verified-and-frozen',checkpoint=str(checkpoint));return
        state(work,'running','trace-new-native-font-diagnostic-and-freeze-completed-check')
        for label in ('export','check'):
            process=read_json(runtime(work)/(label+'-process.json'))
            if process['status']!='complete' or process_alive(process['pid']):
                raise ValueError('Both original workers must have completed and exited.')
        for name,digest in plan['script_sha256'].items():
            if sha(ROOT/name)!=digest:raise ValueError('Prepared execution code changed.')
        if sha(corpus/'manifest.json')!=plan['expected_manifest_sha256']:
            raise ValueError('The checked global manifest changed.')
        if read_json(work/'export-completed.json')['manifest_sha256']!=plan['expected_manifest_sha256']:
            raise ValueError('Export completion does not bind this manifest.')
        proof=read_json(work/'global-verification.json');completed=read_json(work/'check-completed.json');old=read_json(previous/'verification.json')
        if (completed['report_sha256']!=sha(work/'global-verification.json')
                or completed['manifest_sha256']!=plan['expected_manifest_sha256'] or proof['counts']!=plan['counts']
                or proof['pdf_slots']!=plan['new_pdf_slots'] or proof['unique_pdf_files']!=plan['unique_pdf_payloads']
                or proof['unique_markdown_images']!=plan['active_images']
                or proof['reviewed_pdf_transcriptions']!=old['reviewed_pdf_transcriptions']+len(plan['reviewed_targets'])):
            raise ValueError('The successful full check no longer binds every expected outcome.')
        for key in ('source_receipts','compiled_packets','retained_editorial_versions','preserved_contest_originals','problems','contests'):
            if proof[key]!=old[key]:raise ValueError('An unrelated verification count changed: '+key)
        hashes=read_json(work/'baseline-markdown-sha256.json')
        changed={Path(name).stem for name,digest in hashes.items() if sha(corpus/'problems'/name)!=digest}
        if changed!=set(plan['target_ids']) or any((corpus/'problems'/(pid+'.md')).read_bytes()
                !=(work/'expected-markdown'/(pid+'.md')).read_bytes() for pid in changed):
            raise ValueError('Canonical Markdown differs from the checked scope.')
        manifest=read_json(corpus/'manifest.json');reproduction=reproduce_figures(corpus,manifest,plan)
        diagnostic=reviewed_diagnostics(old,proof,set(reproduction['reproduced_messages']))
        save(work/'diagnostic-recovery/figure-and-font-origin-probes.json',reproduction)
        save(work/'diagnostic-recovery/current-payload-hash-refresh.json',refresh_payload_hashes(corpus,manifest))
        for name in ('scripts/problem_corpus_diagnostic_recovery.py','tests/test_problem_corpus_diagnostic_recovery.py'):
            write_file(work/'diagnostic-recovery/implementation'/name,(ROOT/name).read_bytes())
        save(work/'diagnostic-review.json',diagnostic)
        augmented={**proof,'reviewed_native_font_diagnostic_evidence':{
            'original_previous_verification_sha256':sha(previous/'verification.json'),
            'original_completed_check_sha256':sha(work/'global-verification.json'),
            'origin_probe_sha256':sha(work/'diagnostic-recovery/figure-and-font-origin-probes.json'),
            'payload_hash_refresh_sha256':sha(work/'diagnostic-recovery/current-payload-hash-refresh.json'),
            'diagnostic_review_sha256':sha(work/'diagnostic-review.json'),
            'source_PDF_bytes_modified':False,'all_new_native_figures_regenerate_byte_identically':True,
            'source_and_render_approvals_retained':True,'new_export_or_full_check_performed':False,
            'legacy_diagnostic_guard_source_changed':False}}
        checkpoint=freeze(work,plan,augmented)
        state(work,'complete','combined-integration-verified-and-frozen',checkpoint=str(checkpoint))
        print('Verified and frozen after exact native-font diagnostic review:',checkpoint,flush=True)


def main():
    parser=ArgumentParser(description=__doc__);parser.add_argument('--work',type=Path,required=True)
    recover(parser.parse_args().work)

if __name__=='__main__':main()
