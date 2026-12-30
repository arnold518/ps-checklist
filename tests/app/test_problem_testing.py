"""Stored samples, types and graders: access rules on real PostgreSQL, and how they are read."""

import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from crawler.admin import AdminFetchService
from crawler.contracts import FetchRequest
from catalog import collect_testing
from scripts import upload_testing
import test_deployment_storage as deployment
import test_storage as foundation

A, P = deployment.A, deployment.P
HIDDEN = foundation.identity(998)


def value(*pairs):
    return "'" + json.dumps([{'input': given, 'output': expected} for given, expected in pairs]) + "'::jsonb"


def save(data, source='judge', problem=P, part='samples'):
    return f"SELECT public.save_problem_testing('{problem}','{part}',{data},'{source}');"


READ = f"SELECT public.problem_testing(ARRAY['{P}']::uuid[]);"
AS_USER = 'SET LOCAL ROLE authenticated;'


class SampleStorageTests(unittest.TestCase):
    execute = classmethod(foundation.StorageTests.execute.__func__)
    remove_container = classmethod(foundation.StorageTests.remove_container.__func__)
    setUpClass = classmethod(foundation.StorageTests.setUpClass.__func__)
    records = classmethod(deployment.DeploymentStorageTests.records.__func__)

    def lines(self, sql, role='service_role'):
        return self.execute(sql, role=role, user=A).stdout.strip().splitlines()

    def denied(self, sql, role='service_role'):
        self.assertNotEqual(self.execute(sql, role=role, user=A, check=False).returncode, 0)

    def test_a_less_trusted_source_never_replaces_a_more_trusted_one(self):
        judge, collected, manual = value(('1', 'judge')), value(('1', 'collected')), value(('1', 'manual'))
        lines = self.lines(save(judge) + save(judge) + save(collected, 'collected') + save(judge)
                           + save(manual, 'manual') + save(collected, 'collected') + AS_USER + READ)
        self.assertEqual(lines[:6], ['t', 'f', 't', 'f', 't', 'f'])
        found = json.loads(lines[6])[P]['samples']
        self.assertEqual((found['source'], found['data']), ('manual', [{'input': '1', 'output': 'manual'}]))

    def test_users_read_published_problems_and_never_write(self):
        self.assertEqual(self.lines(READ, 'authenticated'), ['{}'])
        self.denied(READ, 'anon')
        self.denied(save(value(('1', '2'))), 'authenticated')
        self.denied(f"INSERT INTO catalog.problem_testing VALUES('{P}','samples',{value(('1', '2'))},'manual');", 'authenticated')
        self.denied(f"SELECT public.problem_judge_links('{P}');", 'authenticated')
        hidden = f"INSERT INTO catalog.problems(id,is_public) VALUES('{HIDDEN}',false);" + save(value(('1', '2')), problem=HIDDEN)
        self.assertEqual(self.lines(hidden + AS_USER + READ.replace(P, HIDDEN))[-1], '{}')
        self.assertEqual(self.lines(hidden + f"SELECT public.problem_judge_links('{HIDDEN}') IS NULL;")[-1], 't')
        self.assertIn('link', self.lines(f"SELECT payload::text FROM catalog.problems WHERE id='{P}';")[-1])
        self.assertTrue(self.lines(f"SELECT jsonb_typeof(public.problem_judge_links('{P}'));")[-1] == 'object')

    def test_sample_rules(self):
        self.lines(save(value(('1', None))))
        for bad in ["'[]'::jsonb", "'{}'::jsonb", "'[1]'::jsonb", "'[{\"output\":\"1\"}]'::jsonb", "'[{\"input\":\"1\"}]'::jsonb",
                    "'[{\"input\":\"1\",\"output\":\"1\",\"more\":1}]'::jsonb", 'NULL', value(*[('1', '1')] * 51),
                    value(('x' * 1048576, '1'))]:
            self.denied(save(bad))
        self.denied(save(value(('1', '2')), 'other'))
        self.denied('SELECT public.problem_testing(NULL);')

    def test_type_and_grader_rules(self):
        def text(data):
            return f"'{json.dumps(data)}'::jsonb"
        whole = {'kind': 'grader', 'specialJudge': True, 'tolerance': 1e-9, 'timeMs': 1000, 'memoryMb': 256}
        files = [{'name': 'grader.cpp', 'text': 'int main() {}\n'}, {'name': 'fish.h', 'text': '\n'}]
        lines = self.lines(save(text(whole), part='type') + save(text(files), 'collected', part='grader') + AS_USER + READ)
        found = json.loads(lines[-1])[P]
        self.assertEqual((found['type']['data'], found['grader']['data'], 'samples' in found), (whole, files, False))
        for bad in ({}, [], {'kind': 'other'}, {'kind': None}, {'specialJudge': 'yes'}, {'tolerance': 2}, {'tolerance': 0},
                    {'timeMs': 0}, {'timeMs': 1.5}, {'memoryMb': '256'}, {'more': 1}):
            self.denied(save(text(bad), part='type'))
        for bad in ([], [{'name': '../grader.cpp', 'text': 'x'}], {'name': 'a.cpp', 'text': 'x'}):
            self.denied(save(text(bad), part='grader'))
        self.denied(save(text(whole), part='other'))

    def test_upload_replaces_collected_rows_and_keeps_the_others(self):
        other = foundation.identity(997)
        begin = (f"INSERT INTO catalog.problems(id,is_public) VALUES('{HIDDEN}',false),('{other}',false);"
                 + save(value(('old', 'old')), 'collected') + save(value(('stale', 'stale')), 'collected', HIDDEN)
                 + save(value(('mine', 'mine')), 'manual', other))
        samples = [{'input': "it's\\n\n", 'output': '새\n'}]
        problems = {P: {'samples': samples, 'type': {'kind': 'batch'}}, other: {'samples': [{'input': '1', 'output': '1'}]}}
        staged = upload_testing.staged(problems).removeprefix('BEGIN;')
        lines = self.lines(begin + staged + upload_testing.COMPARE_SQL + upload_testing.APPLY_SQL
                           + "SELECT problem_id,part,source,data FROM catalog.problem_testing ORDER BY 1,2;"
                           + upload_testing.COMPARE_SQL, None)
        first, last = lines[:lines.index(next(line for line in lines if line.startswith(P)))], lines[-3:]
        self.assertEqual(set(line for line in first if line.startswith(('samples|', 'type|'))),
                         {'samples|kept, corrected by hand|1', 'samples|to replace|1',
                          'samples|to remove, no longer found|1', 'type|new|1'})
        self.assertEqual(last, ['samples|kept, corrected by hand|1', 'samples|unchanged|1', 'type|unchanged|1'])
        rows = {tuple(row.split('|')[:2]): row.split('|')[2:] for row in lines if row.count('|') == 3}
        self.assertEqual({key: row[0] for key, row in rows.items()},
                         {(P, 'samples'): 'collected', (P, 'type'): 'collected', (other, 'samples'): 'manual'})
        self.assertEqual(json.loads(rows[P, 'samples'][1]), samples)

    def test_the_catalog_query_includes_boj_links(self):
        links = json.loads(self.lines(upload_testing.CATALOG_SQL, None)[-1])
        self.assertIsInstance(links[P], dict)


