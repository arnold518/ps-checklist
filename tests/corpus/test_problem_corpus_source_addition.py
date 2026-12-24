"""New-source composition rejects changes outside its exact source/role scope."""
import copy
import unittest
from corpus.batches.problem_corpus_source_addition import compose,input_revisions
from corpus.batches.problem_corpus_addition import validate_report

def fixture():
    source_hash='a'*64;common={'url':'https://example.org/review.pdf','source_sha256':source_hash,'contest_id':'contest','locator':None}
    statement={'markdown_status':'partial','pdf':{'sha256':'original-statement'},'assets':[],'preferred_source':None,'markdown_sources':[]}
    editorial={'markdown_status':'missing','pdf':None,'shared_candidates':[],'direct_sources':[],'excluded_sources':[],'assets':[],'retained_versions':[],'preferred_source':None,'markdown_sources':[]}
    cm={'sources':[],'individual_pdf_count':0,'order_status':'missing','coverage_status':'missing','source_coverage_reviews':[],'pdf':None}
    baseline={'problems':{},'contests':{'contest':{'title':'Original contest','problems':[{'problemId':p,'index':i} for p,i in [('p1','A'),('p2','B')]],'materials':{'statement':{'pdf':{'sha256':'contest-original'}},'editorial':cm}}},'source_coverage_reviews':[]}
    for p in ('p1','p2'):baseline['problems'][p]={'title':p,'memberships':[{'contest_id':'contest'}],'materials':{'statement':copy.deepcopy(statement),'editorial':copy.deepcopy(editorial)}}
    before=copy.deepcopy(baseline);after=copy.deepcopy(baseline);proof={'source_original_sha256':source_hash,'records':[],'full_page_comparisons_passed':4}
    for n,p in enumerate(('p1','p2'),2):
        st=after['problems'][p]['materials']['statement'];st.update(markdown_status='ready',preferred_source={'method':'manual'},markdown_sources=[{'method':'manual'}])
        source={**common,'locator':{'pages':[n,n],'context_pages':[[1,1]]}};pdf={'kind':'excerpt','sha256':str(n)*64,'source':source}
        ed=after['problems'][p]['materials']['editorial'];ed.update(markdown_status='partial',pdf=pdf,shared_candidates=[common],preferred_source=source,markdown_sources=[{**source,'method':'pdf_text'}])
        proof['records'].append({'problem_id':p,'PDF_sha256':pdf['sha256'],'source':source,'comparisons':[{'region':{'page':k},'native_comparison_passed':True} for k in (1,n)]})
    after['contests']['contest']['materials']['editorial'].update(sources=[common],individual_pdf_count=2,order_status='verified',coverage_status='verified',source_coverage_reviews=['new-review'],pdf={'kind':'archived','sha256':source_hash},
        original_order={'status':'verified','source_sha256':source_hash,'members':[{'problem_id':p,'source_start':[n,0]} for n,p in enumerate(('p1','p2'),2)]},
        original_coverage={'status':'verified','source_sha256':source_hash,'covered_problem_ids':['p1','p2'],'excluded_problem_ids':[]})
    after['source_coverage_reviews']=[{'contest_id':'contest','role':'editorial','url':common['url'],'source_sha256':source_hash}]
    approved=copy.deepcopy(after)
    return baseline,before,after,proof,approved

