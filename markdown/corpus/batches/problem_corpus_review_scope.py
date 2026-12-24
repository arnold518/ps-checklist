"""Export/check an isolated closed scope of explicitly approved transcriptions."""
from argparse import ArgumentParser, Namespace
import copy
import errno
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

import fitz

from corpus import hand_checked
from corpus.export_problem_corpus import (
    DEFAULT_OUTPUT, DEFAULT_COVERAGE_REVIEWS, DEFAULT_EDITORIAL_VERSIONS,
    DEFAULT_NATIVE_RESOURCES, DEFAULT_PACKET_REVIEWS, DEFAULT_PUBLISHED_PDFS,
    DEFAULT_REPOSITORY_EDITORIALS, DEFAULT_TRANSCRIPTIONS,
    catalog_records, export, read_json, split_problem, write_file,
)
from corpus.check_problem_corpus import check_corpus
from corpus.batches.problem_corpus_merge import counts, slots
from corpus.problem_corpus_pipeline import save, sha, single_writer
from storage.archive import LOCAL_ROOT


def retain_scope_sources(corpus, output, scoped):
    """Keep native HTML/repository evidence and assets needed by unchanged roles."""
    pending=[];copied={}
    def references(value):
        if isinstance(value,list):
            for child in value:references(child)
        elif isinstance(value,dict):
            for child in value.values():references(child)
        elif isinstance(value,str) and value.startswith('inputs/'):
            pending.append(Path(value))
    references(scoped)
    ids=set(scoped['problems'])
    for family in (corpus/'inputs').iterdir():
        if family.is_dir():
            relevant=False
            for pid in ids:
                directory=family/pid
                if directory.is_dir():
                    relevant=True
                    pending.extend(path.relative_to(corpus) for path in directory.rglob('*') if path.is_file())
            if relevant and (family/'common').is_dir():
                pending.extend(path.relative_to(corpus) for path in (family/'common').rglob('*') if path.is_file())
    if (corpus/'inputs/renderers').is_dir():
        pending.extend(path.relative_to(corpus) for path in (corpus/'inputs/renderers').rglob('*') if path.is_file())
    for problem in scoped['problems'].values():
        for material in problem['materials'].values():
            for asset in material.get('assets',[]):
                relative=Path('assets')/Path(asset['path']).name
                if sha(corpus/relative)!=asset['sha256']:
                    raise ValueError('Existing native asset differs from the verified scope.')
                pending.append(relative)
    while pending:
        relative=pending.pop()
        if str(relative) in copied:continue
        if relative.is_absolute() or '..' in relative.parts or relative.parts[0] not in ('inputs','assets'):
            raise ValueError('A retained dependency escapes its corpus input/asset root.')
        source=corpus/relative
        if not source.exists():raise ValueError('A retained source dependency is unavailable: '+str(relative))
        if source.is_dir():
            pending.extend(path.relative_to(corpus) for path in source.rglob('*') if path.is_file())
            continue
        if not source.resolve().is_relative_to(corpus.resolve()):
            raise ValueError('A retained dependency resolves outside the verified corpus.')
        if len(copied)>=10000:raise ValueError('Retained source closure exceeds its scope file budget.')
        fingerprint=sha(source);destination=output/relative
        destination.parent.mkdir(parents=True,exist_ok=True)
        if destination.exists():
            if sha(destination)!=fingerprint:raise ValueError('A retained scope input changed: '+str(relative))
        else:
            try:os.link(source,destination)
            except OSError as error:
                if error.errno!=errno.EXDEV:raise
                write_file(destination,source.read_bytes())
        copied[str(relative)]=fingerprint
        if source.suffix=='.json':references(read_json(source))
    save(output/'retained-source-dependencies.json',{'files':copied,'count':len(copied),
         'copied_native_bytes_unchanged':True,'future_writes_must_remain_atomic':True})


def preserve_reviewed_figures(old, new, approved_assets=None):
    if approved_assets is not None and new['assets'] != approved_assets:
        raise ValueError('Exported assets differ from the explicitly approved review.')
    previous, current = old.get('source_figures', []), new.get('source_figures', [])
    if any(figure not in current for figure in previous):
        raise ValueError('A previously retained native source figure was removed.')
    if current != new['assets']:
        raise ValueError('New native source figures must exactly match approved Markdown assets.')


