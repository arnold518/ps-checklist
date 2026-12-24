"""Larger publications must retain independent scope ownership and native sources."""
import copy
import unittest
from corpus.batches.problem_corpus_batch_plan import combine_scopes
from tests.corpus.test_problem_corpus_integrate import combined_fixture


def batch_fixture():
    base,_,before,after,targets=combined_fixture()
    scopes=[{'before':before,'after':after,'targets':[{'problem_id':p,'role':r} for p,r in targets]}]
    old=copy.deepcopy(before);new=copy.deepcopy(after)
    for obj in (old,new):
        p=obj['problems'].pop('r');p['memberships']=[{'contest_id':'second'}]
        p['materials']['editorial']['shared_candidates'][0]['contest_id']='second'
        obj['problems']['s']=p
        c=obj['contests'].pop('review-contest');c['problems']=[{'index':'A','problemId':'s'}]
        obj['contests']['second']=c
    base['problems'].update(copy.deepcopy(old['problems']))
    base['contests'].update(copy.deepcopy(old['contests']))
    scopes.append({'before':old,'after':new,'targets':[{'problem_id':'s','role':'editorial'}]})
    return base,scopes


class PublicationBatchTests(unittest.TestCase):
    def test_independent_scopes_combine_and_preserve_every_other_role_and_pdf(self):
        base,scopes=batch_fixture();result=combine_scopes(base,scopes)
        for pid in ('r','s'):
            self.assertEqual(result['problems'][pid]['materials']['editorial']['markdown_status'],'ready')
            self.assertEqual(result['problems'][pid]['materials']['statement'],base['problems'][pid]['materials']['statement'])
            self.assertEqual(result['problems'][pid]['materials']['editorial']['pdf'],base['problems'][pid]['materials']['editorial']['pdf'])
        self.assertEqual(result['problems']['p'],base['problems']['p'])
        self.assertEqual(result['contests'],base['contests'])

    def test_overlap_is_rejected_even_when_approvals_are_identical(self):
        base,scopes=batch_fixture()
        with self.assertRaisesRegex(ValueError,'disjoint'):
            combine_scopes(base,[scopes[0],scopes[0]])

    def test_stale_scope_and_source_changes_are_rejected(self):
        for mutation in ('baseline','pdf','unrelated-role'):
            with self.subTest(mutation=mutation):
                base,scopes=batch_fixture();p=scopes[1]['after']['problems']['s']
                if mutation=='baseline':base['problems']['s']['title']='Changed title'
                elif mutation=='pdf':p['materials']['editorial']['pdf']['sha256']='f'*64
                else:p['materials']['statement']['markdown_status']='missing'
                with self.assertRaises(ValueError):combine_scopes(base,scopes)

    def test_batch_budget_is_enforced_across_scopes(self):
        base,scopes=batch_fixture()
        with self.assertRaisesRegex(ValueError,'budget'):combine_scopes(base,scopes,max_roles=1)


if __name__=='__main__':unittest.main()
