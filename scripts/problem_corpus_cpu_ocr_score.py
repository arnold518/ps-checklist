"""Evaluate isolated CPU OCR against held-out reviewed bodies; never grant readiness."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.export_problem_corpus import read_json
from scripts.import_usaco_corpus_html import MARKDOWN, pandoc, expand_html_blocks
from scripts.problem_corpus_pipeline import find_nodes,save,sha


def text(node):
    if isinstance(node,list):return ''.join(text(x) for x in node)
    if not isinstance(node,dict):return ''
    if node.get('t')=='Str':return node['c']
    if node.get('t') in ('Space','SoftBreak','LineBreak'):return ' '
    if node.get('t') in ('Code','CodeBlock','Math'):return node['c'][1]
    return ''.join(text(v) for v in node.values())


def math_key(value):
    # Similarity metric only: this does not establish semantic equivalence.
    return re.sub(r'\s+','',value.replace('\\leq','\\le').replace('\\geq','\\ge'))


def sample_columns(document):
    found=[]
    for table in find_nodes(document,'Table'):
        heads=table[3][1]
        if len(heads)!=1:continue
        labels=[text(cell[-1]).strip() for cell in heads[0][1]]
        if not {'standard input','standard output'}<=set(labels):continue
        indices=[labels.index(label) for label in ('standard input','standard output')]
        rows=[row for group in table[4] for row in group[2]+group[3]]
        streams=[[text(row[1][i][-1]).split() for row in rows if text(row[1][i][-1]).strip()] for i in indices]
        found.append({'header_columns':indices,'column_count':len(labels),'streams':streams})
    return found


def evaluate(pilot,converted):
    batch=read_json(pilot/'batch.json');report=read_json(converted/'report.json')
    sources={r['index']:r for r in batch['records']};rows=[]
    for record in report['records']:
        index=record['index'];gold=pilot/'references/problems'/(index+'.md')
        candidate=converted/record['artifact_root']/record['markdown_path']
        assert sha(gold)==sources[index]['reference_markdown_sha256']
        assert sha(candidate)==record['output_sha256'][record['markdown_path']]
        parse=lambda p:expand_html_blocks(json.loads(pandoc(p.read_text(),MARKDOWN,'json')))
        expected,actual=parse(gold),parse(candidate)
        gold_math=Counter(math_key(node[1]) for node in find_nodes(expected,'Math'))
        actual_math=Counter(math_key(node[1]) for node in find_nodes(actual,'Math'))
        samples=[node[1] for node in find_nodes(expected,'CodeBlock')]
        expected_streams=[[[*line.split()] for sample in samples[side::2]
                          for line in sample.splitlines() if line.strip()] for side in (0,1)]
        tables=sample_columns(actual)
        actual_streams=[[line for table in tables for line in table['streams'][side]] for side in (0,1)]
        gold_images=len(find_nodes(expected,'Image'));images=len(find_nodes(actual,'Image'))
        failures=[]
        if expected_streams!=actual_streams:failures.append('sample-values-not-associated-with-their-native-input-output-header-columns')
        if images<gold_images:failures.append('native-diagram-missing')
        missing=list((gold_math-actual_math).elements())
        if missing:failures.append('reviewed-math-expressions-not-retained-exactly-requires-fidelity-review')
        rows.append({'index':index,'problem_id':record['problem_id'],'pdf_sha256':record['source_pdf_sha256'],
            'candidate_markdown_sha256':sha(candidate),'reference_markdown_sha256':sha(gold),
            'elapsed_seconds':record['elapsed_seconds'],'peak_worker_RSS_KiB':record['peak_worker_RSS_KiB'],
            'gold_math_expressions':sum(gold_math.values()),'candidate_math_expressions':sum(actual_math.values()),
            'exact_normalized_math_matches':sum((gold_math&actual_math).values()),
            'math_comparison_is_conservative_not_semantic_equivalence':True,
            'unmatched_gold_math_expressions':missing,'gold_diagram_placements':gold_images,
            'candidate_image_placements':images,'sample_named_columns_match_gold':expected_streams==actual_streams,
            'sample_table_shapes':[{'header_columns':t['header_columns'],'column_count':t['column_count']} for t in tables],
            'needs_fidelity_review':bool(failures),'exceptions':failures,'ready_approval':False})
    return {'mode':'forced-all-text-OCR' if report['records'][0]['profile']['force_ocr'] else 'native-text-plus-math-OCR',
            'records':rows,'conversion_seconds':sum(r['elapsed_seconds'] for r in rows),
            'peak_worker_RSS_MiB':max(r['peak_worker_RSS_KiB'] for r in rows)/1024,
            'drafts':len(rows),'problems_with_fidelity_exceptions':sum(r['needs_fidelity_review'] for r in rows),
            'new_ready_roles':0,'API_calls':0,'gold_passed_to_converter':False,
            'cold_model_downloads_included_in_first_mode':report['records'][0]['profile']['force_ocr']}


def main():
    parser=ArgumentParser(description=__doc__);parser.add_argument('--pilot',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    report={'status':'fresh-local-CPU-drafting-tested-fidelity-exceptions-retained','PDFs':3,'pages':4,
        'modes':[evaluate(args.pilot,args.pilot/name) for name in ('converted','converted-native-text')],
        'canonical_writes':0,'gold_used_only_for_evaluation':True,'production_auto_approval_enabled':False,
        'interactive_AI_setup_and_evaluation_still_use_tokens':True,
        'limitations':['Three English TeX PDFs are a bounded pilot, not a corpus-wide accuracy estimate.',
                       'Missing source math/image/header structure remains a readiness blocker.',
                       'The current corpus pipeline is pinned; this separate draft worker does not modify frozen implementation files.']}
    native=args.pilot/'native-structure/comparison.json'
    if native.exists():report['deterministic_native_structure_pilot']=read_json(native)
    probe=args.pilot/'cache-integrity-probe.json'
    if probe.exists():report['cache_integrity_probe']=read_json(probe)
    report['warm_cache_hits_verified']=sum(row.get('cache_hit',False)
        for row in read_json(args.pilot/'converted-native-text/report.json')['records'])
    save(args.output,report)
    print(json.dumps({m['mode']:{'seconds':round(m['conversion_seconds'],2),'exceptions':m['problems_with_fidelity_exceptions']} for m in report['modes']}))


if __name__=='__main__':main()