def preserve_scope(before, after, targets, baseline_md, output, transcriptions):
    if before['contests'] != after['contests'] or slots(before) != slots(after):
        raise ValueError('A reviewed Markdown export changed a contest or native PDF slot.')
    changed=[]
    for pid, old in before['problems'].items():
        new=after['problems'][pid]
        if {k:v for k,v in old.items() if k!='materials'} != {k:v for k,v in new.items() if k!='materials'}:
            raise ValueError('Reviewed Markdown export changed problem identity or metadata.')
        om,ot,ob=split_problem((baseline_md/(pid+'.md')).read_text(),pid)
        nm,nt,nb=split_problem((output/'problems'/(pid+'.md')).read_text(),pid)
        if ot!=nt or {k:v for k,v in om.items() if k not in ('statement','editorial')} != {
                k:v for k,v in nm.items() if k not in ('statement','editorial')}:
            raise ValueError('Canonical root metadata changed in reviewed scope.')
        for role in ('statement','editorial'):
            a,b=old['materials'][role],new['materials'][role]
            if (pid,role) not in targets:
                if a!=b or om[role]!=nm[role] or ob[role]!=nb[role]:
                    raise ValueError('An unrelated role changed in reviewed scope.')
                continue
            allowed={'preferred_source','markdown_status','markdown_sources','assets','source_figures'}
            if (a['markdown_status']=='ready' or b['markdown_status']!='ready'
                    or {k:v for k,v in a.items() if k not in allowed} != {
                        k:v for k,v in b.items() if k not in allowed}):
                raise ValueError('An approval changed more than its explicit unfinished Markdown role.')
            if any(asset not in b['assets'] for asset in a['assets']):
                raise ValueError('A previously retained native asset was removed.')
            review=read_json(transcriptions/'problems'/(pid+'.'+role+'.json'))
            preserve_reviewed_figures(a,b,review['assets'])
            body=(transcriptions/'problems'/(pid+'.'+role+'.md')).read_text()
            if nb[role].strip('\n')!=body.strip('\n') or nm[role]['status']!='ready':
                raise ValueError('Exported body differs from the approved transcription.')
            changed.append((pid,role))
    if set(changed)!=targets:
        raise ValueError('Scoped export did not match the approved target set.')


