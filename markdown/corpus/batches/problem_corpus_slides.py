"""Stage static editorial slides using complete ordered native task headings.

Every content page must name a known task. Credits stay as shared cover pages.
Statement PDF headings supply source-bound aliases without translating catalog titles.
Interactive PDF metadata is rejected; fresh Markdown remains partial.
"""
from argparse import ArgumentParser
import gzip
import hashlib
from pathlib import Path
import re
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

import fitz

from corpus import hand_checked
from corpus.check_problem_corpus import same_region, same_region_links
from corpus.export_problem_corpus import DEFAULT_OUTPUT, PdfStore, extract_text, read_json, source_info, write_file
from corpus.presentation_corpus_navigation import annotation_xrefs
from corpus.problem_corpus_pipeline import Cache, environment, save, sha, single_writer
from corpus.batches.problem_corpus_shared_book import normalized
from storage.archive import LOCAL_ROOT

PROFILE='static-full-page-task-slides-v1'
STATEMENT_HEADING=re.compile(r'^Problem\s+([A-Z][A-Z0-9]*)[.:]\s+(.+)$')


def statement_aliases(corpus, manifest, contest_id):
    titles,evidence={},{}
    for member in manifest['contests'][contest_id]['problems']:
        pid,index=member['problemId'],member['index'];problem=manifest['problems'][pid]
        titles[pid]={normalized(problem['title'])}
        pdf=problem['materials']['statement'].get('pdf')
        if not pdf or (pdf.get('source') or {}).get('contest_id')!=contest_id:
            continue
        path=corpus/pdf['path']
        if sha(path)!=pdf['sha256']:raise ValueError('The bound statement PDF changed.')
        headings=[]
        with fitz.open(path) as document:
            for number in range(min(3,len(document))):
                for block in document[number].get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
                    for line in block.get('lines',[]):
                        text=''.join(s['text'] for s in line['spans'])
                        match=STATEMENT_HEADING.fullmatch(normalized(text))
                        if match and max(s['size'] for s in line['spans'])>=12:
                            if match[1]!=index:
                                raise ValueError('Statement excerpt contains another native task heading.')
                            headings.append({'page':number+1,'box':list(line['bbox']),
                                             'text':text,'title':match[2]})
        unique={normalized(h['title']) for h in headings}
        if len(unique)==1:
            titles[pid].update(unique)
            evidence[pid]={'catalog_title':problem['title'],'catalog_index':index,
                'statement_pdf_sha256':pdf['sha256'],'statement_source':pdf['source'],
                'native_heading_anchors':headings,'translation_inferred':False}
        elif unique:
            raise ValueError('Statement title aliases are ambiguous.')
    return {p:sorted(v) for p,v in titles.items()},evidence


