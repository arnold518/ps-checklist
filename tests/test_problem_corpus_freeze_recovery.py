"""Unrelated input reconciliation cannot waive corpus/data changes or lose history."""
from pathlib import Path
import tempfile
import unittest

from scripts.problem_corpus_freeze_recovery import refresh_payload_hashes, reviewed_ledger
from scripts.problem_corpus_pipeline import sha


class FreezeRecoveryTests(unittest.TestCase):
    def test_checked_PDF_and_image_payloads_must_still_match(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root=Path(temporary);(root/'assets').mkdir();(root/'problems').mkdir()
            pdf=root/'native.pdf';image=root/'assets/native.svg'
            pdf.write_bytes(b'checked native PDF bytes');image.write_bytes(b'<svg/>')
            material={'pdf':{'path':'native.pdf','sha256':sha(pdf)},
                      'assets':[{'path':'../assets/native.svg','sha256':sha(image)}]}
            manifest={'contests':{},'problems':{'p':{'materials':{'statement':material,'editorial':{'pdf':None,'assets':[]}}}}}
            proof=refresh_payload_hashes(root,manifest)
            self.assertEqual(proof['unique_PDF_payloads_rehashed'],1)
            self.assertEqual(proof['unique_image_payloads_rehashed'],1)
            image.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'image payload changed'):
                refresh_payload_hashes(root,manifest)
    def fixture(self, temporary):
        root = Path(temporary);work = root/'work'
        (root/'scripts').mkdir();work.mkdir()
        (root/'scripts/core.py').write_text('from scripts import dependency\n')
        (root/'scripts/dependency.py').write_text('VALUE = 1\n')
        old = work/'before.py';new = work/'after.py'
        old.write_text('print("before")\n');new.write_text('print("after")\n')
        (root/'scripts/tool.py').write_bytes(new.read_bytes())
        row = {'path':'scripts/tool.py','before_sha256':sha(old),'after_sha256':sha(new),
               'before_bytes':'before.py','after_bytes':'after.py','reason':'Unrelated CLI edit'}
        return root,work,{'scripts/tool.py':sha(old)},[row],['scripts/core.py']

    def test_unused_script_is_reconciled_without_mutating_predecessor_pins(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root,work,pins,rows,entries = self.fixture(temporary)
            ledger,graph = reviewed_ledger(root,work,pins,rows,entries)
            self.assertEqual(pins['scripts/tool.py'],rows[0]['before_sha256'])
            self.assertEqual(ledger['scripts/tool.py'],rows[0]['after_sha256'])
            self.assertIn('scripts/dependency.py',graph)
            self.assertNotIn('scripts/tool.py',graph)

    def test_imported_or_literal_referenced_script_cannot_be_waived(self):
        for source in ['import scripts.tool\n','CHILD = "scripts/tool.py"\n']:
            with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
                root,work,pins,rows,entries = self.fixture(temporary)
                (root/'scripts/core.py').write_text(source)
                with self.assertRaisesRegex(ValueError,'used or referenced'):
                    reviewed_ledger(root,work,pins,rows,entries)

    def guarded_fixture(self, temporary):
        root,work,pins,rows,entries = self.fixture(temporary)
        before = 'def helper():\n    return 1\n\ndef main():\n    print("before")\n\nif __name__ == "__main__":\n    main()\n'
        after = before.replace('print("before")','print("after")')
        (work/'before.py').write_text(before);(work/'after.py').write_text(after)
        (root/'scripts/tool.py').write_text(after)
        rows[0].update(before_sha256=sha(work/'before.py'),after_sha256=sha(work/'after.py'))
        pins['scripts/tool.py']=rows[0]['before_sha256']
        (root/'scripts/core.py').write_text('from scripts.tool import helper\n')
        return root,work,pins,rows,entries

    def test_guarded_main_delta_preserves_identical_imported_helpers(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root,work,pins,rows,entries = self.guarded_fixture(temporary)
            ledger,graph = reviewed_ledger(root,work,pins,rows,entries)
            self.assertIn('scripts/tool.py',graph)
            self.assertEqual(ledger['scripts/tool.py'],rows[0]['after_sha256'])
            self.assertIn('guarded-CLI-main',rows[0]['review_scope'])

    def test_imported_helper_changes_or_main_access_are_rejected(self):
        for case in ('helper','main-import','module-import'):
            with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
                root,work,pins,rows,entries = self.guarded_fixture(temporary)
                if case=='helper':
                    p=root/'scripts/tool.py';p.write_text(p.read_text().replace('return 1','return 2'))
                    (work/'after.py').write_bytes(p.read_bytes());rows[0]['after_sha256']=sha(p)
                elif case=='main-import':
                    (root/'scripts/core.py').write_text('from scripts.tool import main\n')
                else:
                    (root/'scripts/core.py').write_text('import scripts.tool\n')
                with self.assertRaises(ValueError):
                    reviewed_ledger(root,work,pins,rows,entries)

    def test_data_and_parent_path_changes_cannot_be_waived(self):
        for path in ['raw/data.json','scripts/../tool.py']:
            with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
                root,work,pins,rows,entries = self.fixture(temporary)
                rows[0]['path']=path
                with self.assertRaisesRegex(ValueError,'ingestion-script'):
                    reviewed_ledger(root,work,pins,rows,entries)

    def test_both_source_versions_must_still_match(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
            root,work,pins,rows,entries = self.fixture(temporary)
            (work/'before.py').write_text('tampered')
            with self.assertRaisesRegex(ValueError,'exact source-code byte'):
                reviewed_ledger(root,work,pins,rows,entries)

    def test_a_new_concurrent_edit_or_wrong_predecessor_pin_is_rejected(self):
        for change in ('current','predecessor'):
            with tempfile.TemporaryDirectory(dir='/tmp') as temporary:
                root,work,pins,rows,entries = self.fixture(temporary)
                if change=='current':
                    (root/'scripts/tool.py').write_text('changed again')
                else:
                    pins['scripts/tool.py']='f'*64
                with self.assertRaises(ValueError):
                    reviewed_ledger(root,work,pins,rows,entries)


if __name__ == '__main__':
    unittest.main()
