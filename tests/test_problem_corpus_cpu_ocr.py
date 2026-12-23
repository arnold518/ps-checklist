"""Shared PDF conversion caches must not borrow another problem's identity."""
from pathlib import Path
import tempfile
import unittest

from scripts.export_problem_corpus import read_json,write_file
from scripts.problem_corpus_pipeline import save,sha
from scripts.problem_corpus_cpu_ocr import cached_result


def cached_fixture(root):
    folder=root/'cache/shared';body=folder/'converted/A/A.md';write_file(body,b'Partial OCR draft.\n')
    profile={'mode':'fast','external_LLM_correction':False};source={'index':'B','problem_id':'second','pdf_sha256':'a'*64}
    save(folder/'complete.json',{'source_pdf_sha256':'a'*64,'profile':profile,'status':'partial','API_calls':0,
        'gold_passed_to_converter':False,'readiness_requires_separate_fidelity_validation':True,
        'artifact_root':'cache/shared','output_sha256':{'converted/A/A.md':sha(body)},'markdown_path':'converted/A/A.md',
        'index':'A','problem_id':'first'})
    return folder,source,profile


class CPUCacheIdentityTests(unittest.TestCase):
    def test_same_pdf_bytes_reuse_conversion_but_bind_the_current_problem(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);folder,source,profile=cached_fixture(root)
            result=cached_result(folder,root,source,profile)
            self.assertEqual((result['index'],result['problem_id']),('B','second'))
            self.assertEqual(result['conversion_origin'],{'index':'A','problem_id':'first'})
            self.assertTrue(result['current_task_identity_rebound'])
            self.assertEqual(read_json(folder/'complete.json')['problem_id'],'first')
            self.assertEqual(result['status'],'partial')

    def test_changed_source_profile_and_readiness_are_rejected(self):
        for key,value in [('source_pdf_sha256','b'*64),('profile',{'mode':'other'}),('status','ready'),('API_calls',1)]:
            with self.subTest(key=key),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);folder,source,profile=cached_fixture(root)
                receipt=read_json(folder/'complete.json');receipt[key]=value;save(folder/'complete.json',receipt)
                with self.assertRaises(ValueError):cached_result(folder,root,source,profile)

    def test_corrupt_bytes_path_escapes_and_external_symlinks_are_rejected(self):
        for mutation in ('corrupt','escape','symlink'):
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);folder,source,profile=cached_fixture(root)
                receipt=read_json(folder/'complete.json');body=folder/'converted/A/A.md'
                if mutation=='corrupt':write_file(body,b'Changed OCR.')
                else:
                    outside=root/'outside.md';write_file(outside,b'Partial OCR draft.\n')
                    if mutation=='escape':receipt.update(output_sha256={'../../outside.md':sha(outside)},markdown_path='../../outside.md')
                    else:body.unlink();body.symlink_to(outside)
                    save(folder/'complete.json',receipt)
                with self.assertRaises(ValueError):cached_result(folder,root,source,profile)


if __name__=='__main__':unittest.main()
