"""Compose an explicitly checked new editorial publication and reviewed statements.

The missing-source case has its own invariants. It cannot replace any existing
PDF, approve fresh editorials, change identities, or discard prior source evidence.
"""
import copy
from corpus.batches.problem_corpus_merge import counts,images,slots,validate_selector_delta


def compose(baseline,before,after,contest_id,native,approved_statements):
    ids={m['problemId'] for m in baseline['contests'][contest_id]['problems']}
    if (not ids or set(before['problems'])!=ids or set(after['problems'])!=ids
            or set(before['contests'])!={contest_id} or set(after['contests'])!={contest_id}
            or before['contests'][contest_id]!=baseline['contests'][contest_id]
            or any(before['problems'][p]!=baseline['problems'][p] for p in ids)
            or any({m['contest_id'] for m in baseline['problems'][p]['memberships']}!={contest_id} for p in ids)):
        raise ValueError('Source addition requires an exact complete single-contest baseline.')
    rows={r['problem_id']:r for r in native['records']}
    if (set(rows)!=ids or len(rows)!=len(native['records']) or set(approved_statements['problems'])!=ids
            or native['full_page_comparisons_passed']!=2*len(ids)):
        raise ValueError('Native PDF proof and statement approvals must cover the whole contest.')
    source_hash=native['source_original_sha256'];common=None
    for pid in ids:
        a,b=before['problems'][pid],after['problems'][pid]
        if {k:v for k,v in a.items() if k!='materials'}!={k:v for k,v in b.items() if k!='materials'}:
            raise ValueError('Source addition changed problem metadata.')
        statement=b['materials']['statement'];old_statement=a['materials']['statement']
        allowed_statement={'preferred_source','markdown_status','markdown_sources','assets','source_figures'}
        if (statement!=approved_statements['problems'][pid]['materials']['statement']
                or old_statement['markdown_status']=='ready' or statement['markdown_status']!='ready'
                or {k:v for k,v in old_statement.items() if k not in allowed_statement}
                !={k:v for k,v in statement.items() if k not in allowed_statement}
                or any(asset not in statement['assets'] for asset in old_statement['assets'])):
            raise ValueError('Statement differs from its approved unchanged-source transition.')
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


def input_revisions(catalog,new_catalog,archives,new_archives,selectors,new_selectors,coverage,new_coverage,*,contest_id,material,metadata,ids):
    expected=copy.deepcopy(catalog);contests=[c for c in expected['data']['contests'] if c['id']==contest_id]
    if len(contests)!=1 or any(m['role']=='editorial' for m in contests[0].get('materials',[])):
        raise ValueError('The new contest source must fill an empty editorial role.')
    contests[0].setdefault('materials',[]).append(material)
    if expected!=new_catalog:raise ValueError('Catalog revision changed more than the new contest editorial material.')
    aid=material['archiveId']
    if aid in archives or new_archives!={**archives,aid:metadata}:raise ValueError('Archive revision must add exactly one new source.')
    validate_selector_delta(selectors,new_selectors,set(ids),'editorial')
    for pid in ids:
        source=new_selectors[pid]['editorial']
        if (source['contest_id'],source['url'],source['source_sha256'])!=(contest_id,material['url'],metadata['sha256']):
            raise ValueError('A new editorial selector names an unrelated publication.')
    if ({k:v for k,v in coverage.items() if k!='sources'}!={k:v for k,v in new_coverage.items() if k!='sources'}
            or new_coverage['sources'][:-1]!=coverage['sources']):
        raise ValueError('Existing source-coverage reviews changed.')
    review=new_coverage['sources'][-1]
    if (review['contest_id'],review['role'],review['url'],review['source_sha256'])!=(contest_id,'editorial',material['url'],metadata['sha256']) or set(review['covered_problem_ids'])!=set(ids):
        raise ValueError('Only the exact complete new editorial coverage may be appended.')
