"""Protect global scope, source versions, and readiness when recovering PDF batches."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from corpus.batches.problem_corpus_merge import (
    compare_diagnostics, merge_pdf_recovery, recover_interrupted_check,
    reviewed_test_revisions, run, runtime, save, validate_selector_delta,
)
from corpus.problem_corpus_pipeline import sha, single_writer


def fixture():
    source = {'url':'https://example.org/book.pdf','contest_id':'contest','source_sha256':'a'*64}
    statement = {'pdf':{'sha256':'b'*64,'path':'statement.pdf'},'markdown_status':'ready','assets':[]}
    editorial = {'pdf':None,'markdown_status':'pending','assets':[], 'direct_sources':[{'url':'https://example.org/alternate'}],
                 'shared_candidates':[source],'excluded_sources':[]}
    old = {'problems':{'p':{'title':'Task','memberships':[{'contest_id':'contest'}],
                            'materials':{'statement':statement,'editorial':editorial}}},
           'contests':{'contest':{'title':'Contest','problems':[{'index':'A','problemId':'p'}],
                                'materials':{'statement':copy.deepcopy(statement),
                                             'editorial':{'pdf':{'sha256':'a'*64,'path':'book.pdf'},
                                                          'sources':[source],'source_coverage_reviews':[]}}}}}
    pilot = copy.deepcopy(old)
    pilot['problems']['p']['materials']['editorial'].update(
        pdf={'kind':'excerpt','sha256':'c'*64,'path':'editorial.pdf','source':source},markdown_status='partial')
    pilot['contests']['contest']['materials']['editorial'].update(order_status='verified',coverage_status='verified')
    return old, pilot


class MergeTests(unittest.TestCase):
    def test_recovery_preserves_other_role_and_alternate_source(self):
        old, pilot = fixture()
        result = merge_pdf_recovery(old,pilot,'editorial')
        self.assertEqual(result['counts']['problem_editorial_pdf'],1)
        self.assertEqual(result['counts']['markdown_editorial_partial'],1)
        self.assertEqual(result['problems']['p']['materials']['statement'],old['problems']['p']['materials']['statement'])
        self.assertEqual(result['problems']['p']['materials']['editorial']['direct_sources'],old['problems']['p']['materials']['editorial']['direct_sources'])
        self.assertIsNone(old['problems']['p']['materials']['editorial']['pdf'])

    def test_recovery_cannot_approve_unreviewed_markdown(self):
        old,pilot=fixture();pilot['problems']['p']['materials']['editorial']['markdown_status']='ready'
        with self.assertRaisesRegex(ValueError,'pending to excerpt/partial'):
            merge_pdf_recovery(old,pilot,'editorial')

    def test_unrelated_statement_or_original_book_changes_are_rejected(self):
        old,pilot=fixture();pilot['problems']['p']['materials']['statement']['pdf']['sha256']='d'*64
        with self.assertRaisesRegex(ValueError,'unrelated role'):
            merge_pdf_recovery(old,pilot,'editorial')
        old,pilot=fixture();pilot['contests']['contest']['materials']['editorial']['pdf']['sha256']='e'*64
        with self.assertRaisesRegex(ValueError,'Original contest PDF'):
            merge_pdf_recovery(old,pilot,'editorial')

    def test_cross_contest_memberships_cannot_be_omitted(self):
        old,pilot=fixture();old['problems']['p']['memberships'].append({'contest_id':'other'})
        with self.assertRaisesRegex(ValueError,'another contest membership'):
            merge_pdf_recovery(old,pilot,'editorial')

    def test_source_registry_revision_is_exactly_scoped(self):
        before={'p':{'statement':{'url':'keep'}},'unrelated':{'editorial':{'url':'original'}}}
        after=copy.deepcopy(before);after['p']['editorial']={'url':'new'}
        validate_selector_delta(before,after,{'p'},'editorial')
        after['unrelated']['editorial']['url']='changed'
        with self.assertRaisesRegex(ValueError,'exact target problem set'):
            validate_selector_delta(before,after,{'p'},'editorial')

    def test_new_diagnostic_text_requires_explicit_investigation(self):
        a={'pdf_diagnostics':[{'id':'p','sha256':'a'*64,'messages':['old warning']}]}
        b=copy.deepcopy(a);b['pdf_diagnostics'][0]['messages']=['old warning','old warning','... repeated 2 times...']
        self.assertEqual(compare_diagnostics(a,b)['status'],'passed')
        b['pdf_diagnostics'][0]['messages'].append('new warning')
        with self.assertRaisesRegex(ValueError,'text changed'):
            compare_diagnostics(a,b)

    def recovery_fixture(self, root):
        corpus=root/'corpus';work=corpus/'inputs/batch'
        save(corpus/'manifest.json',{'export':'saved'})
        save(work/'plan.json',{'corpus':str(corpus),'expected_manifest_sha256':sha(corpus/'manifest.json')})
        save(runtime(work)/'check-process.json',{'pid':123,'parent_pid':456,'status':'running'})
        save(runtime(work)/'state.json',{'status':'running'})
        (runtime(work)/'check.log').write_text('partial diagnostics retained')
        (work/'global-verification.json').touch()
        return corpus,work

    def test_dead_check_recovery_retains_records_and_does_not_repeat_export(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            corpus,work=self.recovery_fixture(Path(temporary))
            save(work/'export-completed.json',{'manifest_sha256':sha(corpus/'manifest.json')})
            export=(work/'export-completed.json').read_bytes()
            with patch('corpus.batches.problem_corpus_merge.process_alive',return_value=False):
                retained=recover_interrupted_check(work)
            self.assertEqual((retained/'check.log').read_text(),'partial diagnostics retained')
            self.assertTrue((retained/'check-process.json').exists())
            self.assertFalse((runtime(work)/'check-process.json').exists())
            self.assertFalse((work/'global-verification.json').exists())
            self.assertEqual((work/'export-completed.json').read_bytes(),export)

    def test_live_check_or_parent_cannot_be_recovered(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            _,work=self.recovery_fixture(Path(temporary))
            for alive in (123,456):
                with patch('corpus.batches.problem_corpus_merge.process_alive',side_effect=lambda pid:pid==alive):
                    with self.assertRaisesRegex(ValueError,'confirmed absent'):
                        recover_interrupted_check(work)
                self.assertTrue((runtime(work)/'check-process.json').exists())

    def test_nonempty_or_completed_check_cannot_be_discarded_by_recovery(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            _,work=self.recovery_fixture(Path(temporary))
            with patch('corpus.batches.problem_corpus_merge.process_alive',return_value=False):
                (work/'global-verification.json').write_text('{"complete":true}')
                with self.assertRaisesRegex(ValueError,'nonempty report'):
                    recover_interrupted_check(work)
                (work/'global-verification.json').write_text('')
                save(work/'check-completed.json',{'successful':True})
                with self.assertRaisesRegex(ValueError,'completed check'):
                    recover_interrupted_check(work)

    def test_corpus_lock_excludes_other_batches_without_overwriting_owner_state(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            corpus,work=self.recovery_fixture(Path(temporary))
            other=corpus/'inputs/other';save(other/'plan.json',{'corpus':str(corpus)})
            owner=(runtime(work)/'state.json').read_bytes()
            with single_writer(corpus):
                for target in (work,other):
                    with self.assertRaisesRegex(ValueError,'Another pipeline'):
                        run(target)
            self.assertEqual((runtime(work)/'state.json').read_bytes(),owner)
            self.assertFalse((runtime(other)/'state.json').exists())

    def test_unrelated_test_revision_requires_both_retained_versions_and_exact_pin(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root=Path(temporary);work=root/'evidence';name='tests/test_changed.py'
            save(root/name,{'new':'test'});save(work/'before.py',{'old':'test'})
            (work/'after.py').write_bytes((root/name).read_bytes())
            row={'path':name,'before_sha256':sha(work/'before.py'),'after_sha256':sha(root/name),
                 'previous_bytes':'before.py','current_bytes':'after.py','reason':'Unrelated catalog tests updated.'}
            save(work/'reviewed-test-input-revisions.json',{'revisions':[row]})
            with patch('corpus.batches.problem_corpus_merge.ROOT',root):
                self.assertEqual(set(reviewed_test_revisions(work,{name:row['before_sha256']})),{name})
                with self.assertRaisesRegex(ValueError,'previous input pin'):
                    reviewed_test_revisions(work,{name:'0'*64})
                (work/'before.py').write_text('changed')
                with self.assertRaisesRegex(ValueError,'Both test byte versions'):
                    reviewed_test_revisions(work,{name:row['before_sha256']})

    def test_non_test_input_cannot_use_unrelated_test_revision(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            work=Path(temporary)
            for name in ['raw/audit/problem-corpus-sources.json','../tests/test_escape.py','']:
                row={'path':name,'reason':'Not an allowed test-only revision.'}
                save(work/'reviewed-test-input-revisions.json',{'revisions':[row]})
                with self.assertRaisesRegex(ValueError,'reviewed Python test'):
                    reviewed_test_revisions(work,{})


if __name__=='__main__':unittest.main()
