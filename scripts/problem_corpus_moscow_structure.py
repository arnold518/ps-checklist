"""Extract native headers, samples and figures for the reviewed Moscow PDF family.

Source-only extraction precedes optional comparison with reviewed Markdown.
The artifact is an incomplete source pack, not an approved statement body.
"""
from argparse import ArgumentParser
import html
import json
import math
from pathlib import Path
import sys
import time
import unicodedata

import fitz
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.export_problem_corpus import Pdf,PdfStore,read_json,write_file,split_problem
from scripts.problem_corpus_editions import checked_figure_box
from scripts.import_usaco_corpus_html import MARKDOWN,pandoc,expand_html_blocks
from scripts.problem_corpus_pipeline import find_nodes,save,sha
from storage.archive import LOCAL_ROOT

CID='553b6f81-9bc2-5fcc-916e-690e0c519ab7'


def nfkc(text):return unicodedata.normalize('NFKC',text)


def extract(corpus,output):
    manifest=read_json(corpus/'manifest.json')
    store=PdfStore(output,LOCAL_ROOT,read_json(corpus/'inputs/archive-index.json'))
    rows=[]
    for member in manifest['contests'][CID]['problems']:
        pid=member['problemId'];record=manifest['problems'][pid]['materials']['statement']['pdf']
        assert sha(corpus/record['path'])==record['sha256']
        samples=[];assets=[];sample_md=[];interactive_events=[]
        with fitz.open(corpus/record['path']) as document:
            native=nfkc(document[0].get_text()).splitlines()
            assert native[1:8:2]==['Input file:','Output file:','Time limit:','Memory limit:']
            input_box=min(document[0].search_for('standard input'),key=lambda b:b.y0)
            spans=[s for block in document[0].get_text('dict')['blocks'] for line in block.get('lines',[])
                   for s in line['spans'] if fitz.Rect(s['bbox']).intersects(input_box)]
            italic=any(s['flags']&2 for s in spans)
            label=lambda s:('*`'+s+'`*') if italic else ('`'+s+'`')
            header='### '+native[0]+'\n\nInput file: '+label(native[2])+'  \nOutput file: '+label(native[4])+'  \nTime limit: '+native[6]+'  \nMemory limit: '+native[8]+'\n'
            interactive='This is an interactive problem.' in document[0].get_text()
            for number,page in enumerate(document,1):
                drawings=page.get_drawings();tables=[]
                h=sorted({round(d['rect'].y0,3) for d in drawings if d['rect'].width>400
                          and d['rect'].height<1 and 40<d['rect'].y0<790})
                if h:
                    v=sorted({round(d['rect'].x0,3) for d in drawings if d['rect'].width<1
                              and d['rect'].height>5 and h[0]-.01<=d['rect'].y0<h[-1]})
                    if len(v)!=3:raise ValueError('Unsupported native sample table geometry.')
                    tables=[fitz.Rect(v[0]-.5,h[0]-.5,v[-1]+.5,h[-1]+.5)]
                    for y0,y1 in zip(h[1:-1],h[2:]):
                        streams=[];events=[]
                        for side in (0,1):
                            clip=fitz.Rect(v[side]+.2,y0+.2,v[side+1]-.2,y1-.2)
                            lines=[]
                            for block in page.get_text('dict',clip=clip)['blocks']:
                                for line in block.get('lines',[]):
                                    value=nfkc(''.join(s['text'] for s in line['spans'])).replace('−','-')
                                    if value.strip():lines.append((line['bbox'][1],value));events.append((line['bbox'][1],side,value))
                            streams.append('\n'.join(value for _,value in sorted(lines)))
                        samples.append(streams)
                        if interactive:
                            events.sort();ys=sorted({round(y,2) for y,_,_ in events})
                            columns=[['']*len(ys),['']*len(ys)]
                            for y,side,value in events:columns[side][ys.index(round(y,2))]=value
                            encoded=['&#10;'.join(html.escape(value) for value in column) for column in columns]
                            sample_md.append('<table>\n<thead><tr><th><em><code>standard input</code></em></th><th><em><code>standard output</code></em></th></tr></thead>\n<tbody><tr><td><pre>'+encoded[0]+'</pre></td><td><pre>'+encoded[1]+'</pre></td></tr></tbody>\n</table>')
                            interactive_events.extend({'page':number,'side':['input','output'][side],'text':value,'y':y} for y,side,value in events)
                        else:
                            sample_md.extend(label(name)+'\n\n``` text\n'+value+'\n```' for name,value in zip(('standard input','standard output'),streams))
                ink=[]
                for drawing in drawings:
                    r=drawing['rect'];padded=fitz.Rect(r.x0-.01,r.y0-.01,r.x1+.01,r.y1+.01)
                    if r.y0>790 or any(t.intersects(padded) for t in tables):continue
                    ink.append(r)
                if ink:
                    box=fitz.Rect(min(r.x0 for r in ink),min(r.y0 for r in ink),max(r.x1 for r in ink),max(r.y1 for r in ink))
                    words=[fitz.Rect(w[:4]) for w in page.get_text('words') if w[1]<790
                           and not any(t.intersects(fitz.Rect(w[:4])) for t in tables)]
                    while True:
                        near=[w for w in words if math.hypot(max(box.x0-w.x1,w.x0-box.x1,0),max(box.y0-w.y1,w.y0-box.y1,0))<=12]
                        if not near:break
                        for word in near:box|=word;words.remove(word)
                    coordinates=[box.x0-4,box.y0-4,box.x1+4,box.y1+4]
                    checked_figure_box(page,coordinates)
                    asset=store.figure(Pdf(record['sha256'],corpus/record['path'],record['kind']),
                        record['source'],record['source'].get('locator') or {},
                        {'page':number,'box':coordinates,'alt':'Native selected-PDF diagram with all adjacent labels','vector_copy_version':1})
                    assets.append(asset)
        fragment=header+'\n'+'\n\n'.join(sample_md)+'\n'+''.join('\n!['+a['alt']+']('+a['path']+')\n' for a in assets)
        path=output/'fragments'/(pid+'.md');write_file(path,fragment.encode())
        rows.append({'index':member['index'],'problem_id':pid,'pdf_sha256':record['sha256'],
            'native_header_markdown':header,'sample_cases':samples,'interactive':interactive,
            'interactive_event_order':interactive_events,'assets':assets,
            'fragment_path':str(path.relative_to(output)),'fragment_sha256':sha(path),
            'source_only_extraction':True,'complete_statement_body':False})
    report={'profile':'Moscow2024-selected-native-PDFs-v1','baseline_manifest_sha256':sha(corpus/'manifest.json'),
            'records':rows,'model_calls':0,'network_requests':0,'reference_Markdown_used_for_extraction':False,
            'new_ready_roles':0,'canonical_writes':0}
    save(output/'source-pack.json',report);return report


