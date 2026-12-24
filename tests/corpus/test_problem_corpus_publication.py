"""A publication must consume exact existing approvals and checked scope receipts."""
from pathlib import Path
import copy
import tempfile
import unittest
from unittest.mock import patch

from corpus.export_problem_corpus import json_text,write_file
from corpus.problem_corpus_pipeline import save,sha
from corpus.batches.problem_corpus_publication import load_component,scoped_manifest
from tests.corpus.test_problem_corpus_batch_plan import batch_fixture
from tests.corpus.test_problem_corpus_integrate import combined_fixture


def component_fixture(root):
    _,_,before,after,_=combined_fixture()
    before['counts']={};after['counts']={}
    pilot=root/'pilot';transcriptions=root/'transcriptions';approval_path=root/'approval.json'
    body=transcriptions/'problems/r.editorial.md';meta=body.with_suffix('.json')
    write_file(body,b'Approved editorial.\n');save(meta,{'status':'ready','assets':[]})
    row={'problem_id':'r','role':'editorial','markdown_sha256':sha(body),'review_sha256':sha(meta)}
    save(approval_path,{'baseline_manifest_sha256':'a'*64,'records':[row]})
    for directory,material in [(pilot/'baseline-markdown',before),(pilot/'problems',after)]:
        metadata={'problem_id':'r','statement':{'status':'ready'},'editorial':{'status':material['problems']['r']['materials']['editorial']['markdown_status']}}
        editorial='Approved editorial.' if directory.name=='problems' else 'Old draft.'
        markdown='---\n'+json_text(metadata)+'---\n\n# Reviewed task\n\n## Statement\n\nUnchanged statement.\n\n## Editorial\n\n'+editorial+'\n'
        write_file(directory/'r.md',markdown.encode())
    save(pilot/'baseline-manifest.json',before);save(pilot/'manifest.json',after)
    save(pilot/'preparation.json',{'approval_sha256':sha(approval_path)})
    save(pilot/'verification.json',{'counts':{}})
    save(pilot/'preservation-audit.json',{'status':'reviewed-scope-passed','approval_sha256':sha(approval_path),'new_scoped_ready_roles':1,'counts':{}})
    save(pilot/'export-completed.json',{'manifest_sha256':sha(pilot/'manifest.json')})
    save(pilot/'check-completed.json',{'report_sha256':sha(pilot/'verification.json')})
    for path in (root/'raw/audit/problem-corpus-sources.json',pilot/'inputs/source-selections.json'):save(path,{'pinned':'sources'})
    return {'pilot':str(pilot),'approval':str(approval_path),'transcriptions':str(transcriptions)}


class ApprovedPublicationTests(unittest.TestCase):
    def test_scoped_registry_projection_retains_only_applicable_reviews_without_mutating_global(self):
        manifest,scopes=batch_fixture()
        manifest['source_coverage_reviews']=[{'contest_id':'review-contest','review_id':'kept'},
            {'contest_id':'outside','review_id':'outside'}]
        manifest['packet_equivalence_reviews']=[{'contest_id':'outside','review_id':'outside'}]
        original=copy.deepcopy(manifest);result=scoped_manifest(manifest,scopes)
        self.assertEqual(set(result['problems']),{'r','s'})
        self.assertEqual(result['source_coverage_reviews'],[{'contest_id':'review-contest','review_id':'kept'}])
        self.assertNotIn('packet_equivalence_reviews',result)
        self.assertEqual(manifest,original)
        manifest['packet_equivalence_reviews'].append({'contest_id':'second','review_id':'packet'})
        self.assertEqual(scoped_manifest(manifest,scopes)['packet_equivalence_reviews'],[{'contest_id':'second','review_id':'packet'}])

    def test_checked_approval_is_reused_without_granting_a_new_review(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);component=component_fixture(root)
            with patch('corpus.batches.problem_corpus_publication.ROOT',root):
                scope,receipt,transcriptions=load_component(root/'corpus',component,'a'*64)
            self.assertEqual(len(scope['targets']),1)
            self.assertEqual(scope['targets'][0]['review_sha256'],sha(transcriptions/'problems/r.editorial.json'))
            self.assertEqual(receipt['approval_sha256'],sha(Path(component['approval'])))

    def test_changed_approved_body_unrelated_role_or_completion_receipt_is_rejected(self):
        for mutation in ('body','unrelated-role','completion','source-selection','baseline'):
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory() as temporary:
                root=Path(temporary);component=component_fixture(root);pilot=Path(component['pilot']);baseline='a'*64
                if mutation=='body':write_file(Path(component['transcriptions'])/'problems/r.editorial.md',b'Changed body.')
                elif mutation=='unrelated-role':
                    path=pilot/'problems/r.md';write_file(path,path.read_bytes().replace(b'Unchanged statement.',b'Changed statement.'))
                elif mutation=='completion':save(pilot/'check-completed.json',{'report_sha256':'0'*64})
                elif mutation=='source-selection':save(pilot/'inputs/source-selections.json',{'pinned':'different'})
                else:baseline='b'*64
                with patch('corpus.batches.problem_corpus_publication.ROOT',root),self.assertRaises(ValueError):
                    load_component(root/'corpus',component,baseline)


if __name__=='__main__':unittest.main()