class JudgePageTests(unittest.TestCase):
    def test_the_crawler_accepts_every_request_the_api_builds(self):
        for case in json.loads((foundation.ROOT / 'tests/fixtures/sample_pages.json').read_text()):
            for request in case['requests']:
                parsed = FetchRequest.parse(f"/fetch/{request['source']}/problem", {'url': request['url']})
                self.assertEqual(AdminFetchService.decode_request(request), parsed)


def page(body, editorial=''):
    return f'---\nid: x\n---\n\n# Title\n\n## Statement\n\n{body}\n\n## Editorial\n\n{editorial}'


def code(text):
    return f'```text\n{text}\n```\n\n'


class LibraryReaderTests(unittest.TestCase):
    def read(self, body, editorial=''):
        found = upload_testing.read_statement(upload_testing.statement_of(page(body, editorial)))
        return found and [(item['input'], item['output']) for item in found]

    def test_headings(self):
        body = '#### Input\n\nTwo numbers.\n\n#### Output\n\nTheir sum.\n\n'
        for number in (1, 2):
            body += f'#### Sample Input {number}\n\n' + code(f'{number} 1') + f'#### Sample Output {number}\n\n' + code(number + 1)
        body += '#### Explanation of sample 2\n\n' + code('2 + 1')
        self.assertEqual(self.read(body, '#### Sample Input 3\n\n' + code('no')), [('1 1\n', '2\n'), ('2 1\n', '3\n')])
        self.assertEqual(self.read('### Examples\n\n' + ('#### Input\n\n' + code(1) + '#### Output\n\n' + code(2)) * 2),
                         [('1\n', '2\n')] * 2)

    def test_other_labels(self):
        self.assertEqual(self.read('#### Sample input and output\n\n`a.in`\n\n' + code(1) + '`a.out`\n\n' + code(2)), [('1\n', '2\n')])
        self.assertEqual(self.read('#### Sample Input\n\n' + code(1) + '#### Output for the Sample Input\n\n' + code(2)), [('1\n', '2\n')])
        self.assertEqual(self.read('#### Example\n\n**For an example input**\n\n' + code(1)
                                   + '**the correct answer is:**\n\n' + code(2)), [('1\n', '2\n')])
        self.assertEqual(self.read('```\nINPUT FORMAT:\n\n* Line 1: N\n\nSAMPLE INPUT (file a.in):\n\n1\n2\n\nOUTPUT FORMAT:\n\n'
                                   '* Line 1: N\n\nSAMPLE OUTPUT (file a.out):\n\n3\n\n*********\n```'), [('1\n2\n', '3\n')])

        self.assertEqual(self.read('```\nSAMPLE INPUT:\n\n1 2\n\nOUTPUT: (file a.out)\n\nThe sum.\n\nSAMPLE OUTPUT:\n\n3\n```'), [('1 2\n', '3\n')])
        self.assertEqual(self.read('#### Sample Input 1\n\n' + code(1) + '#### Sample Output 1\n\n' + code(2)
                                   + '**Comment**\n\n' + code(3)), [('1\n', '2\n')])

    def test_tables(self):
        row = '<tr><td><pre>1 &lt; 2<br>3</pre></td><td><pre>4</pre></td></tr>'
        self.assertEqual(self.read(f'**Sample.**\n\n<table><tr><th>A.IN</th><th>A.OUT</th></tr>{row}{row}</table>'),
                         [('1 < 2\n3\n', '4\n')] * 2)
        inline = '<table><tr><td>Sample input 1<pre>1</pre></td><td>Sample output 1<pre>2</pre></td></tr></table>'
        self.assertEqual(self.read('#### Samples\n\n' + inline), [('1\n', '2\n')])
        self.assertEqual(self.read(inline + 'Text.\n\n<table><tr><td>For example</td></tr></table>'), [('1\n', '2\n')])

    def test_html_and_indented_code(self):
        self.assertEqual(self.read('<div>&#10;<h3 class="a">Examples</h3>&#10;<h4>Input 1</h4>&#10;<pre><code>1 &lt;</code></pre>&#10;'
                                   '<h4>Output 1</h4>&#10;<pre><code>2</code></pre></div>'), [('1 <\n', '2\n')])
        self.assertEqual(self.read('#### SAMPLE INPUT:\n\n    a b\n      c\n\n#### SAMPLE OUTPUT:\n\n    d\n\nText.'), [('a b\n  c\n', 'd\n')])
        self.assertEqual(self.read('<pre>INPUT FORMAT:&#10;&#10;SAMPLE INPUT (file a.in):&#10;&#10;1&#10;&#10;OUTPUT FORMAT:&#10;&#10;x&#10;&#10;'
                                   'SAMPLE OUTPUT (file a.out):&#10;&#10;2&#10;&#10;OUTPUT DETAILS:&#10;&#10;y</pre>'), [('1\n', '2\n')])

    def test_unclear_pages_give_nothing(self):
        one = '#### Sample Input\n\n' + code(1)
        for body in ('Only text.', one, one + '#### Sample Output\n\n' + code(2) + code(3),
                     '#### Sample Output\n\n' + code(2) + one, one + '#### Sample Output\n\n' + code(''),
                     'Flush the output after each query.\n\n' + one + '#### Sample Output\n\n' + code(2),
                     '**Sample.**\n\n<table><tr><td><pre>1</pre></td><td><pre>2</pre></td></tr></table>'):
            self.assertIsNone(self.read(body), body)

    def test_only_problem_pages_are_read(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            with self.assertRaisesRegex(ValueError, 'Build the library first'):
                upload_testing.read_all({P: {}}, folder, folder, [])
            good = page('#### Sample Input\n\n' + code(1) + '#### Sample Output\n\n' + code(2))
            for name in (P, HIDDEN, 'README'):
                (folder / (name + '.md')).write_text(good if name != HIDDEN else page('Nothing.'))
            found = upload_testing.read_all({P: {}, HIDDEN: {}, foundation.identity(996): {}}, folder, folder, [])
        self.assertEqual(found, {P: {'samples': [{'input': '1\n', 'output': '2\n'}], 'type': {'kind': 'batch'}}})


class TypeTests(unittest.TestCase):
    def test_statements(self):
        for text, expected in {
            'Print the sum.': {},
            'If there are multiple solutions, output any of them.': {'specialJudge': True},
            'If there are several ways, print the smallest. Any order of input is possible.': {},
            'Your answer is accepted if its absolute or relative error does not exceed $10^{-6}$.': {'tolerance': 1e-6},
            'An absolute error of at most 0.001 is accepted.': {'tolerance': 1e-3},
            'The error is at most $10^{-6}$ in part 1.\n\nThe error is at most $10^{-9}$ in part 2.': {},
            'The margin error $L$ ($0 \\leq L \\leq 10^9$) is given.': {},
            'Flush the output after each query.': {'kind': 'interactive'},
            '**Time limit:** 2.5 seconds  \n**Memory limit:** 1 GB': {'timeMs': 2500, 'memoryMb': 1024},
            '| Time limit: | 500 ms |': {'timeMs': 500},
            'Time limit: 1 second (C++)\n\nTime limit: 2 seconds (Java)': {},
        }.items():
            self.assertEqual(upload_testing.text_type(text), expected, text)

    def test_judge_labels_come_before_the_statement(self):
        def kind(text='', labels=None, page=None):
            return upload_testing.one_problem(text, labels, page, Path('.')).get('type')
        flush = 'Flush the output after each query.'
        self.assertIsNone(kind())
        self.assertEqual(kind(flush), {'kind': 'interactive'})
        self.assertEqual(kind(flush, {'함수 구현'}), {'kind': 'grader', 'specialJudge': False})
        self.assertEqual(kind('', {'함수 구현', '인터랙티브', '투 스텝'})['kind'], 'communication')
        self.assertEqual(kind('', {'함수 구현', '인터랙티브'})['kind'], 'interactive')
        self.assertEqual(kind('', {'스페셜 저지'}), {'kind': 'batch', 'specialJudge': True})
        self.assertEqual(kind('', {'채점 준비 중'}), {'kind': 'batch'})
        self.assertEqual(kind('If there are many answers, print any of them.', {'다국어'}), {'kind': 'batch', 'specialJudge': True})
        page = {'packages': [], 'taskMode': 'batch', 'sourceFlags': ['Batch'],
                'limits': {'timeMs': 2000, 'memory': {'value': 1, 'unit': 'GiB'}}}
        self.assertEqual(kind('', None, page), {'kind': 'batch', 'timeMs': 2000, 'memoryMb': 1024})
        self.assertEqual(kind('The sample grader reads the input.', None, page)['kind'], 'grader')
        command = {'compilationCommands': [{'command': 'g++ -o fish fish.cpp grader.cpp fish.h'}]}
        self.assertEqual(kind('', None, {**page, 'submission': command})['kind'], 'grader')
        self.assertEqual(kind('', None, {**page, 'taskMode': 'interactive', 'sourceFlags': ['Interactive', 'Communication']})['kind'],
                         'communication')


class PackageTests(unittest.TestCase):
    def package(self, files):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with zipfile.ZipFile(folder / 'a.zip', 'w') as package:
            for name, text in files.items():
                package.writestr(name, text)
        files = upload_testing.package_files(folder / 'a.zip')
        grader, samples = upload_testing.package_grader(files), upload_testing.package_samples(files)
        return grader and [item['name'] for item in grader], samples and [(item['input'], item['output']) for item in samples]

    def test_graders(self):
        main, solve = '#include "fish.h"\nint main() { return fish(); }', '#include "fish.h"\nint fish() { return 0; }'
        def names(files):
            return self.package(files)[0]
        both = {f'{place}/{name}': text for place in ('c', 'cpp', 'java')
                for name, text in (('grader.' + place, main), ('fish.h', 'int fish();'), ('fish.' + place, solve))}
        self.assertEqual(names(both), ['fish.cpp', 'fish.h', 'grader.cpp'])
        # Packages have many names for the same roles.
        for grader, example in (('stub.cpp', 'fish.cpp'), ('sample_grader.cpp', 'fish_sample.cpp'), ('fishgrader.cpp', 'fish.cpp'),
                                ('grader.c', 'fish.cpp')):
            self.assertEqual(names({'a/' + grader: main, 'a/' + example: solve, 'a/fish.h': 'int fish();'}),
                             ['fish.cpp', 'fish.h', 'grader.cpp'], grader)
        self.assertEqual(names({'grader.cpp': '#include "graderlib.c"\nint main() {}', 'grader.c': main, 'graderlib.c': 'x', 'fish.cpp': solve,
                                'fish.c': solve, 'fish.pas': 'x'}), ['fish.cpp', 'grader.cpp', 'graderlib.c'])
        self.assertEqual(names({'grader.cpp': main, 'Alice.cpp': 'x', 'Bob.cpp': 'x', 'Alicelib.h': 'x'}),
                         ['Alice.cpp', 'Alicelib.h', 'Bob.cpp', 'grader.cpp'])
        self.assertEqual(names({'c/libmean.c': 'x', 'c/libmean.h': 'x', 'pas/libmean.pas': 'x'}), ['libmean.c', 'libmean.h'])
        self.assertEqual(names({'huntlib-public.cpp': '// for main()\n', 'huntlib.h': 'x'}), ['huntlib.cpp', 'huntlib.h'])
        self.assertIsNone(names({'sample-in-01.txt': '1'}))
        for unclear in ({'sol.cpp': 'int main() {}'}, {'fish.h': 'x'}, {'grader-a.cpp': main, 'grader-b.cpp': main, 'fish.cpp': solve}):
            with self.assertRaises(ValueError):
                names(unclear)

    def test_graders_that_do_not_compile_are_left_out(self):
        def grader(**files):
            return {'grader': [{'name': name.replace('_', '.'), 'text': text} for name, text in files.items()], 'type': {'kind': 'grader'}}
        problems = {'good': grader(grader_cpp='int fish();\nint main() { return fish(); }', fish_cpp='int fish() { return 0; }'),
                    'bad': grader(grader_cpp='int fish();\nint main() { return fish(); }', fish_cpp='int f() { return 0; }'),
                    'library': grader(lib_c='int mean(void) { return 1; }', lib_h='int mean(void);')}
        unclear = []
        upload_testing.check_graders(problems, unclear)
        self.assertEqual({key: 'grader' in parts for key, parts in problems.items()}, {'good': True, 'bad': False, 'library': True})
        self.assertEqual([key for key, error in unclear], ['bad'])

    def test_samples(self):
        self.assertEqual(self.package({'a/sample-10-in.txt': 'x', 'a/sample-10-out.txt': 'y', 'a/sample-02-in.txt': '1\r\n',
                                       'a/sample-02-out.txt': '2\n'})[1], [('1\n', '2\n'), ('x', 'y')])
        self.assertEqual(self.package({'sample-in-01.txt': '1', 'sample-out-01.txt': '2', 'examples/01.in': '3', 'examples/01.out': '4',
                                       'grader.in.1': '5', 'grader.expect.1': '6'})[1], [('3', '4'), ('5', '6'), ('1', '2')])
        self.assertEqual(self.package({'sample-01.txt': '1', 'compile.sh': 'x', 'input.txt': '2'})[1], [('2', None), ('1', None)])
        self.assertEqual(self.package({'examples/01': '1', 'examples/01.a': '2', 'examples/02': '3'})[1], [('1', '2')])
        self.assertEqual(self.package({'d/in/sample-01.txt': '1', 'd/out/sample-01.txt': '2', 'd/input_02.txt': '9'})[1], [('1', '2')])
        self.assertIsNone(self.package({'readme.txt': 'x', 'constrains.txt': 'x', 'in/05.txt': 'x'})[1])


class CollectTests(unittest.TestCase):
    def test_pages_and_packages(self):
        catalog = {'contests': [{'link': {'boj': 'https://acmicpc.net/category/detail/1'}}, {'link': {'boj': 'https://acmicpc.net/category/2'}},
                                {'link': {}}],
                   'problems': [{'link': {'ojuz': 'https://oj.uz/problem/view/A'}}] * 2 + [{'link': {'ojuz': None}}]}
        self.assertEqual(collect_testing.catalog_pages(catalog), [('boj', 'contest', 'https://acmicpc.net/category/detail/1'),
                                                                  ('ojuz', 'problem', 'https://oj.uz/problem/view/A')])
        links = ['https://static.oj.uz/a.ZIP', 'https://static.oj.uz/a.pdf', 'http://static.oj.uz/b.zip', 'https://example.com/c.zip']
        self.assertEqual(collect_testing.package_links({'materials': [{'url': link} for link in links]}), links[:1])


if __name__ == '__main__':
    unittest.main()
