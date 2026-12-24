"""Compose a native editorial addition followed by its checked Markdown approvals.

Existing statement roles stay exact. The native and Markdown phases each retain
independent closed-scope proofs and never manufacture a statement transition.
"""
import copy
from collections import Counter
from corpus.batches.problem_corpus_merge import counts,images,slots,compare_diagnostics
from corpus.batches.problem_corpus_integrate import compose as compose_markdown


def compose_source(baseline,before,after,contest_id,native):
    ids={m['problemId'] for m in baseline['contests'][contest_id]['problems']}
    if (not ids or set(before['problems'])!=ids or set(after['problems'])!=ids
            or set(before['contests'])!={contest_id} or set(after['contests'])!={contest_id}
            or before['contests'][contest_id]!=baseline['contests'][contest_id]
            or any(before['problems'][p]!=baseline['problems'][p] for p in ids)
            or any({m['contest_id'] for m in baseline['problems'][p]['memberships']}!={contest_id} for p in ids)):
        raise ValueError('Source addition requires an exact complete single-contest baseline.')
    rows={r['problem_id']:r for r in native['records']}
    if (set(rows)!=ids or len(rows)!=len(native['records'])
            or native['full_page_comparisons_passed']!=2*len(ids)):
        raise ValueError('Native PDF proof must cover the whole contest.')
    pages=[row['source']['locator']['pages'][0] for row in rows.values()]
    if sorted(pages)!=list(range(2,len(ids)+2)):
        raise ValueError('One distinct own slide per problem must cover the complete booklet after its credit cover.')
    source_hash=native['source_original_sha256'];common=None
    for pid in ids:
        a,b=before['problems'][pid],after['problems'][pid]
        if {k:v for k,v in a.items() if k!='materials'}!={k:v for k,v in b.items() if k!='materials'}:
            raise ValueError('Source addition changed problem metadata.')
        if a['materials']['statement']!=b['materials']['statement']:
            raise ValueError('An editorial source addition changed its statement role.')
        old,new=a['materials']['editorial'],b['materials']['editorial'];row=rows[pid]
        locator=row['source']['locator']
        if (set(locator)!={'pages','context_pages'} or locator['context_pages']!=[[1,1]]
                or len(locator['pages'])!=2 or locator['pages'][0]!=locator['pages'][1]
                or locator['pages'][0]<2 or len(row['comparisons'])!=2
                or [v['region']['page'] for v in row['comparisons']]!=[1,locator['pages'][0]]
                or not all(v['native_comparison_passed'] for v in row['comparisons'])):
            raise ValueError('Each native task slide and shared credit cover need exact full-page proofs.')
        if (old.get('pdf') or old['markdown_status']!='missing' or old['shared_candidates']
                or new['markdown_status']!='partial' or not new.get('pdf') or new['pdf']['kind']!='excerpt'
                or new['pdf']['sha256']!=row['PDF_sha256'] or new['pdf']['source']!=row['source']
                or new['preferred_source']!=row['source']
                or row['source']['source_sha256']!=source_hash or row['source']['contest_id']!=contest_id):
            raise ValueError('Only missing editorial roles may gain their exact native partial excerpts.')
        shared={**row['source'],'locator':None}
        if common is None:common=shared
        if (shared!=common or new['shared_candidates']!=[shared]
                or new['markdown_sources']!=[{**row['source'],'method':'pdf_text'}]):
            raise ValueError('Editorial source inventories differ from the one checked publication.')
        allowed_editorial={'shared_candidates','preferred_source','markdown_status','markdown_sources','pdf'}
        if {k:v for k,v in old.items() if k not in allowed_editorial}!={k:v for k,v in new.items() if k not in allowed_editorial}:
            raise ValueError('Existing editorial evidence, assets or versions changed.')
    a,b=before['contests'][contest_id],after['contests'][contest_id]
    if ({k:v for k,v in a.items() if k!='materials'}!={k:v for k,v in b.items() if k!='materials'}
            or a['materials']['statement']!=b['materials']['statement']):
        raise ValueError('Contest identity or its statement source changed.')
    old,new=a['materials']['editorial'],b['materials']['editorial']
    if (old.get('pdf') or old.get('original_pdf') or old['sources'] or new.get('original_pdf')
            or new['sources']!=[common] or new['pdf']['sha256']!=source_hash or new['pdf']['kind']!='archived'
            or new['individual_pdf_count']!=len(ids) or new['order_status']!='verified' or new['coverage_status']!='verified'
            or new['original_order']['status']!='verified' or new['original_order']['source_sha256']!=source_hash
            or new['original_order']['members']!=[{'problem_id':m['problemId'],'source_start':[rows[m['problemId']]['source']['locator']['pages'][0],0]} for m in a['problems']]
            or new['original_coverage']['source_sha256']!=source_hash
            or new['original_coverage']['status']!='verified'
            or set(new['original_coverage']['covered_problem_ids'])!=ids or new['original_coverage']['excluded_problem_ids']):
        raise ValueError('The complete original editorial needs exact verified coverage and order.')
    allowed_contest={'sources','individual_pdf_count','order_status','coverage_status','source_coverage_reviews','pdf','original_order','original_coverage'}
    if {k:v for k,v in old.items() if k not in allowed_contest}!={k:v for k,v in new.items() if k not in allowed_contest}:
        raise ValueError('An unrelated contest editorial field changed.')
    reviews=[r for r in after.get('source_coverage_reviews',[]) if
        (r['contest_id'],r['role'],r['url'],r['source_sha256'])==(contest_id,'editorial',common['url'],source_hash)]
    if len(reviews)!=1 or any(r['contest_id']==contest_id and r['role']=='editorial' for r in baseline.get('source_coverage_reviews',[])):
        raise ValueError('The new complete editorial needs one distinct source-coverage review.')
    result=copy.deepcopy(baseline);result['problems'].update(copy.deepcopy(after['problems']));result['contests'][contest_id]=copy.deepcopy(b)
    result['source_coverage_reviews']=[*result.get('source_coverage_reviews',[]),*copy.deepcopy(reviews)];result['counts']=counts(result)
    previous,current=slots(baseline),slots(result)
    if (any(current.get(k)!=v for k,v in previous.items()) or set(current)-set(previous)
            !={('problems',p,'editorial','pdf') for p in ids}|{('contests',contest_id,'editorial','pdf')}
            or not images(baseline)<=images(result)):
        raise ValueError('An existing PDF slot changed or unrelated slots/artwork were added or removed.')
    return result


