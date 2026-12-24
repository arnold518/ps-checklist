"""Regressions for sections that look ready but lack usable content."""
from pathlib import Path
import tempfile
import unittest

from bs4 import BeautifulSoup

from corpus.export_problem_corpus import NO_STATEMENT, body_sha256, make_problem, split_problem
from corpus.sources.import_usaco_corpus_html import misread_source, source_markup
from corpus.problem_corpus_content import ONLY_REFERENCE, WRONG_ENCODING, content_issues

LIMITS_ONLY = '''## F. Tilting Tiles

**time limit per test**  
3 seconds

**memory limit per test**  
1024 megabytes

**input**  
standard input

**output**  
standard output

### Examples

#### Input

```
this sample text is long enough to look like a statement if it were counted
```

#### Output

```
yes
```
'''
STATEMENT = LIMITS_ONLY.replace('### Examples', 'You found a weird puzzle in a box with old toys in your attic. '
                                                'Determine whether a sequence of tilts exists.\n\n### Examples')


class ContentIssueTests(unittest.TestCase):
    def test_limits_and_samples_are_not_a_statement(self):
        self.assertEqual(content_issues('statement', LIMITS_ONLY), [NO_STATEMENT])
        self.assertEqual(content_issues('statement', STATEMENT), [])

    def test_a_preformatted_statement_counts(self):
        text = 'A herd of cows stands in a line and wants to be sorted by height before dinner time.'
        for body in (f'<pre>{text}</pre>', f'```\n{text}\n```'):
            self.assertEqual(content_issues('statement', body), [])

    def test_pointer_only_editorials_are_not_complete(self):
        for body in ('See the analysis for the gold version of this same problem.\n',
                     '**Solution Notes:** See the notes for the gold-level bookshelf problem.\n',
                     '[Editorial](https://example.org/solution)\n'):
            self.assertEqual(content_issues('editorial', body), [ONLY_REFERENCE], body)
        for body in ('Use a segment tree.\n', '<svg><path d=""/></svg>\n', '```cpp\nint main() {}\n```\n',
                     'See the analysis for the gold version. Here, simulate every start instead.\n'):
            self.assertEqual(content_issues('editorial', body), [], body)

    def test_wrongly_decoded_utf8_is_reported(self):
        for text in ('Bessie’s', '1 – 2', '$N−1$', 'naïve'):
            broken = text.encode().decode('cp1252')
            self.assertEqual(content_issues('editorial', broken), [WRONG_ENCODING], broken)
            self.assertEqual(content_issues('editorial', text), [])
        self.assertEqual(content_issues('editorial', 'Um grão, São Paulo, Ångström, “â” ' * 3), [])


class SourceMarkupTests(unittest.TestCase):
    def test_utf8_is_not_guessed_as_windows_1252(self):
        body = '<p>Farmer John’s cows</p>'.encode()
        self.assertEqual(BeautifulSoup(source_markup(body), 'html.parser').get_text(), 'Farmer John’s cows')
        legacy = '<p>Farmer John’s cows</p>'.encode('cp1252')
        self.assertEqual(source_markup(legacy), legacy)

    def test_bare_entity_names_follow_the_html_standard(self):
        body = b'<pre>scanf("%d", &order[i]); a &lt b &times c</pre><script>f("?page=1&order=2")</script>'
        markup = source_markup(body)
        self.assertIn('?page=1&order=2', markup)
        self.assertEqual(BeautifulSoup(markup, 'html.parser').pre.get_text(),
                         'scanf("%d", &order[i]); a < b × c')
        self.assertTrue(misread_source(body))
        self.assertFalse(misread_source(b'<pre>a &lt; b &amp;&amp; c</pre>'))


class IncompletePageTests(unittest.TestCase):
    def build(self, directory, body, method, url, review=None):
        source = {'url': url, 'source_sha256': url[-1] * 64, 'method': method}
        if review:
            source['transcription_review'] = review
        sections = {role: {'status': 'missing', 'language': None, 'representation': None, 'sources': [],
                           'assets': [], 'issues': []} for role in ('statement', 'editorial')}
        sections['statement'].update(status='ready', sources=[source], generated_sha256=body_sha256(body))
        problem = {'id': 'p', 'title': 'T', 'link': {}}
        make_problem(directory, problem, [], sections, {'statement': body, 'editorial': ''}, {'statement'}, {})
        return split_problem((directory / 'problems/p.md').read_text(), 'p')

    def test_transcription_replaces_only_an_unedited_page_without_text(self):
        for first, edit, replaced in ((LIMITS_ONLY, '', True), (LIMITS_ONLY, 'My note.\n', False),
                                      (STATEMENT, '', False)):
            with tempfile.TemporaryDirectory() as name:
                directory = Path(name)
                self.build(directory, first, 'html', 'https://a.example/1')
                path = directory / 'problems/p.md'
                path.write_text(path.read_text().replace('#### Output\n', f'#### Output\n{edit}'))
                metadata, _, bodies = self.build(directory, 'The transcribed statement.\n', 'manual',
                                                 'https://b.example/2', {'path': 'x.json'})
                self.assertEqual('transcribed' in bodies['statement'], replaced)
                self.assertEqual(metadata['statement']['sources'][0]['method'], 'manual' if replaced else 'html')


if __name__ == '__main__':
    unittest.main()