def run(corpus, transcriptions, approval_path, output, selections=None, *, role_budget=20):
    corpus,transcriptions,output=(Path(p).resolve() for p in (corpus,transcriptions,output))
    if (output.is_relative_to(corpus) or corpus.is_relative_to(output)
            or output.is_relative_to(transcriptions) or transcriptions.is_relative_to(output)
            or hand_checked(output)):
        raise ValueError('A reviewed scope must use isolated output.')
    approval=read_json(approval_path)
    rows=approval['records']
    targets={(r['problem_id'],r['role']) for r in rows}
    if (type(role_budget) is not int or not 1<=role_budget<=500
            or not targets or len(targets)!=len(rows) or len(targets)>role_budget
            or (role_budget>20 and approval.get('publication_role_budget')!=role_budget)):
        raise ValueError('The approved scope needs unique bounded roles.')
    for row in rows:
        prefix=transcriptions/'problems'/(row['problem_id']+'.'+row['role'])
        if (sha(Path(str(prefix)+'.md'))!=row['markdown_sha256']
                or sha(Path(str(prefix)+'.json'))!=row['review_sha256']
                or read_json(Path(str(prefix)+'.json'))['status']!='ready'):
            raise ValueError('An approved transcription changed.')
    with single_writer(output):
        prepared=output/'preparation.json'
        if not prepared.exists():
            if sha(corpus/'manifest.json')!=approval['baseline_manifest_sha256']:
                raise ValueError('Explicitly reconcile the approved scope against the current baseline.')
            manifest=read_json(corpus/'manifest.json')
            ids={p for p,r in targets};cids=set()
            while True:
                next_cids={m['contest_id'] for p in ids for m in manifest['problems'][p]['memberships']}
                next_ids={m['problemId'] for c in next_cids for m in manifest['contests'][c]['problems']}
                if next_cids==cids and next_ids==ids:break
                ids,cids=next_ids,next_cids
                if len(ids)>100:
                    raise ValueError('Reviewed membership closure exceeds the 100-problem scope budget.')
            scoped={**manifest,'problems':{p:copy.deepcopy(manifest['problems'][p]) for p in ids},
                    'contests':{c:copy.deepcopy(manifest['contests'][c]) for c in cids}}
            scoped['counts']=counts(scoped)
            save(output/'manifest.json',scoped);save(output/'baseline-manifest.json',scoped)
            catalog=read_json(corpus/'inputs/catalog.json')
            contests,problems,_=catalog_records(catalog,cids)
            save(output/'inputs/catalog.json',{'ok':True,'data':{
                'contests':list(contests.values()),'problems':list(problems.values())}})
            write_file(output/'inputs/archive-index.json',(corpus/'inputs/archive-index.json').read_bytes())
            selector=Path(selections).resolve() if selections is not None else ROOT/'source-lists/sources.json'
            write_file(output/'inputs/source-selections.json',selector.read_bytes())
            retain_scope_sources(corpus,output,scoped)
            for pid in ids:
                data=(corpus/'problems'/(pid+'.md')).read_bytes()
                write_file(output/'problems'/(pid+'.md'),data)
                write_file(output/'baseline-markdown'/(pid+'.md'),data)
            overlay=output/'inputs/transcriptions'
            for path in DEFAULT_TRANSCRIPTIONS.rglob('*'):
                if path.is_file():
                    destination=overlay/path.relative_to(DEFAULT_TRANSCRIPTIONS)
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    if destination.exists():
                        if sha(destination)!=sha(path):
                            raise ValueError('An existing review overlay differs from its retained source.')
                    else:
                        try:
                            os.link(path,destination)
                        except OSError as error:
                            if error.errno!=errno.EXDEV:raise
                            write_file(destination,path.read_bytes())
            for path in transcriptions.rglob('*'):
                if path.is_file():
                    write_file(overlay/path.relative_to(transcriptions),path.read_bytes())
            save(prepared,{'approval_sha256':sha(approval_path),'baseline_sha256':sha(output/'baseline-manifest.json'),
                'source_selections_sha256':sha(output/'inputs/source-selections.json'),
                'contest_ids':sorted(cids),'problem_ids':sorted(ids),
                'implementation_sha256':sha(Path(__file__)),
                'exporter_sha256':sha(ROOT/'corpus/export_problem_corpus.py'),
                'checker_sha256':sha(ROOT/'corpus/check_problem_corpus.py')})
            del manifest,scoped
        prep=read_json(prepared)
        if (prep['approval_sha256']!=sha(approval_path) or prep['implementation_sha256']!=sha(Path(__file__))
                or prep['source_selections_sha256']!=sha(output/'inputs/source-selections.json')
                or prep['exporter_sha256']!=sha(ROOT/'corpus/export_problem_corpus.py')
                or prep['checker_sha256']!=sha(ROOT/'corpus/check_problem_corpus.py')):
            raise ValueError('A reviewed scope input or implementation changed after preparation.')
        args=Namespace(output=output,archive=LOCAL_ROOT,archive_index=output/'inputs/archive-index.json',
            selections=output/'inputs/source-selections.json',coverage_reviews=DEFAULT_COVERAGE_REVIEWS,
            packet_reviews=DEFAULT_PACKET_REVIEWS,native_resources=DEFAULT_NATIVE_RESOURCES,
            transcriptions=output/'inputs/transcriptions',published_pdfs=DEFAULT_PUBLISHED_PDFS,
            repository_editorials=DEFAULT_REPOSITORY_EDITORIALS,editorial_versions=DEFAULT_EDITORIAL_VERSIONS,
            contest=prep['contest_ids'],extract=True,assemble=True,scan_visuals=True,check_pages=False,progress=False)
        fitz.TOOLS.mupdf_display_errors(False);fitz.TOOLS.mupdf_display_warnings(False)
        if not (output/'export-completed.json').exists():
            export(args,read_json(output/'inputs/catalog.json'),{})
            save(output/'export-completed.json',{'manifest_sha256':sha(output/'manifest.json')})
        if read_json(output/'export-completed.json')['manifest_sha256']!=sha(output/'manifest.json'):
            raise ValueError('The completed scope export changed.')
        if not (output/'check-completed.json').exists():
            fitz.TOOLS.mupdf_warnings(reset=True)
            save(output/'verification.json',check_corpus(args))
            save(output/'check-completed.json',{'report_sha256':sha(output/'verification.json')})
        if read_json(output/'check-completed.json')['report_sha256']!=sha(output/'verification.json'):
            raise ValueError('The completed scope check changed.')
        before,after=read_json(output/'baseline-manifest.json'),read_json(output/'manifest.json')
        preserve_scope(before,after,targets,output/'baseline-markdown',output,transcriptions)
        proof=read_json(output/'verification.json')
        if proof['counts']!=after['counts']:
            raise ValueError('Reviewed scope counts differ from verification.')
        report={'status':'reviewed-Markdown-closed-scope-export-check-and-preservation-passed',
            'counts':after['counts'],'new_scoped_ready_roles':len(targets),'new_global_ready_roles':0,
            'PDF_slots_checked':proof['pdf_slots'],'reviewed_pdf_transcriptions':proof['reviewed_pdf_transcriptions'],
            'all_native_PDF_slots_unchanged':True,'all_unrelated_roles_and_metadata_unchanged':True,
            'global_install_performed':False,'approval_sha256':sha(approval_path),
            'full_goal_active':True,'full_goal_complete':False}
        save(output/'preservation-audit.json',report)
        print(report,flush=True)
        return report


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--corpus',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--transcriptions',type=Path,required=True)
    parser.add_argument('--approval',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--selections',type=Path,help='Explicit source-selection snapshot for a staged native corpus.')
    args=parser.parse_args()
    run(args.corpus,args.transcriptions,args.approval,args.output,args.selections)


if __name__=='__main__':main()
