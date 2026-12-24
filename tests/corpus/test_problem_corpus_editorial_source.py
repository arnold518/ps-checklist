"""A new publication and its checked editorials preserve every existing role."""
import copy
import unittest

from corpus.batches.problem_corpus_editorial_source import (
    compose_publication, compose_source, contest_status_counts, validate_report,
)
from tests.corpus.test_problem_corpus_source_addition import fixture as prior_fixture


def fixture():
    baseline,before,native,proof,_=prior_fixture()
    for pid in baseline['problems']:
        statement=copy.deepcopy(native['problems'][pid]['materials']['statement'])
        baseline['problems'][pid]['materials']['statement']=copy.deepcopy(statement)
        before['problems'][pid]['materials']['statement']=copy.deepcopy(statement)
    reviewed_before=copy.deepcopy(native);reviewed_after=copy.deepcopy(native)
    for problem in reviewed_after['problems'].values():
        editorial=problem['materials']['editorial']
        editorial.update(markdown_status='ready',preferred_source={**editorial['preferred_source'],'method':'manual'},
                         markdown_sources=[{'method':'manual'}],source_figures=[])
    return baseline,before,native,proof,reviewed_before,reviewed_after


class EditorialSourceTests(unittest.TestCase):
    def invoke(self,values,targets=None):
        baseline,before,native,proof,reviewed_before,reviewed_after=values
        targets=targets if targets is not None else {(pid,'editorial') for pid in before['problems']}
        return compose_publication(baseline,before,native,'contest',proof,reviewed_before,reviewed_after,targets)

    def test_native_and_markdown_phases_compose_without_statement_changes(self):
        values=fixture();saved=copy.deepcopy(values);result=self.invoke(values)
        self.assertEqual(result['counts']['markdown_statement_ready'],2)
        self.assertEqual(result['counts']['markdown_editorial_ready'],2)
        self.assertEqual(result['counts']['problem_editorial_pdf'],2)
        self.assertEqual(values,saved)
        for pid in result['problems']:
            self.assertEqual(result['problems'][pid]['materials']['statement'],values[0]['problems'][pid]['materials']['statement'])
        partial=compose_source(values[0],values[1],values[2],'contest',values[3])
        self.assertEqual(partial['counts']['markdown_editorial_partial'],2)

    def test_statement_metadata_or_membership_change_rejected(self):
        for field in ('statement','identity','membership'):
            values=fixture()
            if field=='statement':values[2]['problems']['p1']['materials']['statement']['preferred_source']={'changed':True}
            elif field=='identity':values[2]['problems']['p1']['title']='changed'
            else:
                for manifest in values[:3]:manifest['problems']['p1']['memberships'].append({'contest_id':'other'})
            with self.subTest(field=field),self.assertRaises(ValueError):self.invoke(values)

    def test_cover_order_and_complete_distinct_native_slides_required(self):
        for field in ('cover','order','duplicate-slide','lost-proof'):
            values=fixture()
            if field=='cover':values[3]['records'][0]['source']['locator']['context_pages']=[]
            elif field=='order':values[2]['contests']['contest']['materials']['editorial']['original_order']['members'].reverse()
            elif field=='duplicate-slide':values[3]['records'][1]['source']['locator']['pages']=[2,2]
            else:values[3]['records'].pop()
            with self.subTest(field=field),self.assertRaises(ValueError):self.invoke(values)

    def test_native_phase_cannot_grant_unreviewed_readiness(self):
        values=fixture();values[2]['problems']['p1']['materials']['editorial']['markdown_status']='ready'
        with self.assertRaisesRegex(ValueError,'partial excerpts'):self.invoke(values)

    def test_editorials_need_the_exact_checked_native_baseline(self):
        for field in ('pdf','contest','target','body-status'):
            values=fixture();targets=None
            if field=='pdf':values[4]['problems']['p1']['materials']['editorial']['pdf']['sha256']='other'
            elif field=='contest':values[4]['contests']['contest']['title']='other'
            elif field=='target':targets={('p1','editorial')}
            else:values[5]['problems']['p1']['materials']['editorial']['markdown_status']='partial'
            with self.subTest(field=field),self.assertRaises(ValueError):self.invoke(values,targets)

    def test_approved_phase_cannot_replace_pdf_or_drop_source_inventory(self):
        for field in ('pdf','shared_candidates','direct_sources','retained_versions'):
            values=fixture();editorial=values[5]['problems']['p1']['materials']['editorial']
            if field=='pdf':editorial['pdf']['sha256']='replacement'
            elif field=='shared_candidates':editorial[field]=[]
            else:
                for manifest in values[:2]:manifest['problems']['p1']['materials']['editorial'][field]=[{'retained':'source'}]
            with self.subTest(field=field),self.assertRaises(ValueError):self.invoke(values)

    def test_histograms_cover_both_roles_and_reject_unknown_states(self):
        manifest={'contests':{'c':{'materials':{'statement':{'order_status':'verified'},'editorial':{'order_status':'missing'}}}}}
        self.assertEqual(contest_status_counts(manifest,'order_status'),{'verified':1,'unverified':0,'missing':1})
        manifest['contests']['c']['materials']['editorial']['order_status']='unknown'
        with self.assertRaisesRegex(ValueError,'Unknown'):contest_status_counts(manifest,'order_status')

    def test_full_report_allows_only_exact_new_publication_counters(self):
        old={'counts':{},'pdf_slots':10,'unique_pdf_files':10,'unique_markdown_images':1,'reviewed_pdf_transcriptions':4,
             'source_coverage_reviews':2,'contest_pdf_order':{'verified':3,'missing':1,'unverified':0},
             'contest_pdf_coverage':{'verified':3,'missing':1,'unverified':0},'problems':5,'pdf_diagnostics':[]}
        fresh={**copy.deepcopy(old),'counts':{'new':2},'pdf_slots':13,'unique_pdf_files':13,
               'reviewed_pdf_transcriptions':6,'source_coverage_reviews':3,
               'contest_pdf_order':{'verified':4,'missing':0,'unverified':0},
               'contest_pdf_coverage':{'verified':4,'missing':0,'unverified':0}}
        plan={key:fresh[key] for key in ('counts','pdf_slots','unique_pdf_files','unique_markdown_images','contest_pdf_order','contest_pdf_coverage')}
        plan.update(reviewed_targets=[{},{}],fresh_report_keys=sorted(fresh))
        self.assertEqual(validate_report(plan,old,fresh)['status'],'passed')
        for field in ('problems','source_coverage_reviews','contest_pdf_order','pdf_diagnostics','missing-field'):
            changed=copy.deepcopy(fresh)
            if field=='pdf_diagnostics':changed[field]=[{'path':'new','messages':['unexpected']}]
            elif field=='contest_pdf_order':changed[field]['verified']+=1
            elif field=='missing-field':changed.pop('problems')
            else:changed[field]+=1
            with self.subTest(field=field),self.assertRaises(ValueError):validate_report(plan,old,changed)


if __name__=='__main__':unittest.main()
