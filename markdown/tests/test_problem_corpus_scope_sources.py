"""Unchanged HTML editorial inputs must survive a statement-only closed scope."""
from pathlib import Path
import tempfile
import unittest
from corpus.export_problem_corpus import write_file
from corpus.problem_corpus_pipeline import save,sha
from corpus.batches.problem_corpus_review_scope import retain_scope_sources


class RetainedScopeSourceTests(unittest.TestCase):
    def test_native_receipts_recursive_dependencies_and_assets_survive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);corpus=root/'corpus';output=root/'scope'
            source=corpus/'inputs/qoj-native/p/original.html';write_file(source,b'<p>native</p>')
            cache=corpus/'inputs/native-cache/linked.html';write_file(cache,b'linked')
            common=corpus/'inputs/qoj-native/common/LICENSE';write_file(common,b'native runtime license')
            runtime=corpus/'inputs/renderers/math.js';write_file(runtime,b'pinned shared renderer')
            pdf=corpus/'inputs/repository-editorials/p/editorial.pdf';write_file(pdf,b'retained PDF bytes')
            save(corpus/'inputs/repository-editorials/p/editorial.json',{'native':{'path':'inputs/qoj-native/p/original.html','sha256':sha(source)},'linked':{'path':'inputs/native-cache/linked.html','sha256':sha(cache)}})
            image=corpus/'assets/figure.svg';write_file(image,b'<svg/>')
            scoped={'problems':{'p':{'materials':{'editorial':{'assets':[{'path':'../assets/figure.svg','sha256':sha(image)}]}}}},'contests':{}}
            retain_scope_sources(corpus,output,scoped)
            for p in [source,cache,pdf,image,common,runtime]:self.assertEqual((output/p.relative_to(corpus)).read_bytes(),p.read_bytes())

    def test_external_reference_or_modified_existing_copy_is_rejected(self):
        for mutation in ('escape','changed-copy'):
            with self.subTest(mutation=mutation),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);corpus=root/'corpus';output=root/'scope'
                source=corpus/'inputs/source.html';write_file(source,b'native')
                if mutation=='changed-copy':write_file(output/'inputs/source.html',b'changed')
                reference='inputs/../../outside' if mutation=='escape' else 'inputs/source.html'
                with self.assertRaises(ValueError):retain_scope_sources(corpus,output,{'problems':{},'contests':{},'source':reference})


if __name__=='__main__':unittest.main()
