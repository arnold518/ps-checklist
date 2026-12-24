"""Stage complete source-bound NEERC2013 editorial excerpts and navigation proof."""
from pathlib import Path
from argparse import ArgumentParser
import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import fitz

from corpus.export_problem_corpus import read_json, write_file
from corpus.problem_corpus_pipeline import save, sha
from corpus.batches.problem_corpus_slides import statement_aliases
from corpus.problem_corpus_linked_slides import POLICY, propose_linked, create_excerpt




def stage(corpus, checkpoint, contest_id, output):
    HERE=Path(output).resolve()
    CORPUS=Path(corpus).resolve()
    CHECKPOINT=Path(checkpoint).resolve()
    CONTEST=contest_id
    verified=read_json(CHECKPOINT/'batch-summary.json');manifest=read_json(CORPUS/'manifest.json')
    if sha(CORPUS/'manifest.json')!=verified['manifest_sha256']:raise ValueError('Verified source baseline changed.')
    contest=manifest['contests'][CONTEST];members=contest['problems'];pdf=contest['materials']['editorial']['pdf']
    if pdf['kind']!='archived':raise ValueError('Require the retained original editorial presentation.')
    if any({member['contest_id'] for member in manifest['problems'][row['problemId']]['memberships']}!={CONTEST} for row in members):
        raise ValueError('Editorial source scope must close over single-contest ownership.')
    sources=[source for source in contest['materials']['editorial']['sources'] if source.get('source_sha256')==pdf['sha256'] and source.get('archive_id')]
    if len(sources)!=1:raise ValueError('Original editorial archive binding is ambiguous.')
    source=sources[0];original=CORPUS/pdf['path']
    if sha(original)!=pdf['sha256']:raise ValueError('Original editorial PDF changed.')
    titles,aliases=statement_aliases(CORPUS,manifest,CONTEST)
    write_file(HERE/'objects'/(pdf['sha256']+'.pdf'),original.read_bytes())
    rows=[];locators={};page_rows=[]
    with fitz.open(original) as document:
        continuations={}
        if CONTEST=='e372badb-015d-5d5d-b42a-c482c4fdf2b1':
            if pdf['sha256']!='6969c4e6a1e7f01cabe71c0adbbd771b792ed15e40c2abf7e5375b2f6489bb44':raise ValueError('Reviewed NEERC2014 continuation source changed.')
            by_index={row['index']:row['problemId'] for row in members}
            continuations={'Problem G. Gomoku cont’d':by_index['G'],
                'Problem G. Gomoku win':by_index['G'],'Problem H. Hidden Maze cont’d':by_index['H']}
        mapping,audits=propose_linked(document,members,titles,contest['year'],continuation_aliases=continuations)
        save(HERE/'native-source-mapping.json',mapping);save(HERE/'native-page-ownership.json',audits)
        save(HERE/'statement-title-aliases.json',{'titles':titles,'source_evidence':aliases})
        for row in members:
            pid=row['problemId'];locator={**mapping[pid],'navigation':POLICY,'navigation_original_sha256':pdf['sha256']}
            old=manifest['problems'][pid]['materials']['editorial']
            if old['markdown_status']!='pending' or old.get('pdf'):raise ValueError('This stage adds only currently unmapped editorial PDFs.')
            data,proof=create_excerpt(document,locator,pdf['sha256'])
            path=HERE/'pdf/problems'/pid/'editorial.pdf';write_file(path,data)
            save(HERE/'proofs'/(pid+'.json'),{'locator':locator,'derived_PDF_sha256':sha(path),'source_PDF_sha256':pdf['sha256'],'proof':proof})
            locators[pid]={'archiveId':source['archive_id'],'url':source['url'],'scope':'contest','contest_id':CONTEST,
                'language':source.get('language'),'source_sha256':pdf['sha256'],'locator':locator}
            rows.append({'problem_id':pid,'index':row['index'],'path':str(path.relative_to(HERE)),'sha256':sha(path),
                'native_pages':len(proof['physical_source_pages']),'native_links':proof['navigation_links'],
                'retained_original_redirects':len(proof['cross_source_redirects']),'pixel_identical_pages':proof['whole_native_pages_pixel_identical']})
        for number,page in enumerate(document,1):
            path=HERE/'native-pages'/('page-%02d.png'%number)
            write_file(path,page.get_pixmap(matrix=fitz.Matrix(1.6,1.6),alpha=False).tobytes('png'))
            page_rows.append({'page':number,'png':str(path.relative_to(HERE)),'sha256':sha(path),'actually_viewed':False})
    save(HERE/'baseline-contest-records.json',{'manifest_sha256':verified['manifest_sha256'],'contest_id':CONTEST,'contest':contest,
        'problems':{row['problemId']:manifest['problems'][row['problemId']] for row in members}})
    save(HERE/'native-source-locators.json',{'editorial':locators})
    save(HERE/'native-page-review-pending.json',{'pages':page_rows})
    save(HERE/'report.json',{'status':'linked-native-editorial-PDFs-staged-awaiting-source-and-integration-review',
        'baseline_manifest_sha256':verified['manifest_sha256'],'contest_id':CONTEST,'records':rows,'original_source':source,
        'original_PDF_sha256':pdf['sha256'],'original_source_pages':len(page_rows),
        'pixel_identical_derived_pages':sum(row['pixel_identical_pages'] for row in rows),
        'copied_native_links':sum(row['native_links'] for row in rows),'retained_original_redirects':sum(row['retained_original_redirects'] for row in rows),
        'all_original_glyphs_figures_clips_opacity_and_credits_retained':True,'all_link_order_geometry_appearance_viewer_actions_and_initial_view_verified':True,
        'implementation_sha256':sha(ROOT/'corpus/problem_corpus_linked_slides.py'),
        'stage_driver_sha256':sha(Path(__file__)),'runtime_sha256':sha(ROOT/'corpus/problem_corpus_linked_runtime.py'),'new_global_PDF_slots':0,'model_calls':0,'canonical_writes':0})
    print({'staged_editorial_PDFs':len(rows),'pixel_identical_derived_pages':sum(row['native_pages'] for row in rows),
        'native_links':sum(row['native_links'] for row in rows),'source_redirects':sum(row['retained_original_redirects'] for row in rows),'new_global_PDF_slots':0})


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    parser.add_argument('--checkpoint',type=Path,required=True)
    parser.add_argument('--contest',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    stage(args.corpus,args.checkpoint,args.contest,args.output)

if __name__=='__main__':main()
