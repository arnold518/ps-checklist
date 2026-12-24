"""Protect canonical bytes, completed work reuse and editorial checkpoint counts."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import unittest

from corpus.batches import problem_corpus_editorial_publication as publication
from corpus.export_problem_corpus import read_json,write_file
from corpus.problem_corpus_pipeline import save,sha


def canonical(statement='keep  exact\n\n',editorial='approved\n',title='# title\n',extra=None):
    metadata={'problem_id':'p','statement':{'status':'ready'},'editorial':{'status':'ready'},'language':'en',**(extra or {})}
    return '---\n'+json.dumps(metadata)+'\n---\n'+title+'\n## Statement\n'+statement+'\n## Editorial\n'+editorial


class EditorialPublicationTests(unittest.TestCase):
    def test_statement_and_root_bytes_survive_exact_approved_editorial(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);corpus=base/'corpus';pilot=base/'pilot'
            write_file(corpus/'problems/p.md',canonical(editorial='').encode())
            write_file(pilot/'problems/p.md',canonical().encode())
            publication.preserve_statement_bytes(corpus,pilot,'p','approved\n')
            for value in (canonical(statement='keep exact\n\n'),canonical(title='# changed\n'),canonical(extra={'language':'other'}),canonical(editorial='rewritten\n')):
                write_file(pilot/'problems/p.md',value.encode())
                with self.subTest(value=value),self.assertRaises(ValueError):
                    publication.preserve_statement_bytes(corpus,pilot,'p','approved\n')

    def test_scope_completion_binds_report_and_manifest(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp);save(path/'manifest.json',{'counts':{'ready':1}});save(path/'verification.json',{'counts':{'ready':1}})
            save(path/'export-completed.json',{'manifest_sha256':sha(path/'manifest.json')})
            save(path/'check-completed.json',{'report_sha256':sha(path/'verification.json')})
            self.assertEqual(publication.checked_scope(path)[0]['counts'],{'ready':1})
            save(path/'verification.json',{'counts':{'ready':2}})
            with self.assertRaisesRegex(ValueError,'completed export/check'):publication.checked_scope(path)

    def resume_fixture(self,base):
        corpus=base/'corpus';work=corpus/'inputs/work';previous=corpus/'checkpoints/before'
        save(corpus/'manifest.json',{'checked':'manifest'})
        write_file(corpus/'problems/p.md',canonical().encode());write_file(work/'expected-markdown/p.md',canonical().encode())
        save(work/'baseline-markdown-sha256.json',{'p.md':'old'})
        plan={'corpus':str(corpus),'previous_checkpoint':str(previous),'checkpoint_name':'after',
              'expected_manifest_sha256':sha(corpus/'manifest.json'),'target_ids':['p'],'script_sha256':{},
              'input_revisions':{},'source_installs':{}}
        save(work/'plan.json',plan);save(work/'installed.json',{})
        save(work/'export-completed.json',{'manifest_sha256':sha(corpus/'manifest.json')})
        save(work/'global-verification.json',{'checked':'report'})
        save(work/'check-completed.json',{'manifest_sha256':sha(corpus/'manifest.json'),'report_sha256':sha(work/'global-verification.json')})
        save(previous/'verification.json',{'checked':'previous'})
        return corpus,work,plan

    def test_completed_export_and_check_are_reused_without_child_replay(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);corpus,work,_=self.resume_fixture(base)
            with patch.object(publication,'global_writer',return_value=nullcontext()),patch.object(publication,'child') as child, \
                    patch.object(publication,'validate_report',return_value={'status':'passed'}) as validate, \
                    patch.object(publication,'freeze',return_value=corpus/'checkpoints/after') as freeze:
                publication.run(work)
            child.assert_not_called();validate.assert_called_once();freeze.assert_called_once()

    def test_bad_completed_report_or_canonical_body_stops_before_freeze(self):
        for kind in ('report','body'):
            with self.subTest(kind=kind),TemporaryDirectory() as tmp:
                base=Path(tmp);_,work,_=self.resume_fixture(base)
                if kind=='report':save(work/'global-verification.json',{'changed':'report'})
                else:write_file(work/'expected-markdown/p.md',b'changed')
                with patch.object(publication,'global_writer',return_value=nullcontext()),patch.object(publication,'child') as child, \
                        patch.object(publication,'freeze') as freeze,self.assertRaises(ValueError):
                    publication.run(work)
                child.assert_not_called();freeze.assert_not_called()

    def test_installed_input_drift_is_not_hidden_by_completed_receipts(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);_,work,plan=self.resume_fixture(base)
            write_file(base/'source.json',b'changed');plan['source_installs']={'source.json':'expected'};save(work/'plan.json',plan)
            with patch.object(publication,'ROOT',base),patch.object(publication,'global_writer',return_value=nullcontext()), \
                    patch.object(publication,'child') as child,self.assertRaisesRegex(ValueError,'installed source input'):
                publication.run(work)
            child.assert_not_called()

    def test_freeze_keeps_editorial_counts_and_all_declared_input_pins(self):
        with TemporaryDirectory() as tmp:
            base=Path(tmp);corpus=base/'corpus';work=corpus/'inputs/work';previous=corpus/'checkpoints/before'
            manifest={'counts':{'markdown_statement_ready':1,'markdown_editorial_ready':1},'problems':{
                'p':{'materials':{role:{'markdown_status':'ready'} for role in ('statement','editorial')}}}}
            save(corpus/'manifest.json',manifest);write_file(corpus/'problems/p.md',canonical().encode())
            write_file(base/'catalog.json',b'before');old_hash=sha(base/'catalog.json');write_file(base/'catalog.json',b'after')
            write_file(base/'editorial.md',b'approved');write_file(base/'owned.py',b'implementation')
            save(previous/'review-input-sha256.json',{'catalog.json':old_hash})
            save(previous/'verification.json',{'reused_pdf_content_verification':{},'native_source_addition_evidence':{'previous':'retained'}})
            save(work/'scoped-evidence/native/native-PDF-proof.json',{'comparisons':2});save(work/'Markdown-approval.json',{'records':[]})
            save(work/'plan.json',{'retained':'prepared'});write_file(work/'expected-manifest.json.gz',b'bound-manifest')
            plan={'corpus':str(corpus),'previous_checkpoint':str(previous),'checkpoint_name':'after',
                  'expected_manifest_sha256':sha(corpus/'manifest.json'),'mode':'editorial-publication',
                  'input_revisions':{'catalog.json':{'before_sha256':old_hash,'after_sha256':sha(base/'catalog.json')}},
                  'source_installs':{'editorial.md':sha(base/'editorial.md')},'script_sha256':{'owned.py':sha(base/'owned.py')},
                  'target_ids':['p'],'new_problem_PDFs':1,'new_ready_statement_sections':0,'new_ready_editorial_sections':1}
            with patch.object(publication,'ROOT',base),patch.object(publication,'worklists',return_value=({'statement':0,'editorial':0},0)):
                checkpoint=publication.freeze(work,plan,{'counts':manifest['counts']})
            summary=read_json(checkpoint/'batch-summary.json');pins=read_json(checkpoint/'review-input-sha256.json')
            self.assertEqual((summary['new_ready_statement_sections'],summary['new_ready_editorial_sections']),(0,1))
            for name in ('catalog.json','editorial.md','owned.py'):self.assertEqual(pins[name],sha(base/name))
            self.assertEqual(read_json(checkpoint/'verification.json')['native_source_addition_evidence'],{'previous':'retained'})
            self.assertEqual((corpus/'verification-current.json').read_bytes(),(checkpoint/'verification.json').read_bytes())


if __name__=='__main__':unittest.main()