def compare(corpus,output,report):
    rows=[]
    for row in report['records']:
        pid=row['problem_id'];metadata,_,body=split_problem((corpus/'problems'/(pid+'.md')).read_text(),pid)
        assert metadata['statement']['status']=='ready'
        ast=expand_html_blocks(json.loads(pandoc(body['statement'],MARKDOWN,'json')))
        blocks=[node[1] for node in find_nodes(ast,'CodeBlock')]
        gold=[blocks[i:i+2] for i in range(0,len(blocks),2)]
        fragment=expand_html_blocks(json.loads(pandoc((output/row['fragment_path']).read_text(),MARKDOWN,'json')))
        fragment_code=[node[1] for node in find_nodes(fragment,'CodeBlock')]
        words=lambda cases:[[[line.split() for line in stream.splitlines() if line.strip()] for stream in pair] for pair in cases]
        assets=metadata['statement']['assets']
        figures_match=len(assets)==len(row['assets']) and all(any(
            a['locator']['page']==b['locator']['page'] and fitz.Rect(b['locator']['box']).contains(fitz.Rect(a['locator']['box']))
            for b in row['assets']) for a in assets)
        result={'index':row['index'],'native_header_matches_reviewed_prefix':body['statement'].lstrip('\n').startswith(row['native_header_markdown']),
                'sample_cases_rows_and_tokens_match':words(gold)==words(row['sample_cases']),
                'interactive_blank_rows_and_columns_match':not row['interactive'] or fragment_code==blocks,
                'all_reviewed_figure_regions_retained_with_labels':figures_match}
        rows.append(result)
    passed=all(all(value for key,value in row.items() if key!='index') for row in rows)
    result={'status':'passed' if passed else 'needs-inspection','records':rows,'problems':len(rows),
            'sample_cases':sum(len(row['sample_cases']) for row in report['records']),
            'native_SVG_figures':sum(len(row['assets']) for row in report['records']),
            'reference_used_only_after_extraction':True,'complete_statement_body_conversion_proved':False,
            'new_ready_roles':0,'model_calls':0,'network_requests':0}
    save(output/'comparison.json',result)
    if not passed:raise ValueError('Native structure extraction did not reproduce the reviewed structure.')
    return result


def main():
    parser=ArgumentParser(description=__doc__);parser.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    parser.add_argument('--output',type=Path,required=True);parser.add_argument('--compare-reviewed',action='store_true');args=parser.parse_args()
    corpus,output=args.corpus.resolve(),args.output.resolve()
    if output.is_relative_to(corpus) or output.is_relative_to(ROOT/'raw'):raise ValueError('Use isolated source-pack output.')
    started=time.monotonic();report=extract(corpus,output);extraction_seconds=time.monotonic()-started
    if args.compare_reviewed:
        comparison=compare(corpus,output,report)
        comparison.update(extraction_seconds=extraction_seconds,total_seconds=time.monotonic()-started)
        save(output/'comparison.json',comparison);print(json.dumps(comparison))


if __name__=='__main__':main()
