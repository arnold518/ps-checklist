"""Native QOJ identity, dependent-file and literal-rendering contracts."""
from collections import Counter
import copy
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from bs4 import BeautifulSoup
from PIL import Image

from corpus.sources import qoj_corpus_statements as qoj


CONFIG = 'MathJax.Hub.Config({tex2jax:{inlineMath:[["$","$"]],processEscapes:true}});'
MATH = '<math xmlns="http://www.w3.org/1998/Math/MathML" display="inline"><msub><mi>x</mi><mn>1</mn></msub></math>'


def fixture_math(markdown, config, directory):
    """A fixed source-tree oracle; real retained-source parser checks are separate."""
    document = BeautifulSoup(markdown, 'html5lib')
    root = document.select_one('.qoj-native-source')
    found = []
    for node in list(root.find_all(string=True)):
        if '$x_1$' in node:
            before, after = str(node).split('$x_1$')
            node.replace_with(before, BeautifulSoup(MATH, 'html5lib').select_one('math'), after)
            found.append({'tex':'x_1','display':False,'mathml':MATH})
    return {'html':str(root),'formulas':found}


class NativeQojStatements(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        (self.output/'inputs').mkdir()
        self.problem = {'id':'00000000-0000-4000-8000-000000000001','title':'Fixture',
                        'link':{'qoj':'https://qoj.ac/problem/123'}}
        self.contest = {'id':'00000000-0000-4000-8000-000000000002','title':'Fixture Contest',
            'link':{'qoj':'https://qoj.ac/contest/456'},'problems':[{'problemId':self.problem['id'],'index':'A'}]}
        self.contests = {self.contest['id']:self.contest}
        self.problems = {self.problem['id']:self.problem}
        self.spec = {'url':'https://relia.uk/problem/123','source_path':'inputs/source.html',
            'reference_parser':{'path':'inputs/parser','version':'2.7.9','files':qoj.PARSER_FILES},
            'review_note':'Native identity, edition and source-version fixture.','images':[],
            'problem_id':self.problem['id'],'contest_id':self.contest['id'],'issues':['Draft review.']}
        self.html = '''<!doctype html><html lang="en"><head><title>Fixture - Problem - QOJ.ac</title>
<script type="text/x-mathjax-config">CONFIG</script><script src="/js/mathjax/MathJax.js?config=TeX-AMS_SVG"></script>
</head><body><h1 class="page-header">#123. Fixture</h1><a href="/contest/456">Fixture Contest</a>
<a href="/download.php?type=problem&id=123">Attachments</a><article class="uoj-article">
<p style="color:red">Original source $x_1$.</p><h3>Input</h3><p>Read the supplied integers.</p>
<h3>Output</h3><p>Print the exact answer.</p><h3>Examples</h3><h4>Input 1</h4><pre><code>
1\t2

3</code></pre><h4>Output 1</h4><pre><code>4</code></pre></article></body></html>'''.replace('CONFIG',CONFIG)
        self.write_source()
        config_patch = patch.object(qoj,'CONFIG_SHA256',qoj.digest(CONFIG))
        config_patch.start();self.addCleanup(config_patch.stop)

    def write_source(self):
        body = self.html.encode()
        (self.output/'inputs/source.html').write_bytes(body)
        self.spec['source_sha256'] = qoj.digest(body)

    def selected(self):
        with patch.object(qoj,'parser_binding',return_value=self.output/'inputs/parser'), \
                patch.object(qoj,'lower_math',side_effect=fixture_math):
            return qoj.statement(self.output,self.spec,self.problem,self.contest,self.contests,self.problems)

    def dictionary(self, order=None):
        article = BeautifulSoup(self.html,'html5lib').select_one('article')
        article.p.append(' Dictionary in attached file scrbl.txt, provided separately.')
        blocks = article.select('pre code')
        blocks[0].string='4 5\nIAFR'
        blocks[1].string='AIR\nFAIR\nFIR\nIF'
        document = BeautifulSoup(self.html,'html5lib')
        document.article.replace_with(article)
        self.html=str(document);self.write_source()
        data=BytesIO()
        with ZipFile(data,'w') as archive:
            archive.writestr('scrbl.txt','\n'.join(order or ['AIR','FAIR','FIR','IF','ZOO'])+'\n')
            archive.writestr('ex_1.in','4 5\nIAFR\n')
            archive.writestr('ex_1.ans','AIR\nFAIR\nFIR\nIF\n')
        body=data.getvalue();(self.output/'inputs/dictionary.zip').write_bytes(body)
        self.spec['dependent_archive']={'source_path':'inputs/dictionary.zip','source_sha256':qoj.digest(body),
            'url':'https://qoj.ac/download.php?type=problem&id=123',
            'retrieved_url':'https://relia.uk/download.php?type=problem&id=123',
            'profile':'word-games-dictionary-v1','review_note':'All original dictionary/sample members reviewed.'}
        return body

    def test_alternate_host_retains_exact_path_and_query(self):
        qoj.retrieved_url('https://qoj.ac/problem/123','https://relia.uk/problem/123')
        for bad in ['https://relia.uk/problem/124','http://relia.uk/problem/123','https://other.test/problem/123',
                    'https://relia.uk/problem/123?changed=1']:
            with self.subTest(url=bad),self.assertRaisesRegex(ValueError,'canonical path'):
                qoj.retrieved_url(self.problem['link']['qoj'],bad)

    def test_native_id_and_title_cannot_be_rebound(self):
        self.html=self.html.replace('#123. Fixture','#124. Fixture');self.write_source()
        with self.assertRaisesRegex(ValueError,'visible heading'):
            self.selected()

    def test_catalog_contest_id_is_checked_alongside_title(self):
        self.html=self.html.replace('/contest/456','/contest/457');self.write_source()
        with self.assertRaisesRegex(ValueError,'contest ID'):
            self.selected()

    def test_missing_input_content_is_rejected(self):
        self.html=self.html.replace('<p>Read the supplied integers.</p>','');self.write_source()
        with self.assertRaisesRegex(ValueError,'input or output section is empty'):
            self.selected()

    def test_changed_native_math_configuration_needs_review(self):
        self.html=self.html.replace('processEscapes:true','processEscapes:false');self.write_source()
        with self.assertRaisesRegex(ValueError,'math configuration'):
            self.selected()

    def test_native_markdown_retains_styles_tex_and_exact_sample_whitespace(self):
        selected=self.selected();parsed=BeautifulSoup(selected['markdown'],'html5lib')
        self.assertEqual(parsed.select_one('pre').get_text(),'\n1\t2\n\n3')
        self.assertEqual(parsed.select_one('p')['style'],'color:red')
        self.assertIn('$x_1$',parsed.get_text())
        self.assertEqual(selected['binding']['native_formulas'][0]['MathML_sha256'],qoj.digest(MATH))

    def test_required_dictionary_cannot_be_omitted(self):
        self.dictionary();del self.spec['dependent_archive']
        with self.assertRaisesRegex(ValueError,'required external data file'):
            self.selected()

    def test_complete_native_archive_and_root_link_are_preserved(self):
        original=self.dictionary();selected=self.selected();archive=selected['binding']['attachments'][0]
        self.assertEqual(selected['attachment_bytes'][archive['path']],original)
        self.assertEqual({m['native_filename'] for m in archive['members']},{'scrbl.txt','ex_1.in','ex_1.ans'})
        self.assertTrue(archive['sample_reproduced_in_native_dictionary_order'])
        self.assertIn(archive['path'],selected['markdown'])
        self.assertEqual([a['href'] for p in selected['native_parts'] for a in p.select('a[href]')],
                         ['https://qoj.ac/download.php?type=problem&id=123'])

    def test_dictionary_order_is_not_normalized_or_repaired(self):
        self.dictionary(['FAIR','AIR','FIR','IF','ZOO'])
        with self.assertRaisesRegex(ValueError,'original dictionary order'):
            self.selected()

    def test_native_image_bytes_and_repeated_placements_survive(self):
        raw=BytesIO();Image.new('RGB',(3,2),'red').save(raw,format='GIF');body=raw.getvalue()
        (self.output/'inputs/image.data').write_bytes(body)
        image='<img src="https://qoj.ac/download.php?type=attachments&amp;id=9&amp;r=0" width="19" height="13">'
        self.html=self.html.replace('<h3>Input</h3>',image+image+'<h3>Input</h3>');self.write_source()
        item={'url':'https://qoj.ac/download.php?type=attachments&id=9&r=0',
            'retrieved_url':'https://relia.uk/download.php?type=attachments&id=9&r=0',
            'source_path':'inputs/image.data','source_sha256':qoj.digest(body)}
        self.spec['images']=[item,copy.deepcopy(item)]
        selected=self.selected()
        self.assertEqual(len(selected['assets']),2)
        self.assertEqual(len(selected['asset_bytes']),1)
        self.assertTrue(all(a['native_format']=='GIF' and a['path'].endswith('.gif') for a in selected['assets']))
        self.assertEqual([n['width'] for n in BeautifulSoup(selected['markdown'],'html5lib').select('img')],['19','19'])

    def test_reference_parser_bytes_are_pinned(self):
        directory=self.output/'inputs/parser';directory.mkdir();(directory/'MathJax.js').write_bytes(b'changed parser')
        with self.assertRaisesRegex(ValueError,'parser file changed'):
            qoj.parser_binding(self.output,self.spec['reference_parser'])

    def test_native_active_content_is_rejected(self):
        self.html=self.html.replace('<p style="color:red">','<p onclick="alert(1)" style="color:red">');self.write_source()
        with self.assertRaisesRegex(ValueError,'event attributes'):
            self.selected()

    def test_browser_math_samples_download_uri_and_rehashed_tamper(self):
        from playwright.sync_api import sync_playwright
        from corpus.sources.import_qoj_corpus_statements import import_task

        self.dictionary()
        with patch.object(qoj,'parser_binding',return_value=self.output/'inputs/parser'), \
                patch.object(qoj,'lower_math',side_effect=fixture_math), \
                sync_playwright() as runtime,runtime.chromium.launch(headless=True) as browser:
            result=import_task(self.output,browser,self.spec,self.contests,self.problems)
            self.assertEqual(result['status'],'partial')
            prefix=self.output/'inputs/judge-statements'/self.problem['id']/'statement'
            review=json.loads(prefix.with_suffix('.json').read_text())
            self.assertEqual(review['visual_review']['reference_MathML_formulas_checked'],1)
            review['source_binding']['native_formulas'][0]['MathML_sha256']='0'*64
            with self.assertRaisesRegex(ValueError,'native math or dependent assets changed'):
                qoj.validate_review(self.output,prefix,review,self.problem,self.contests,self.problems)
            review=json.loads(prefix.with_suffix('.json').read_text())
            changed=prefix.with_suffix('.md').read_text().replace('$x_1$','$x_2$')
            prefix.with_suffix('.md').write_text(changed);review['md_sha256']=qoj.digest(changed)
            with self.assertRaisesRegex(ValueError,'native HTML, TeX or sample whitespace'):
                qoj.validate_review(self.output,prefix,review,self.problem,self.contests,self.problems)


if __name__=='__main__':
    unittest.main()