class SourceAdditionTests(unittest.TestCase):
    def invoke(self,values):
        b,old,new,proof,approved=values;return compose(b,old,new,'contest',proof,approved)

    def test_exact_addition_retains_originals_and_does_not_approve_editorials(self):
        values=fixture();result=self.invoke(values)
        self.assertEqual(result['counts']['markdown_statement_ready'],2)
        self.assertEqual(result['counts']['markdown_editorial_partial'],2)
        self.assertEqual(result['problems']['p1']['materials']['statement']['pdf'],values[0]['problems']['p1']['materials']['statement']['pdf'])
        self.assertEqual(len(values[0]['source_coverage_reviews']),0)

    def test_identity_or_unapproved_statement_changes_are_rejected(self):
        for kind in ('identity','statement','existing-editorial'):
            with self.subTest(kind=kind):
                values=fixture();b,old,new,proof,approved=values
                if kind=='identity':new['problems']['p1']['title']='Changed title'
                elif kind=='statement':new['problems']['p1']['materials']['statement']['pdf']={'sha256':'replacement'}
                else:
                    for m in (b,old):m['problems']['p1']['materials']['editorial']['pdf']={'sha256':'existing'}
                with self.assertRaises(ValueError):self.invoke(values)

    def test_fresh_editorial_cannot_be_called_ready(self):
        values=fixture();values[2]['problems']['p1']['materials']['editorial']['markdown_status']='ready'
        with self.assertRaisesRegex(ValueError,'partial excerpts'):self.invoke(values)

    def test_other_memberships_and_lost_source_cover_are_rejected(self):
        for kind in ('membership','cover','order'):
            with self.subTest(kind=kind):
                values=fixture()
                if kind=='membership':
                    for manifest in values[:3]:manifest['problems']['p1']['memberships'].append({'contest_id':'elsewhere'})
                elif kind=='cover':values[3]['records'][0]['comparisons'][0]['region']['page']=2
                else:values[2]['contests']['contest']['materials']['editorial']['original_order']['members'].reverse()
                with self.assertRaises(ValueError):self.invoke(values)

    def test_direct_source_or_retained_version_cannot_disappear(self):
        for field in ('direct_sources','retained_versions','assets'):
            with self.subTest(field=field):
                values=fixture()
                for manifest in values[:2]:manifest['problems']['p1']['materials']['editorial'][field]=[{'retained':'evidence'}]
                with self.assertRaisesRegex(ValueError,'evidence, assets or versions'):self.invoke(values)

    def test_catalog_revision_is_exactly_one_material(self):
        catalog={'data':{'contests':[{'id':'contest','title':'keep','materials':[]}],'problems':[]}};new=copy.deepcopy(catalog)
        material={'archiveId':'new','role':'editorial','url':'https://example.org/review.pdf'};metadata={'sha256':'a'*64}
        new['data']['contests'][0]['materials']=[material]
        selector={'p1':{'editorial':{'contest_id':'contest','url':material['url'],'source_sha256':metadata['sha256']}}}
        review={'contest_id':'contest','role':'editorial','url':material['url'],'source_sha256':metadata['sha256'],'covered_problem_ids':['p1']}
        args=(catalog,new,{}, {'new':metadata},{},selector,{'sources':[]},{'sources':[review]})
        input_revisions(*args,contest_id='contest',material=material,metadata=metadata,ids={'p1'})
        new['data']['contests'][0]['title']='unrelated edit'
        with self.assertRaisesRegex(ValueError,'Catalog revision'):input_revisions(*args,contest_id='contest',material=material,metadata=metadata,ids={'p1'})

    def test_completed_global_report_cannot_hide_unrelated_changes(self):
        old={'counts':{'old':1},'pdf_slots':10,'unique_pdf_files':10,'unique_markdown_images':2,
             'reviewed_pdf_transcriptions':3,'source_coverage_reviews':1,'contests':2,'problems':4,'compiled_packets':1,'pdf_diagnostics':[]}
        plan={'counts':{'new':2},'pdf_slots':13,'unique_pdf_files':13,'unique_markdown_images':4,'reviewed_targets':[{},{}]}
        fresh={**old,**{k:plan[k] for k in ('counts','pdf_slots','unique_pdf_files','unique_markdown_images')},
               'reviewed_pdf_transcriptions':5,'source_coverage_reviews':2}
        self.assertEqual(validate_report(plan,old,fresh)['status'],'passed')
        for key in ('contests','problems','compiled_packets'):
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'unrelated global verification'):
                validate_report(plan,old,{**fresh,key:fresh[key]+1})
        with self.assertRaisesRegex(ValueError,'exact source-addition outcomes'):
            validate_report(plan,old,{**fresh,'reviewed_pdf_transcriptions':6})

    def test_new_warning_requires_separate_origin_review(self):
        old={'reviewed_pdf_transcriptions':0,'source_coverage_reviews':0,'pdf_diagnostics':[]}
        plan={'counts':{},'pdf_slots':3,'unique_pdf_files':3,'unique_markdown_images':0,'reviewed_targets':[{}]}
        fresh={**plan,'reviewed_pdf_transcriptions':1,'source_coverage_reviews':1,'pdf_diagnostics':[{'path':'new.pdf','messages':['unexpected warning']}]}
        fresh.pop('reviewed_targets')
        with self.assertRaisesRegex(ValueError,'diagnostic identity changed'):validate_report(plan,old,fresh)

if __name__=='__main__':unittest.main()
