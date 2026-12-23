"""Run local OCR and restore native PDF structure into isolated partial drafts.

The first registered native profile is Moscow2024. Header/sample/figure repair
does not approve body text or math. Reviewed Markdown is never an input.
"""
from argparse import ArgumentParser
import copy
import json
from pathlib import Path
import re
import sys
import time

import fitz
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.export_problem_corpus import read_json,write_file
from scripts.import_usaco_corpus_html import MARKDOWN,pandoc,markdown_with_code,expand_html_blocks
from scripts.problem_corpus_cpu_ocr import run as cpu_ocr
from scripts.problem_corpus_moscow_structure import extract as native_structure
from scripts.problem_corpus_pipeline import find_nodes,save,sha,single_writer


def plain(node):
    if isinstance(node,list):return ''.join(plain(child) for child in node)
    if not isinstance(node,dict):return ''
    if node.get('t')=='Str':return node['c']
    if node.get('t') in ('Space','SoftBreak','LineBreak'):return ' '
    if node.get('t') in ('Code','CodeBlock','Math'):return node['c'][1]
    return ''.join(plain(value) for value in node.values())


def is_image(block):return bool(find_nodes(block,'Image'))


def restore(document,fragment,native,figure_labels):
    source_blocks=fragment['blocks']
    if [b['t'] for b in source_blocks[:2]]!=['Header','Para']:
        raise ValueError('Native header structure changed.')
    sample_blocks=[copy.deepcopy(b) for b in source_blocks[2:] if not is_image(b)]
    images=[copy.deepcopy(b) for b in source_blocks[2:] if is_image(b)]
    expected_sample_labels=plain(sample_blocks)
    if not all(label in expected_sample_labels for label in ('standard input','standard output')):
        # Raw HTML interactive tables have no Str nodes until expansion.
        expanded=expand_html_blocks(copy.deepcopy(sample_blocks))
        if not all(label in plain(expanded) for label in ('standard input','standard output')):
            raise ValueError('Native samples lost their input/output labels.')
    body=[];tables=0;inserted_images=False;removed=[]
    title=plain(source_blocks[0]).strip()
    for index,block in enumerate(document['blocks']):
        value=plain(block).strip()
        metadata=all(label in value for label in ('Input file:','Output file:','Time limit:','Memory limit:'))
        if metadata or (block['t']=='Header' and value==title) or re.fullmatch(r'Page \d+ of \d+',value):
            removed.append({'block':index,'reason':'native-header-replacement-or-pagination'});continue
        if block['t']=='Table' and all(label in value for label in ('standard input','standard output')):
            if tables:raise ValueError('This native profile expects one sample table per statement.')
            body.extend(copy.deepcopy(sample_blocks));tables+=1;continue
        if images and value=='Note' and block['t'] in ('Para','Header'):
            if inserted_images:raise ValueError('Ambiguous native figure insertion heading.')
            body.append({'t':'Header','c':[4,['',[],[]],[{'t':'Str','c':'Note'}]]})
            body.extend(copy.deepcopy(images));inserted_images=True;continue
        if inserted_images and re.fullmatch(r'[\d.\s+-]+',value) and '.' in value:
            numbers=re.findall(r'\d+(?:\.\d+)?',value)
            if numbers and all(number in figure_labels for number in numbers):
                removed.append({'block':index,'reason':'native-figure-labels-retained-inside-SVG'});continue
        body.append(copy.deepcopy(block))
    if tables!=1 or bool(images)!=inserted_images:
        raise ValueError('Native sample/figure anchors do not match this OCR draft.')
    updated={**document,'blocks':body}
    markdown=native['native_header_markdown']+'\n'+markdown_with_code(updated)
    parsed=expand_html_blocks(json.loads(pandoc(markdown,MARKDOWN,'json')))
    native_parsed=expand_html_blocks(fragment)
    if [node[1] for node in find_nodes(parsed,'CodeBlock')]!=[node[1] for node in find_nodes(native_parsed,'CodeBlock')]:
        raise ValueError('Hybrid writing changed sample code or interactive blank rows.')
    if len(find_nodes(parsed,'Image'))!=len(native['assets']):
        raise ValueError('Hybrid draft lost a native SVG placement.')
    if find_nodes(parsed,'Math')!=find_nodes(expand_html_blocks(copy.deepcopy(updated)),'Math'):
        raise ValueError('Hybrid assembly changed retained OCR body math.')
    return markdown,removed


