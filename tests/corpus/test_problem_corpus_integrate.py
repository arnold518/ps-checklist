"""Protect scope ownership and native sources when combining different corpus stages."""
import copy
from pathlib import Path
import tempfile
import unittest

import fitz

from corpus.export_problem_corpus import read_json
from corpus.batches.problem_corpus_checkpoint import worklists
from corpus.batches.problem_corpus_integrate import compose
from corpus.batches.problem_corpus_merge import counts
from corpus.batches.problem_corpus_review_scope import preserve_reviewed_figures
from tests.corpus.test_problem_corpus_merge import fixture


def combined_fixture():
    base,pdf=fixture()
    for manifest in (base,pdf):
        manifest['problems']['p']['materials']['statement']['pdf']['kind']='archived'
    reviewed=copy.deepcopy(base['problems']['p'])
    reviewed['title']='Reviewed task'
    reviewed['memberships']=[{'contest_id':'review-contest'}]
    reviewed['materials']['editorial'].update(
        pdf={'kind':'archived','sha256':'d'*64,'path':'reviewed-native.pdf'},
        markdown_status='partial')
    reviewed['materials']['editorial']['shared_candidates'][0]['contest_id']='review-contest'
    contest=copy.deepcopy(base['contests']['contest'])
    contest['title']='Reviewed contest'
    contest['problems']=[{'index':'A','problemId':'r'}]
    base['problems']['r']=copy.deepcopy(reviewed);base['contests']['review-contest']=copy.deepcopy(contest)
    before={'problems':{'r':reviewed},'contests':{'review-contest':contest}}
    after=copy.deepcopy(before)
    after['problems']['r']['materials']['editorial'].update(markdown_status='ready',
        markdown_sources=[{'method':'manual','transcription_review':{'sha256':'e'*64}}])
    return base,pdf,before,after,{('r','editorial')}


