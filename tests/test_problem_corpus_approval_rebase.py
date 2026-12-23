import copy
import unittest
from scripts.problem_corpus_approval_rebase import unchanged_scope

class ApprovalRebaseTests(unittest.TestCase):
    def fixture(self):
        scope={'problems':{'a':{'memberships':[{'contest_id':'contest'}],'materials':{'statement':{'sha256':'native-original'}}}},
               'contests':{'contest':{'problems':[{'problemId':'a'}]}},'source_coverage_reviews':[{'source':'pinned'}]}
        return copy.deepcopy(scope),scope

    def test_unchanged_complete_scope_can_be_reused_with_unrelated_global_additions(self):
        global_manifest,scope=self.fixture();global_manifest['problems']['unrelated']={'memberships':[]}
        self.assertEqual(unchanged_scope(global_manifest,scope)['new_source_or_render_approvals_granted'],0)

    def test_changed_PDF_membership_or_coverage_cannot_be_rebased(self):
        for field in ('PDF','membership','coverage'):
            with self.subTest(field=field):
                global_manifest,scope=self.fixture()
                if field=='PDF':global_manifest['problems']['a']['materials']['statement']['sha256']='changed'
                elif field=='membership':global_manifest['problems']['a']['memberships'].append({'contest_id':'elsewhere'})
                else:global_manifest['source_coverage_reviews']=[]
                with self.assertRaises(ValueError):unchanged_scope(global_manifest,scope)

if __name__=='__main__':unittest.main()
