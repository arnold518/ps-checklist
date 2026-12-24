"""Regressions for pinned native HTML, samples, styles and classic archive figures."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from bs4 import BeautifulSoup
from PIL import Image

from corpus.sources.classic_bzoj_corpus_statements import digest, git_blob, statement, validate_review
from corpus.sources.import_classic_bzoj_corpus_statements import import_task


class Fixture:
    def __init__(self, output):
        self.output = output
        self.pid, self.cid = 'sample-problem', 'sample-contest'
        self.problem = {'id': self.pid, 'title': 'Close Encounter', 'link': {'qoj': 'https://qoj.ac/problem/22702'}}
        self.contest = {'id': self.cid, 'title': 'USACO 2005 October Contest (Silver)', 'year': '2006',
                        'contestLabel': 'October', 'category': ['Olympiad', 'USA Computing Olympiad (USACO)', 'Silver Division'],
                        'problems': [{'index': 'A', 'problemId': self.pid}]}
        self.contests, self.problems = {self.cid: self.contest}, {self.pid: self.problem}
        self.title = '[Usaco2005 Oct]Close Encounter'
        self.html = ('''<!doctype html><html><head><title>1684：''' + self.title + '''</title></head>
<body><nav>Mirror navigation</nav><main class="content"><div class="content-header"><div class="container">
<h1 class="content-heading">''' + self.title + '''</h1><p>时间限制：5s 空间限制：64MB</p></div></div>
<section class="content-inner"><div class="card-inner"><h3>题目描述</h3><p><p>A native fraction statement.</p></p>
<span style="background-color: rgb(255, 0, 0);">Keep this highlight.</span>
<img src="../file/1684_0.jpg" width="80" height="14" alt="Native grid"/>
<h3>输入格式</h3><p>Two integers N and D.</p><h3>输出格式</h3><p>Print the closest fraction.</p>
<h3>样例输入</h3><pre>\n\n\t2 3\n\n</pre><h3>样例输出</h3><pre>21845 32767</pre>
<h3>提示</h3><p>没有写明提示</p><h3>题目来源</h3><p>Silver</p></div></section></main></body></html>''').encode()
        picture = Image.new('P', (20, 8), 0)
        picture.putpalette([255, 255, 255, 0, 0, 0] + [0] * 762)
        for x in range(20):
            picture.putpixel((x, x % 8), 1)
        image = BytesIO()
        picture.save(image, format='GIF')
        self.figure = image.getvalue()
        self.spec = {'problem_id': self.pid, 'contest_id': self.cid, 'file': 'p/1684.html',
                     'review_note': 'The exact dated native title and explicit Silver source match this task.', 'issues': []}
        self.repin()

    def repin(self):
        revision = 'f' * 40
        relative = 'inputs/classic-bzoj/repositories/' + revision
        directory = self.output / relative
        blobs = {'p/1684.html': self.html, 'file/1684_0.jpg': self.figure,
                 'list.html': ('<table><tr><td><a href="p/1684.html">1684</a></td><td>' + self.title + '</td></tr></table>').encode()}
        entries = [{'path': path, 'type': 'blob', 'mode': '100644', 'sha': git_blob(body)} for path, body in blobs.items()]

        def tree_sha(rows, parent=''):
            members = sorted(rows, key=lambda r: (r['path'].rsplit('/', 1)[-1] + ('/' if r['type'] == 'tree' else '')).encode())
            body = b''.join(r['mode'].lstrip('0').encode() + b' ' + r['path'].rsplit('/', 1)[-1].encode()
                            + b'\0' + bytes.fromhex(r['sha']) for r in members)
            return hashlib.sha1(b'tree ' + str(len(body)).encode() + b'\0' + body).hexdigest()

        for folder in ('p', 'file'):
            entries.append({'path': folder, 'type': 'tree', 'mode': '040000',
                            'sha': tree_sha([r for r in entries if r['path'].startswith(folder + '/')])})
        root_sha = tree_sha([r for r in entries if '/' not in r['path']])
        commit = {'sha': revision, 'html_url': 'https://github.com/Ruanxingzhi/bzojch/commit/' + revision,
                  'commit': {'tree': {'sha': root_sha}}}
        tree = {'sha': revision, 'truncated': False, 'tree': entries}
        blobs.update({'commit.json': json.dumps(commit).encode(), 'tree.json': json.dumps(tree).encode()})
        for path, body in blobs.items():
            target = directory / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        self.spec['repository'] = {'url': 'https://github.com/Ruanxingzhi/bzojch', 'revision': revision,
            'snapshot_path': relative, **{name + '_sha256': digest(blobs[name]) for name in ('commit.json', 'tree.json', 'list.html')}}

    def selected(self):
        return statement(self.output, self.spec, self.problem, self.contest, self.contests, self.problems)


class ClassicBzojStatementsTests(unittest.TestCase):
    def test_native_git_tree_objects_validate_a_commit_alias_response(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            selected = fixture.selected()
            self.assertEqual(selected['binding']['native_problem_id'], '1684')
            tree = fixture.output / fixture.spec['repository']['snapshot_path'] / 'tree.json'
            payload = json.loads(tree.read_text())
            payload['tree'][0]['sha'] = '0' * 40
            body = json.dumps(payload).encode()
            tree.write_bytes(body)
            fixture.spec['repository']['tree.json_sha256'] = digest(body)
            with self.assertRaisesRegex(ValueError, 'tree objects'):
                fixture.selected()

    def test_dated_edition_and_division_checks_survive_rehashed_native_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            fixture.contest['title'] = 'USACO 2005 November Contest (Silver)'
            fixture.contest['contestLabel'] = 'November'
            with self.assertRaisesRegex(ValueError, 'contest month'):
                fixture.selected()
            fixture.contest['title'] = 'USACO 2005 October Contest (Gold)'
            fixture.contest['contestLabel'] = 'October'
            fixture.contest['category'][-1] = 'Gold Division'
            with self.assertRaisesRegex(ValueError, 'different contest division'):
                fixture.selected()

    def test_native_styles_sample_whitespace_and_misnamed_gif_survive_markdown(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            selected = fixture.selected()
            parsed = BeautifulSoup(selected['markdown'], 'html5lib')
            self.assertEqual(parsed.select_one('pre').get_text(), '\n\t2 3\n\n')
            self.assertEqual(parsed.select_one('span')['style'], 'background-color: rgb(255, 0, 0);')
            asset = selected['assets'][0]
            self.assertTrue(asset['path'].endswith('.gif'))
            self.assertEqual(asset['locator']['literal_src'], '../file/1684_0.jpg')
            self.assertEqual(selected['asset_bytes'][asset['path']], fixture.figure)
            self.assertEqual(parsed.select_one('img')['width'], '80')
            self.assertEqual(parsed.select_one('img')['height'], '14')

    def test_incomplete_native_sections_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            fixture.html = fixture.html.replace(b'<p>Two integers N and D.</p>', b'<p></p>')
            fixture.repin()
            with self.assertRaisesRegex(ValueError, 'complete description'):
                fixture.selected()

    def test_nonopaque_gif_is_not_silently_flattened(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            image = Image.open(BytesIO(fixture.figure))
            body = BytesIO()
            image.save(body, format='GIF', transparency=0)
            fixture.figure = body.getvalue()
            fixture.repin()
            with self.assertRaisesRegex(ValueError, 'alpha-aware'):
                fixture.selected()

    def test_literal_ascii_region_is_exact_and_does_not_rewrite_source_text(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            region = '\n    1   2   3\n    A---B---C\n'
            fixture.html = fixture.html.replace(b'A native fraction statement.',
                                                ('A native fraction statement.' + region + 'End.').encode())
            fixture.repin()
            fixture.spec['literal_layout_reviews'] = [{'text': region, 'sha256': digest(region),
                'review_note': 'Retain the original labeled ASCII line, spaces and newlines.'}]
            selected = fixture.selected()
            parsed = BeautifulSoup(selected['markdown'], 'html5lib')
            self.assertEqual(parsed.select_one('.classic-native-ascii').get_text(), region)
            fixture.spec['literal_layout_reviews'][0]['text'] = region.replace('A---B', 'A--B')
            with self.assertRaisesRegex(ValueError, 'exact original text'):
                fixture.selected()

    def test_special_chinese_calendar_year_retains_the_catalog_season_year(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            old_title = fixture.title
            fixture.title = '[Usaco2007 China]Close Encounter'
            fixture.html = fixture.html.replace(old_title.encode(), fixture.title.encode()).replace(b'<p>Silver</p>', b'<p>Gold</p>')
            fixture.contest.update(title='USACO 2007 Special Chinese Contest (Gold)',
                                   contestLabel='Special Chinese', year='2008')
            fixture.contest['category'][-1] = 'Gold Division'
            fixture.repin()
            selected = fixture.selected()
            self.assertEqual(selected['binding']['calendar_year'], '2007')
            self.assertEqual(fixture.contest['year'], '2008')
            fixture.contest['year'] = '2010'
            with self.assertRaisesRegex(ValueError, 'season years'):
                fixture.selected()

    def test_raster_sections_require_explicit_fingerprinted_review_and_stay_partial(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            fixture.html = fixture.html.replace(b'<p><p>A native fraction statement.</p></p>', b'')
            fixture.html = fixture.html.replace(b'<span style="background-color: rgb(255, 0, 0);">Keep this highlight.</span>', b'')
            fixture.repin()
            with self.assertRaisesRegex(ValueError, 'complete description'):
                fixture.selected()
            fixture.spec['raster_text_review'] = {
                'source_sha256': digest(fixture.html), 'sections': ['题目描述'],
                'native_image_sha256': [digest(fixture.figure)],
                'review_note': 'The native raster is explicitly retained for a separately reviewed description.'}
            selected = fixture.selected()
            self.assertEqual(selected['binding']['raster_text_sections'], ['题目描述'])
            # An image-only description cannot acquire ready Markdown merely
            # by clearing its editable-transcription issue.
            with self.assertRaisesRegex(ValueError, 'editable Markdown'):
                import_task(fixture.output, None, fixture.spec, fixture.contests, fixture.problems)

    def test_earlier_native_sample_label_needs_a_fingerprinted_coverage_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            fixture.html = fixture.html.replace(b'<p>Print the closest fraction.</p>',
                b'<p>Print the closest fraction. Sample Input <img src="../file/1684_0.jpg"/></p>')
            fixture.html = fixture.html.replace(b'<pre>\n\n\t2 3\n\n</pre>', b'<pre></pre>')
            fixture.repin()
            card = BeautifulSoup(fixture.html, 'html5lib').select_one('.card-inner')
            heading = next(h for h in card.select('h3') if h.get_text() == '输出格式')
            nodes = []
            for node in heading.next_siblings:
                if getattr(node, 'name', None) == 'h3':
                    break
                nodes.append(node)
            fixture.spec['raster_text_review'] = {'source_sha256': digest(fixture.html),
                'sections': ['样例输入'], 'native_image_sha256': [digest(fixture.figure)],
                'review_note': 'The earlier original Sample Input label and figure cover the empty mirror heading.',
                'source_section_coverage': {'样例输入': {'native_heading': '输出格式', 'native_label': 'Sample Input',
                    'native_section_HTML_sha256': digest(''.join(str(n) for n in nodes))}}}
            selected = fixture.selected()
            self.assertEqual(selected['binding']['raster_text_sections'], ['样例输入'])
            fixture.spec['raster_text_review']['source_section_coverage']['样例输入']['native_section_HTML_sha256'] = '0' * 64
            with self.assertRaisesRegex(ValueError, 'complete native source section'):
                fixture.selected()

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for native Markdown parsing.')
    def test_z_browser_pdf_keeps_native_dom_samples_and_figure_pixels(self):
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory() as directory:
            fixture = Fixture(Path(directory))
            region = '\n    1   2   3\n    A---B---C\n'
            fixture.html = fixture.html.replace(b'A native fraction statement.',
                                                ('A native fraction statement.' + region + 'End.').encode())
            fixture.repin()
            fixture.spec['literal_layout_reviews'] = [{'text': region, 'sha256': digest(region),
                'review_note': 'The exact native ASCII columns were reviewed.'}]
            with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
                result = import_task(fixture.output, browser, fixture.spec, fixture.contests, fixture.problems)
            self.assertEqual(result['status'], 'checked')
            self.assertEqual(result['geometry']['native_figure_placements_pixel_checked'], 1)
            self.assertGreater(result['sample_characters_position_checked'], 10)
            self.assertGreater(result['literal_ASCII_characters_position_checked'], 10)
            prefix = fixture.output / 'inputs/judge-statements' / fixture.pid / 'statement'
            review = json.loads(prefix.with_suffix('.json').read_text())
            body = prefix.with_suffix('.md').read_text().replace('rgb(255, 0, 0)', 'rgb(0, 0, 0)')
            prefix.with_suffix('.md').write_text(body)
            review['md_sha256'] = digest(body)
            with self.assertRaisesRegex(ValueError, 'native source DOM'):
                validate_review(fixture.output, prefix, review, fixture.problem, fixture.contests, fixture.problems)


if __name__ == '__main__':
    unittest.main()