class CombinedIntegrationTests(unittest.TestCase):
    def test_markdown_only_scope_needs_no_native_recovery_component(self):
        base,pdf,before,after,targets=combined_fixture()
        result=compose(base,None,before,after,targets)
        self.assertEqual(result['problems']['r']['materials']['editorial']['markdown_status'],'ready')
        self.assertEqual(result['problems']['p'],base['problems']['p'])
        self.assertEqual(result['contests'],base['contests'])
        self.assertEqual(result['problems']['r']['materials']['editorial']['pdf'],
                         base['problems']['r']['materials']['editorial']['pdf'])

    def test_markdown_only_scope_cannot_claim_native_dependency(self):
        base,pdf,before,after,targets=combined_fixture()
        with self.assertRaisesRegex(ValueError,'cannot claim'):
            compose(base,None,before,after,targets,review_after_native=True)

    def test_markdown_only_scope_cannot_change_a_native_pdf_or_source(self):
        for field,value in [('pdf',{'sha256':'f'*64}),('shared_candidates',[])]:
            base,pdf,before,after,targets=combined_fixture()
            after['problems']['r']['materials']['editorial'][field]=value
            with self.assertRaisesRegex(ValueError,'native sources'):
                compose(base,None,before,after,targets)

    def test_markdown_only_scope_still_requires_complete_memberships(self):
        base,pdf,before,after,targets=combined_fixture()
        before['contests']['review-contest']['problems'].append({'problemId':'missing','index':'B'})
        after['contests']=copy.deepcopy(before['contests'])
        base['contests']['review-contest']=copy.deepcopy(before['contests']['review-contest'])
        with self.assertRaisesRegex(ValueError,'complete memberships'):
            compose(base,None,before,after,targets)

    def test_markdown_only_scope_cannot_change_an_untargeted_role(self):
        base,pdf,before,after,targets=combined_fixture()
        after['problems']['r']['materials']['statement']['markdown_status']='missing'
        with self.assertRaisesRegex(ValueError,'unrelated role'):
            compose(base,None,before,after,targets)

    def test_source_figure_index_can_add_exactly_the_approved_assets(self):
        base,pdf,before,after,targets=combined_fixture()
        asset={'path':'../assets/native.svg','sha256':'a'*64}
        after['problems']['r']['materials']['editorial'].update(assets=[asset],source_figures=[asset])
        result=compose(base,pdf,before,after,targets)
        self.assertEqual(result['problems']['r']['materials']['editorial']['source_figures'],[asset])

    def test_source_figure_index_cannot_add_unapproved_metadata(self):
        base,pdf,before,after,targets=combined_fixture()
        after['problems']['r']['materials']['editorial'].update(assets=[],source_figures=[{'sha256':'a'*64}])
        with self.assertRaisesRegex(ValueError,'exactly match approved'):
            compose(base,pdf,before,after,targets)

    def test_approved_native_assets_cannot_lose_their_source_figure_index(self):
        base,pdf,before,after,targets=combined_fixture()
        after['problems']['r']['materials']['editorial']['assets']=[{'sha256':'a'*64}]
        with self.assertRaisesRegex(ValueError,'exactly match approved'):
            compose(base,pdf,before,after,targets)

    def test_retained_source_figures_cannot_disappear(self):
        base,pdf,before,after,targets=combined_fixture()
        figure={'path':'../assets/native.svg','sha256':'a'*64}
        for material in (base['problems']['r']['materials']['editorial'],before['problems']['r']['materials']['editorial']):
            material['source_figures']=[figure]
        after['problems']['r']['materials']['editorial']['assets']=[figure]
        with self.assertRaisesRegex(ValueError,'source figure was removed'):
            compose(base,pdf,before,after,targets)

    def test_exported_assets_must_match_the_review_bytes(self):
        with self.assertRaisesRegex(ValueError,'explicitly approved review'):
            preserve_reviewed_figures({'assets':[]},{'assets':[{'sha256':'a'*64}]},[])

    def dependent_fixture(self):
        base,pdf=fixture()
        before=copy.deepcopy(pdf);after=copy.deepcopy(before)
        after['problems']['p']['materials']['editorial'].update(
            markdown_status='ready',markdown_sources=[{'method':'manual'}])
        return base,pdf,before,after,{('p','editorial')}

    def test_native_recovery_then_review_of_the_same_problem_is_explicit(self):
        base,pdf,before,after,targets=self.dependent_fixture()
        result=compose(base,pdf,before,after,targets,review_after_native=True)
        self.assertEqual(result['counts']['problem_editorial_pdf'],1)
        self.assertEqual(result['counts']['markdown_editorial_ready'],1)
        self.assertEqual(result['counts'].get('markdown_editorial_partial',0),0)
        self.assertEqual(result['problems']['p'],after['problems']['p'])
        self.assertEqual(result['contests'],pdf['contests'])
        self.assertIsNone(base['problems']['p']['materials']['editorial']['pdf'])

    def test_dependent_review_must_bind_the_recovered_native_PDF(self):
        base,pdf,before,after,targets=self.dependent_fixture()
        before['problems']['p']['materials']['editorial']['pdf']['sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'baseline'):
            compose(base,pdf,before,after,targets,review_after_native=True)

    def test_dependent_review_cannot_change_the_recovered_native_PDF(self):
        base,pdf,before,after,targets=self.dependent_fixture()
        after['problems']['p']['materials']['editorial']['pdf']['sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'native sources'):
            compose(base,pdf,before,after,targets,review_after_native=True)

    def test_dependent_review_rejects_unrecovered_problem_and_other_role(self):
        base,pdf,before,after,targets=combined_fixture()
        with self.assertRaisesRegex(ValueError,'only recovered native roles'):
            compose(base,pdf,before,after,targets,review_after_native=True)
        base,pdf,before,after,_=self.dependent_fixture()
        with self.assertRaisesRegex(ValueError,'only recovered native roles'):
            compose(base,pdf,before,after,{('p','statement')},review_after_native=True)

    def test_one_combination_adds_only_one_PDF_and_one_ready_role(self):
        base,pdf,before,after,targets=combined_fixture()
        result=compose(base,pdf,before,after,targets)
        self.assertEqual(result['counts']['problem_editorial_pdf'],2)
        self.assertEqual(result['counts']['markdown_editorial_ready'],1)
        self.assertEqual(result['counts']['markdown_editorial_partial'],1)
        for pid in ('p','r'):
            self.assertEqual(result['problems'][pid]['materials']['statement'],
                             base['problems'][pid]['materials']['statement'])
        self.assertEqual(base['problems']['r']['materials']['editorial']['markdown_status'],'partial')

    def test_overlapping_scope_ownership_is_rejected(self):
        base,pdf,before,after,targets=combined_fixture()
        pdf['problems']['r']=copy.deepcopy(before['problems']['r'])
        with self.assertRaisesRegex(ValueError,'disjoint'):
            compose(base,pdf,before,after,targets)

    def test_reviewed_scope_cannot_replace_a_native_PDF_or_remove_sources(self):
        for field in ('pdf','direct_sources'):
            with self.subTest(field=field):
                base,pdf,before,after,targets=combined_fixture()
                row=after['problems']['r']['materials']['editorial']
                if field=='pdf':row['pdf']['sha256']='f'*64
                else:row['direct_sources']=[]
                with self.assertRaisesRegex(ValueError,'native sources'):
                    compose(base,pdf,before,after,targets)

    def test_reviewed_scope_cannot_change_an_unrelated_role(self):
        base,pdf,before,after,targets=combined_fixture()
        after['problems']['r']['materials']['statement']['markdown_status']='partial'
        with self.assertRaisesRegex(ValueError,'unrelated role'):
            compose(base,pdf,before,after,targets)

    def test_reviewed_scope_must_match_current_baseline(self):
        base,pdf,before,after,targets=combined_fixture()
        base['problems']['r']['title']='Updated elsewhere'
        with self.assertRaisesRegex(ValueError,'baseline'):
            compose(base,pdf,before,after,targets)

    def test_existing_native_artwork_is_retained(self):
        base,pdf,before,after,targets=combined_fixture()
        asset={'path':'../assets/native.svg','sha256':'e'*64}
        base['problems']['r']['materials']['editorial']['assets']=[asset]
        before['problems']['r']['materials']['editorial']['assets']=[asset]
        with self.assertRaisesRegex(ValueError,'retained assets'):
            compose(base,pdf,before,after,targets)

    def test_partial_or_already_ready_roles_cannot_be_counted_as_new_approval(self):
        for old_ready in (False,True):
            with self.subTest(old_ready=old_ready):
                base,pdf,before,after,targets=combined_fixture()
                if old_ready:
                    base['problems']['r']['materials']['editorial']['markdown_status']='ready'
                    before['problems']['r']['materials']['editorial']['markdown_status']='ready'
                else:
                    after['problems']['r']['materials']['editorial']['markdown_status']='partial'
                with self.assertRaisesRegex(ValueError,'approved role'):
                    compose(base,pdf,before,after,targets)

    def test_worklists_update_both_ready_role_queues_and_native_page_counts(self):
        base,pdf,before,after,targets=combined_fixture()
        for manifest in (base,before,after):
            statement=manifest['problems']['r']['materials']['statement']
            statement['markdown_status']='partial'
            statement['pdf']['path']='reviewed-statement.pdf'
        result=compose(base,pdf,before,after,targets)
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root=Path(temporary);corpus=root/'corpus';corpus.mkdir();work=corpus/'inputs/batch'
            for name,pages in [('editorial.pdf',2),('reviewed-statement.pdf',3)]:
                with fitz.open() as document:
                    for _ in range(pages):document.new_page()
                    document.save(corpus/name)
            queues,pending=worklists(work,corpus,result,'f'*64,corpus/'checkpoints/next')
            self.assertEqual(queues,{'statement':1,'editorial':1})
            self.assertEqual(pending,0)
            for role,pid,pages in [('statement','r',3),('editorial','p',2)]:
                queue=read_json(work/('next-'+role+'-queue.json'))
                self.assertEqual([r['problem_id'] for r in queue['candidates']],[pid])
                self.assertEqual(queue['candidate_'+role+'_pdf_pages'],pages)

    def test_pending_booklet_candidates_do_not_erase_individual_PDF_gaps(self):
        baseline,_=fixture()
        baseline['counts']=counts(baseline)
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            corpus=Path(temporary);work=corpus/'inputs/batch'
            _,pending=worklists(work,corpus,baseline,'f'*64,corpus/'checkpoints/next')
            inventory=read_json(work/'local-pending-editorial-candidate-inventory.json')
            gaps=read_json(work/'remaining-pdf-gaps.json')['roles']['editorial']
            self.assertEqual(pending,1)
            self.assertEqual(inventory['retained_contest_source_pairs'],1)
            self.assertEqual(gaps['problem_pdf_missing'],1)
            self.assertEqual(gaps['contest_pdf_missing'],0)
            self.assertTrue(inventory['source_candidates_do_not_establish_problem_coverage_or_complete_editorials'])


if __name__=='__main__':unittest.main()
