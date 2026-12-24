"""Protocol, required case archives, title aliases and transparent native figures."""

from io import BytesIO
import copy
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from bs4 import BeautifulSoup
import fitz
from PIL import Image

from corpus.sources import qoj_corpus_statements as qoj
from corpus.sources.qoj_corpus_images import PROFILE
from tests.corpus import test_qoj_corpus_statements as native_fixture


class ExtendedQojStatements(unittest.TestCase):
    setUp = native_fixture.NativeQojStatements.setUp
    write_source = native_fixture.NativeQojStatements.write_source
    selected = native_fixture.NativeQojStatements.selected

    def extend(self, mode='batch', status='published'):
        article = BeautifulSoup(self.html, 'html5lib').article
        self.spec['native_structure_review'] = {'version':1,
            'source_sha256':self.spec['source_sha256'], 'task_mode':mode, 'source_status':status,
            'review_note':'Full native section order, protocols, scoring and all literal examples reviewed.',
            **qoj.source_structure(article)}

    def test_interactive_dialog_and_flush_instructions_survive(self):
        self.html = self.html.replace('<h3>Output</h3>',
            '<h3>Interaction</h3><p>Flush stdout after C/O/T commands. Reply Y or N.</p><h3>Output</h3>')
        self.html = self.html.replace('<h4>Output 1</h4>',
            '<h4>Interaction 1</h4><p>Arrows distinguish the program and the judge.</p>')
        self.write_source(); self.extend('interactive', 'judge-adaptation')
        selected = self.selected()
        self.assertEqual(selected['binding']['task_mode'], 'interactive')
        self.assertEqual(selected['binding']['version'], 2)
        self.assertIn('Flush stdout after C/O/T commands.', selected['markdown'])
        self.assertIn('Arrows distinguish', selected['markdown'])
        self.spec['native_structure_review']['task_mode'] = 'batch'
        with self.assertRaisesRegex(ValueError, 'task mode'):
            self.selected()

    def test_scoring_clause_cannot_disappear_even_after_source_hash_update(self):
        self.html = self.html.replace('</article>',
            '<h3>Scoring</h3><p>40% for the first line alone; output the K-th message.</p></article>')
        self.write_source(); self.extend()
        self.assertIn('40% for the first line alone', self.selected()['markdown'])
        self.html = self.html.replace('40% for the first line alone; ', '')
        self.write_source()
        self.spec['native_structure_review']['source_sha256'] = self.spec['source_sha256']
        with self.assertRaisesRegex(ValueError, 'scoring or protocol differ'):
            self.selected()

    def test_shared_problem_requires_every_native_contest_membership(self):
        second = copy.deepcopy(self.contest)
        second.update(id='00000000-0000-4000-8000-000000000003',title='Second Division',link={'qoj':'https://qoj.ac/contest/457'})
        self.contests[second['id']] = second
        self.html = self.html.replace('<article class="uoj-article">',
            '<a href="/contest/457">Second Division</a><article class="uoj-article">')
        self.write_source(); self.extend()
        self.assertEqual(len(self.selected()['binding']['catalog_memberships']),2)
        self.html = self.html.replace('<a href="/contest/457">Second Division</a>','')
        self.write_source(); self.extend()
        with self.assertRaisesRegex(ValueError,'complete catalog membership'):
            self.selected()

    def test_empty_interaction_and_missing_example_are_rejected(self):
        self.html = self.html.replace('<h3>Output</h3>', '<h3>Interaction</h3><h3>Output</h3>')
        self.write_source(); self.extend('interactive')
        with self.assertRaisesRegex(ValueError, 'interaction section is empty'):
            self.selected()
        self.html = self.html.replace('<h3>Interaction</h3>', '')
        self.html = self.html.replace('<pre><code>4</code></pre>', '<p>No actual sample.</p>')
        self.write_source(); self.extend()
        with self.assertRaisesRegex(ValueError, 'interaction transcript is missing'):
            self.selected()

    def test_explicit_title_alias_preserves_catalog_uuid_and_native_heading(self):
        self.problem['title'] = '원문 별칭'
        self.extend()
        self.spec['title_alias_review'] = {'version':1, 'source_sha256':self.spec['source_sha256'],
            'catalog_title':self.problem['title'], 'native_title':'Fixture',
            'canonical_judge_url':self.problem['link']['qoj'], 'native_contest_url':self.contest['link']['qoj'],
            'review_note':'Exact canonical problem and contest IDs bind the native English/catalog Korean titles.'}
        selected = self.selected()
        self.assertEqual(selected['binding']['catalog_problem_id'], self.problem['id'])
        self.assertEqual(selected['binding']['native_title'], 'Fixture')
        self.assertIn('#123. Fixture', selected['markdown'])
        self.spec['title_alias_review']['canonical_judge_url'] = 'https://qoj.ac/problem/124'
        with self.assertRaisesRegex(ValueError, 'alias does not identify'):
            self.selected()

    def test_reconstruction_cannot_be_imported_without_completeness_issue(self):
        from corpus.sources.import_qoj_corpus_statements import import_task

        self.html = self.html.replace('Original source', 'Restored statement: a reconstruction because the original is missing. Original source')
        self.write_source(); self.extend(status='publisher-reconstruction')
        self.spec['issues'] = []
        with patch.object(qoj,'parser_binding',return_value=self.output/'inputs/parser'), \
                patch.object(qoj,'lower_math',side_effect=native_fixture.fixture_math):
            with self.assertRaisesRegex(ValueError, 'missing-original-statement'):
                import_task(self.output, None, self.spec, self.contests, self.problems)

    def pearl(self, *, changed_case=None, omit_inner=None):
        moduli = [4,5,6,8,10,15,17,20,23,30,37,40,43,49,64]
        rows = ''.join(f'<tr><td>{i}</td><td>{m}</td><td>{20+i}</td></tr>' for i,m in enumerate(moduli,1))
        self.html = self.html.replace('</article>', '<p>This is an output-only problem, with 15 input files.</p>'
            '<a href="https://qoj.ac/download.php?type=problem&amp;id=123">problem attachments</a>'
            '<h3>Scoring</h3><p>Keep #FILE perlbrac CASENUM. 150 points total.</p><table><thead>'
            '<tr><th>Case</th><th>$M$</th><th>BEST</th></tr></thead><tbody>'+rows+'</tbody></table></article>')
        self.write_source(); self.extend('output-only','judge-adaptation')
        nested = BytesIO()
        with ZipFile(nested,'w') as inner:
            for i,m in enumerate(moduli,1):
                if i != omit_inner:
                    inner.writestr(f'perlbrac.{i}.in',f'{i} {m}\n')
        archive = BytesIO()
        with ZipFile(archive,'w') as outer:
            for i,m in enumerate(moduli,1):
                outer.writestr(f'{i}.in', f'{i} {m+1 if i==changed_case else m}\n')
            outer.writestr('perlbrac_inputs.zip',nested.getvalue())
            outer.writestr('README.txt','HOL09\n1.ans through 15.ans\n#FILE perlbrac CASE_NUMBER\n'
                'floor(10 * sqrt(N / BEST)), capped at 10\n')
        body = archive.getvalue()
        (self.output/'inputs/cases.zip').write_bytes(body)
        self.spec['dependent_archive'] = {'source_path':'inputs/cases.zip', 'source_sha256':qoj.digest(body),
            'url':'https://qoj.ac/download.php?type=problem&id=123',
            'retrieved_url':'https://relia.uk/download.php?type=problem&id=123',
            'profile':'pearl-bracelet-inputs-v1','review_note':'Complete original and judge cases, native README and historical scoring table.'}
        return body

    def test_output_only_requires_the_real_input_archive(self):
        self.pearl(); del self.spec['dependent_archive']
        with self.assertRaisesRegex(ValueError,'required external data file'):
            self.selected()

    def test_all_case_names_nested_archives_and_native_links_are_retained(self):
        body = self.pearl(); selected = self.selected()
        archive = selected['binding']['attachments'][0]
        self.assertEqual(archive['input_cases'],15)
        self.assertEqual(len(archive['members']),32)
        self.assertEqual(len(selected['attachment_bytes']),18)
        self.assertEqual(selected['attachment_bytes'][archive['path']],body)
        self.assertEqual(archive['case_mapping'][-1]['native_filename'],'perlbrac.15.in')
        self.assertEqual(archive['case_mapping'][-1]['answer_filename'],'15.ans')
        self.assertEqual(archive['native_link_placements'],2)
        self.assertEqual([a['href'] for p in selected['native_parts'] for a in p.select('a[href]')],
            ['https://qoj.ac/download.php?type=problem&id=123']*2)

    def test_current_and_original_case_contents_must_agree(self):
        self.pearl(changed_case=15)
        with self.assertRaisesRegex(ValueError,'exact scoring-table case'):
            self.selected()

    def test_original_case_cannot_be_missing_from_nested_archive(self):
        self.pearl(omit_inner=15)
        with self.assertRaisesRegex(ValueError,'original named input archive'):
            self.selected()

    def transparent(self, *, partial=False):
        raw = BytesIO()
        if partial:
            image = Image.frombytes('RGBA',(3,1),bytes([255,255,255,0,12,183,221,128,0,0,0,255]))
            image.save(raw,format='PNG')
        else:
            image = Image.new('P',(4,1)); image.putpalette([255,255,255,0,0,0]+[0]*762)
            image.putdata([0,1,0,1]); image.save(raw,format='GIF',transparency=0)
        body = raw.getvalue(); (self.output/'inputs/figure.data').write_bytes(body)
        self.html = self.html.replace('<h3>Input</h3>',
            '<img src="https://qoj.ac/download.php?type=attachments&amp;id=9&amp;r=0"><h3>Input</h3>')
        self.write_source(); self.extend()
        self.spec['images'] = [{'url':'https://qoj.ac/download.php?type=attachments&id=9&r=0',
            'retrieved_url':'https://relia.uk/download.php?type=attachments&id=9&r=0',
            'source_path':'inputs/figure.data','source_sha256':qoj.digest(body),
            'alpha_profile':PROFILE,'native_filename':'original.gif',
            'review_note':'Static binary alpha, unchanged native bytes/palette and embedded original file.'}]
        return body

    def test_partial_alpha_is_not_silently_flattened(self):
        self.transparent(partial=True)
        with self.assertRaisesRegex(ValueError,'explicit binary-alpha'):
            self.selected()

    def test_browser_alpha_original_file_and_rehashed_pdf_tamper(self):
        from playwright.sync_api import sync_playwright
        from corpus.sources.import_qoj_corpus_statements import import_task
        from corpus.sources.qoj_corpus_images import source_file_name

        original = self.transparent()
        with patch.object(qoj,'parser_binding',return_value=self.output/'inputs/parser'), \
                patch.object(qoj,'lower_math',side_effect=native_fixture.fixture_math), \
                sync_playwright() as runtime,runtime.chromium.launch(headless=True) as browser:
            result = import_task(self.output,browser,self.spec,self.contests,self.problems)
            self.assertEqual(result['geometry']['native_binary_alpha_figure_placements_checked'],1)
            selected = self.selected()
            prefix = self.output/'inputs/judge-statements'/self.problem['id']/'statement'
            review = json.loads(prefix.with_suffix('.json').read_text())
            self.assertEqual(review['render_version'],2)
            with fitz.open(prefix.with_suffix('.pdf')) as document:
                self.assertEqual(document.embfile_get(source_file_name(selected['assets'][0])),original)
                xref = document[0].get_image_info(xrefs=True)[0]['xref']
                document.xref_set_key(xref,'SMask','null')
                with self.assertRaisesRegex(ValueError,'alpha soft mask'):
                    qoj.verify_pdf(document,selected)
            with fitz.open(prefix.with_suffix('.pdf')) as document:
                name = source_file_name(selected['assets'][0])
                document.embfile_del(name)
                document.embfile_add(name,b'changed native GIF')
                with self.assertRaisesRegex(ValueError,'embedded original figure'):
                    qoj.verify_pdf(document,selected)


if __name__ == '__main__':
    unittest.main()