def assemble(corpus,cpu_report_path,pack_path,output):
    manifest=read_json(corpus/'manifest.json');pack=read_json(pack_path)
    if pack['baseline_manifest_sha256']!=sha(corpus/'manifest.json'):
        raise ValueError('Native source-pack baseline changed; re-extract explicitly.')
    source_rows={r['problem_id']:r for r in pack['records']}
    report=read_json(cpu_report_path);cpu_root=cpu_report_path.parent;pack_root=pack_path.parent
    rows=[]
    for row in report['records']:
        pid=row['problem_id'];native=source_rows[pid]
        pdf=manifest['problems'][pid]['materials']['statement']['pdf']
        if row['source_pdf_sha256']!=native['pdf_sha256'] or pdf['sha256']!=native['pdf_sha256']:
            raise ValueError('OCR/native parts refer to different selected PDF bytes.')
        artifact=(cpu_root/row['artifact_root']).resolve()
        if not artifact.is_relative_to(cpu_root.resolve()):raise ValueError('OCR artifact escapes its output.')
        candidate=artifact/row['markdown_path']
        if sha(candidate)!=row['output_sha256'][row['markdown_path']]:raise ValueError('OCR body changed.')
        fragment=pack_root/native['fragment_path']
        if sha(fragment)!=native['fragment_sha256']:raise ValueError('Native structure changed.')
        labels=set()
        with fitz.open(corpus/pdf['path']) as source:
            for asset in native['assets']:
                page=source[asset['locator']['page']-1]
                labels.update(w[4] for w in page.get_text('words',clip=fitz.Rect(asset['locator']['box'])))
        parse=lambda path:json.loads(pandoc(path.read_text(),MARKDOWN,'json'))
        body,removed=restore(parse(candidate),parse(fragment),native,labels)
        path=output/'drafts'/(pid+'.md');write_file(path,body.encode())
        for asset in native['assets']:
            name=Path(asset['path']).name;raw=pack_root/'assets'/name
            if sha(raw)!=asset['sha256']:raise ValueError('Native SVG changed.')
            write_file(output/'assets'/name,raw.read_bytes())
        receipt={'problem_id':pid,'role':'statement','status':'partial','index':row['index'],
            'pdf_sha256':pdf['sha256'],'source':pdf['source'],'markdown_sha256':sha(path),
            'native_pack_sha256':sha(pack_path),'OCR_markdown_sha256':sha(candidate),
            'native_sample_cases':len(native['sample_cases']),'native_figures':len(native['assets']),
            'assets':native['assets'],'removed_blocks':removed,
            'header_samples_and_figures_restored_from_exact_PDF':True,
            'OCR_body_math_AST_preserved':True,
            'issues':['Body prose, typography and math still require source-fidelity validation.'],
            'reviewed_pdf_pages':[],'readiness_granted':False,'model_API_calls':0,
            'reference_Markdown_used':False}
        save(path.with_suffix('.json'),receipt);rows.append(receipt)
    result={'status':'hybrid-drafts-complete-native-structure-restored-body-fidelity-pending',
            'records':rows,'drafts':len(rows),'canonical_writes':0,'new_ready_roles':0,
            'model_API_calls':0,'reference_Markdown_used':False}
    save(output/'report.json',result);return result


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--batch',type=Path,required=True)
    parser.add_argument('--marker',type=Path,required=True)
    parser.add_argument('--corpus',type=Path,default=ROOT/'storage/output/problem-corpus')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();corpus=args.corpus.resolve();output=args.output.resolve()
    if output.is_relative_to(corpus) or corpus.is_relative_to(output) or output.is_relative_to(ROOT/'raw'):
        raise ValueError('Use isolated hybrid output outside canonical/frozen corpus.')
    started=time.monotonic()
    with single_writer(output):
        cpu_ocr(args.batch,args.marker,output/'ocr')
        native_structure(corpus,output/'native')
        result=assemble(corpus,output/'ocr/report.json',output/'native/source-pack.json',output)
        result['elapsed_seconds']=time.monotonic()-started;save(output/'report.json',result)
    print(json.dumps({k:result[k] for k in ('status','drafts','elapsed_seconds','new_ready_roles')}))


if __name__=='__main__':main()