def propose(document, members, titles, year):
    if not members or len({m['index'] for m in members})!=len(members):
        raise ValueError('A slide source needs a complete unambiguous lineup.')
    if (document.get_toc() or document.embfile_count() or any(
            document.xref_get_key(document.pdf_catalog(),k)[0]!='null'
            for k in ('AcroForm','Names','OpenAction','AA'))):
        raise ValueError('Document navigation, actions, forms or attachments need another profile.')
    owners={}
    for member in members:
        pid,index=member['problemId'],member['index']
        for title in titles[pid]:
            for variant in (title,index+': '+title,index+'. '+title,'Problem '+index+'. '+title):
                key=normalized(variant)
                if key in owners and owners[key]!=pid:
                    raise ValueError('Native title aliases do not uniquely identify tasks.')
                owners[key]=pid
    pages=[];body_started=False;covers=[];runs=[];active=None;styles=[]
    for number,page in enumerate(document,1):
        if (page.rect.width<=page.rect.height or page.rotation or page.cropbox_position!=fitz.Point(0,0)
                or annotation_xrefs(page) or any(document.xref_get_key(page.xref,k)[0]!='null'
                                              for k in ('AA','Dur','Trans'))):
            raise ValueError('Only static unrotated landscape pages without actions are supported.')
        candidates=[]
        for block in page.get_text('dict',flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
            for line in block.get('lines',[]):
                text=''.join(s['text'] for s in line['spans']);key=normalized(text)
                size=max(s['size'] for s in line['spans'])
                if line['bbox'][1]>.35*page.rect.height or size<.035*page.rect.height:continue
                exact=owners.get(key)
                continuation={pid for title,pid in owners.items() if key.startswith(title+':')}
                if exact is not None:pid,continued=exact,False
                elif len(continuation)==1:pid,continued=next(iter(continuation)),True
                elif continuation:raise ValueError('A continuation heading is ambiguous.')
                else:continue
                candidates.append({'problem_id':pid,'continuation':continued,'text':text,
                    'box':list(line['bbox']),'font_size':size,
                    'fonts':sorted({s['font'] for s in line['spans']})})
        if not candidates:
            if body_started:raise ValueError('Every content slide must have a known native task heading.')
            covers.append(number)
            if len(covers)>3:raise ValueError('Introductory context exceeds the three-page cover budget.')
            pages.append({'page':number,'context':True,'all_native_ink_retained':True})
            continue
        if len(candidates)!=1:raise ValueError('Multiple task headings occur on one source page.')
        heading=candidates[0];pid=heading['problem_id']
        if heading['continuation'] and active!=pid:
            raise ValueError('A continuation cannot start a task or jump between tasks.')
        if active!=pid:runs.append({'problem_id':pid,'first':number,'last':number})
        else:runs[-1]['last']=number
        body_started=True;active=pid;styles.append((page.rect.width,page.rect.height,heading))
        pages.append({'page':number,'context':False,'heading':heading,'all_native_ink_retained':True,
            'bitmap_placements':len(page.get_image_info()),'native_drawing_groups':len(page.get_drawings())})
    if not covers or [r['problem_id'] for r in runs]!=[m['problemId'] for m in members]:
        raise ValueError('Native task sections do not match the complete ordered lineup.')
    cover_text=' '.join(document[n-1].get_text() for n in covers)
    years=re.findall(r'(?:19|20)\d{2}',str(year))
    if (not re.search(r'editorial|solutions?|problems?\s*review|algorithm\s*sketches',cover_text,re.I)
            or not years or not any(re.search(r'(?<!\d)'+re.escape(y)+r'(?!\d)',cover_text) for y in years)):
        raise ValueError('Shared covers need an explicit editorial/review role and catalog year.')
    _,_,first=styles[0]
    for width,height,heading in styles:
        if (abs(heading['box'][0]-first['box'][0])>2 or abs(heading['box'][1]-first['box'][1])>2
                or abs(heading['font_size']-first['font_size'])>.5 or heading['fonts']!=first['fonts']
                or abs(width-styles[0][0])>.5 or abs(height-styles[0][1])>.5):
            raise ValueError('Task heading typography or page geometry changes within the source.')
    return {r['problem_id']:{'pages':[r['first'],r['last']],'context_pages':[[1,covers[-1]]],
            'heading':pages[r['first']-1]['heading']['text']} for r in runs},pages


def stage(corpus, output, contest_id, manifest_path=None):
    corpus,output=Path(corpus).resolve(),Path(output).resolve()
    if output.is_relative_to(corpus) or corpus.is_relative_to(output) or hand_checked(output):
        raise ValueError('Use isolated slide staging outside the global corpus.')
    manifest_path=Path(manifest_path or corpus/'manifest.json')
    raw=manifest_path.read_bytes()
    if manifest_path.suffix=='.gz':raw=gzip.decompress(raw)
    import json
    manifest=json.loads(raw);snapshot=hashlib.sha256(raw).hexdigest();started=time.monotonic()
    contest=manifest['contests'][contest_id];members=contest['problems']
    if any({m['contest_id'] for m in manifest['problems'][r['problemId']]['memberships']}!={contest_id} for r in members):
        raise ValueError('This profile requires closed single-contest ownership.')
    material=contest['materials']['editorial'];pdf=material.get('pdf')
    if not pdf or pdf['kind']!='archived':raise ValueError('A retained native editorial booklet is required.')
    sources=[s for s in material['sources'] if s.get('archive_id') and s.get('source_sha256')==pdf['sha256']]
    if len(sources)!=1:raise ValueError('The native source archive binding is ambiguous.')
    source=sources[0];archives=read_json(corpus/'inputs/archive-index.json')
    metadata=archives[source['archive_id']];original=Path(LOCAL_ROOT)/metadata['sha256']
    if sha(original)!=source['source_sha256'] or original.stat().st_size!=metadata['size']:
        raise ValueError('Original slide source bytes changed.')
    env=environment();env['slide_profile_sha256']=sha(Path(__file__))
    with single_writer(output):
        titles,aliases=statement_aliases(corpus,manifest,contest_id)
        cache=Cache(output,env)
        def mapping(folder):
            with fitz.open(original) as document:
                if len(document)>150:raise ValueError('Slide source exceeds the 150-page staging budget.')
                locators,pages=propose(document,members,titles,contest.get('year'))
            save(folder/'locators.json',locators);save(folder/'source-page-coverage.json',pages)
            save(folder/'statement-native-title-aliases.json',aliases)
            return {'native_source_pages':len(pages)}
        mapped,mapping_result=cache.step('slide-map',{'source':source,'members':members,
            'titles':titles,'aliases':aliases,'year':contest.get('year')},mapping)
        locators=read_json(mapped/'locators.json')
        raw_source={'archiveId':source['archive_id'],'url':source['url'],'scope':'contest',
                    'contest_id':contest_id,'language':source.get('language')}
        store=PdfStore(output,Path(LOCAL_ROOT),archives);records=[];proposals={}
        with fitz.open(original) as document:
            for member in members:
                pid=member['problemId'];locator=locators[pid];info=source_info(raw_source,archives,locator)
                def excerpt(folder):
                    selected=store.selected_pdf(raw_source,locator)
                    write_file(folder/'editorial.pdf',selected.path.read_bytes())
                    write_file(folder/'problems/editorial.md',extract_text(selected).encode())
                    physical=[*range(1,locator['context_pages'][0][1]+1),
                              *range(locator['pages'][0],locator['pages'][1]+1)]
                    checks=[]
                    with fitz.open(selected.path) as copied:
                        if len(copied)!=len(physical):raise ValueError('Native slide page coverage changed.')
                        for i,n in enumerate(physical):
                            region={'page':n,'box':list(document[n-1].rect)}
                            if not (same_region(copied[i],document,region)
                                    and same_region_links(copied[i],document[n-1],region,source['url'])):
                                raise ValueError('Copied full source page differs from its native region.')
                            checks.append({'region':region,'full_page':True,'native_comparison_passed':True})
                    save(folder/'native-region-checks.json',checks)
                    return {'PDF_sha256':selected.digest,'source':info,'regions_checked':len(checks),
                            'markdown_status':'partial','fresh_Markdown_reviewed':False}
                folder,record=cache.step('slide-excerpt',{'source':info},excerpt)
                records.append({**member,**record,'artifact_root':str(folder.relative_to(output))})
                proposals[pid]={'editorial':{'contest_id':contest_id,'url':source['url'],
                    'source_sha256':source['source_sha256'],'locator':locator}}
        save(output/'source-selection-proposals.json',proposals)
        report={'status':'native-editorial-PDFs-staged-Markdown-partial','profile':PROFILE,
            'contest_id':contest_id,'contest_title':contest['title'],'source':source,
            'source_manifest_sha256':snapshot,'source_manifest_path':str(manifest_path),
            'native_source_pages':mapping_result['native_source_pages'],'problem_PDFs_staged':len(records),
            'PDFs_missing_globally_before_stage':sum(not manifest['problems'][r['problemId']]['materials']['editorial'].get('pdf') for r in members),
            'regions_compared':sum(r['regions_checked'] for r in records),'records':records,
            'statement_aliases_source_bound_without_translation':True,
            'model_calls':0,'network_requests':0,'global_install_performed':False,
            'elapsed_seconds':time.monotonic()-started,'stage_events':cache.events}
        save(output/'report.json',report)
        return report


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--corpus',type=Path,default=DEFAULT_OUTPUT)
    parser.add_argument('--manifest',type=Path)
    parser.add_argument('--contest',required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=stage(args.corpus,args.output,args.contest,args.manifest)
    print({k:v for k,v in result.items() if k not in ('records','stage_events')},flush=True)


if __name__=='__main__':main()
