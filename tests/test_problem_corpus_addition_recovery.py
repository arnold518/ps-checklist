"""A completed check permits exactly one proved contest histogram transition."""
import copy,unittest
from scripts.problem_corpus_addition_recovery import reviewed_report

def fixture():
    material={'pdf':None,'order_status':'missing','coverage_status':'missing'}
    before={'contests':{'c':{'problems':['p'],'title':'keep','materials':{'statement':copy.deepcopy(material),'editorial':copy.deepcopy(material)}}}}
    after=copy.deepcopy(before);after['contests']['c']['materials']['editorial'].update(pdf={'kind':'archived','sha256':'new'},order_status='verified',coverage_status='verified')
    old={'counts':{},'pdf_slots':1,'unique_pdf_files':1,'unique_markdown_images':0,'reviewed_pdf_transcriptions':0,'source_coverage_reviews':0,'pdf_diagnostics':[],
         'contest_pdf_order':{'verified':0,'unverified':0,'missing':2},'contest_pdf_coverage':{'verified':0,'unverified':0,'missing':2},'problems':1}
    plan={'contest_id':'c','archive_installs':['new'],'counts':{},'pdf_slots':2,'unique_pdf_files':2,'unique_markdown_images':0,'reviewed_targets':[{}]}
    fresh={**copy.deepcopy(old),'pdf_slots':2,'unique_pdf_files':2,'reviewed_pdf_transcriptions':1,'source_coverage_reviews':1,
           'contest_pdf_order':{'verified':1,'unverified':0,'missing':1},'contest_pdf_coverage':{'verified':1,'unverified':0,'missing':1}}
    return plan,old,fresh,before,after

class AdditionRecoveryTests(unittest.TestCase):
    def test_exact_transition_passes_without_modifying_reports(self):
        values=fixture();saved=copy.deepcopy(values)
        self.assertEqual(reviewed_report(*values)['status'],'passed');self.assertEqual(values,saved)

    def test_unexpected_histograms_on_either_side_reject(self):
        for side in (1,2):
            values=list(fixture());values[side]['contest_pdf_order']['verified']+=1
            with self.subTest(side=side),self.assertRaisesRegex(ValueError,'exact manifest transition'):reviewed_report(*values)

    def test_changed_identity_or_old_source_is_rejected(self):
        for field in ('title','pdf','status','archive'):
            values=list(fixture());new=values[4]['contests']['c']
            if field=='title':new['title']='changed'
            elif field=='pdf':values[3]['contests']['c']['materials']['editorial']['pdf']={'sha256':'old'}
            elif field=='archive':new['materials']['editorial']['pdf']['sha256']='other'
            else:new['materials']['editorial']['coverage_status']='unverified'
            with self.subTest(field=field),self.assertRaises(ValueError):reviewed_report(*values)

    def test_unrelated_verification_count_and_diagnostic_still_reject(self):
        for field in ('problems','pdf_diagnostics'):
            values=list(fixture());values[2][field]=2 if field=='problems' else [{'path':'new','messages':['unexpected']}]
            with self.subTest(field=field),self.assertRaises(ValueError):reviewed_report(*values)

    def test_unrelated_contest_material_change_rejects(self):
        values=list(fixture())
        values[4]['contests']['c']['materials']['statement']['coverage_status']='verified'
        with self.assertRaisesRegex(ValueError,'statement materials changed'):reviewed_report(*values)

if __name__=='__main__':unittest.main()