def compose_publication(baseline,before,native_after,contest_id,native,reviewed_before,reviewed_after,targets):
    ids=set(before['problems'])
    if targets!={(pid,'editorial') for pid in ids}:
        raise ValueError('The approved editorials must cover exactly the complete new publication.')
    result=compose_source(baseline,before,native_after,contest_id,native)
    if (reviewed_before['problems']!=native_after['problems']
            or reviewed_before['contests']!=native_after['contests']):
        raise ValueError('Editorial approval does not start from the checked new-source scope.')
    return compose_markdown(result,None,reviewed_before,reviewed_after,targets)


def contest_status_counts(manifest,status_key):
    values=Counter(material[status_key] for contest in manifest['contests'].values()
                   for material in contest['materials'].values())
    if set(values)-{'verified','unverified','missing'}:
        raise ValueError('Unknown contest verification state.')
    return {key:values[key] for key in ('verified','unverified','missing')}


def validate_report(plan,old,fresh):
    if set(fresh)!=set(plan['fresh_report_keys']):
        raise ValueError('Fresh global verification report fields changed.')
    expected={'counts':plan['counts'],'pdf_slots':plan['pdf_slots'],
              'unique_pdf_files':plan['unique_pdf_files'],'unique_markdown_images':plan['unique_markdown_images'],
              'reviewed_pdf_transcriptions':old['reviewed_pdf_transcriptions']+len(plan['reviewed_targets']),
              'source_coverage_reviews':old['source_coverage_reviews']+1,
              'contest_pdf_order':plan['contest_pdf_order'],'contest_pdf_coverage':plan['contest_pdf_coverage']}
    if any(fresh.get(key)!=value for key,value in expected.items()):
        raise ValueError('Global verification differs from the exact editorial publication outcomes.')
    for key,value in fresh.items():
        if key not in expected and key!='pdf_diagnostics' and old.get(key)!=value:
            raise ValueError('An unrelated global verification field changed: '+key)
    return compare_diagnostics(old,fresh)
