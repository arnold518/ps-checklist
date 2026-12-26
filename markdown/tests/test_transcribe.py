"""The comparison must name every fault that the trial of the transcription routine found."""
import json
import tempfile
import unittest
from pathlib import Path

import fitz

from corpus.transcribe import Names, compare_page, listed

LINES = ['Roads', 'There are 105 towns and 20 roads between them.', 'You must find the length of the shortest path to the last town.',
         'Print one number for every test, or the word none when there is no path.']
PAGE = '### Roads\n\n' + ' '.join(LINES[1:]) + '\n\n#### Sample Input 1\n\n```text\n3 7\n1 2 5\n```\n\n#### Sample Output 1\n\n```text\n12\n```\n'
SECOND = 'More rules follow on this page for all of the towns.\n'
SAMPLE = [(300, 'Sample Input 1', 'Sample Output 1'), (316, '3 7', '12'), (332, '1 2 5', '')]


def pdf(foot=(), header='', pages=1):
    document = fitz.open()
    for _ in range(pages):
        page = document.new_page()
        for i, line in enumerate(LINES if page.number == 0 else [SECOND.strip()]):
            page.insert_text((60, 120 + 16 * i), line, fontsize=11)
        for y, left, right in SAMPLE if page.number == 0 else ():
            page.insert_text((60, y), left, fontsize=11)
            page.insert_text((320, y), right, fontsize=11)
        if header:
            page.insert_text((60, 30), header, fontsize=11)
        for y, left, right in foot:
            page.insert_text((60, y), left, fontsize=11)
            page.insert_text((320, y), right, fontsize=11)
    return fitz.open('pdf', document.tobytes())


class CompareTest(unittest.TestCase):
    def found(self, page=PAGE, figures=(), **options):
        with pdf(**options) as document:
            return ' / '.join(compare_page(document, page, list(figures)))

    def test_equal_page(self):
        self.assertEqual(self.found(), '')

    def test_changed_word_number_and_sample(self):
        self.assertIn('the[long]est', self.found(PAGE.replace('shortest', 'longest')))
        self.assertNotEqual(self.found(PAGE.replace('20 roads', '200 roads')), '')
        self.assertIn('sample line not in the PDF: 1 2 6', self.found(PAGE.replace('1 2 5', '1 2 6')))

    def test_missing_sentence(self):
        self.assertIn('only in the PDF', self.found(PAGE.replace(LINES[3], '')))

    def test_power_written_as_a_number(self):
        self.assertIn('raised or lowered only on the page', self.found(PAGE.replace('105 towns', '$10^5$ towns')))

    def test_sample_at_the_foot_of_the_page(self):
        page = PAGE.replace('\n#### Sample Input 1', SECOND + '\n#### Sample Input 1')
        found = self.found(page, foot=[(780, 'Sample Input 2', 'Sample Output 2'), (796, '44 45 46', '9871')], header='Winter Contest', pages=2)
        self.assertRegex(found, '44 ?45 ?46')
        self.assertIn('9871', found)

    def test_header_is_listed(self):
        self.assertIn('margin text that is not on the page: Winter Contest', self.found(
            PAGE.replace('\n#### Sample Input 1', SECOND + '\n#### Sample Input 1'), header='Winter Contest', pages=2))

    def test_text_inside_a_figure(self):
        page = PAGE.replace(LINES[2], '![x](figure:0)')
        found = self.found(page, [{'page': 1, 'box': [50, 140, 500, 157]}])
        self.assertIn('text inside a figure on page 1: You must find', found)

    def test_title_without_a_sample(self):
        self.assertIn('nothing follows the title "Sample Output 1"', self.found(PAGE.replace('```text\n12\n```\n', '')))


class FakePage:
    """A page of a PDF whose letters have only the numbers that they have in the font."""
    def __init__(self, chars, font='TimesNewRomanPSMT'):
        self.trace = [{'font': font, 'chars': [(code, glyph, (10 * i, 0), None) for i, (code, glyph) in enumerate(chars)]}]

    def get_texttrace(self):
        return self.trace

    def get_fonts(self, full):
        return []


class NamesTest(unittest.TestCase):
    def read(self, *page):
        page = FakePage(*page)
        found = Names([page]).page(page)
        return [found.get((10 * i, 0)) for i in range(len(page.trace[0]['chars']))]

    def test_letters_without_names(self):
        self.assertEqual(self.read([(0xFFFD, 55), (0xFFFD, 85), (0xFFFD, 72), (0xFFFD, 72), (0xFFFD, 182)]), list('Tree’'))
        self.assertEqual(self.read([(0xFFFD, 1866), (0xFFFD, 3409), (0xFFFD, 884)], 'CambriaMath'), list('n≤2'))

    def test_tex_font_under_another_name(self):
        page = FakePage([(ord(c), 0) for c in '·28A'], "Ribbit's CMSY10")
        self.assertEqual([Names([page]).page(page).get((10 * i, 0, c)) for i, c in enumerate('·28A')], ['≤', '∈', '∀', None])

    def test_font_with_other_numbers(self):
        self.assertEqual(self.read([(ord('T'), 7), (0xFFFD, 72)]), [None, None])


class ListedTest(unittest.TestCase):
    def test_problems_of_a_list(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'manifest.json').write_text(json.dumps({'problems': {'a': {'n': 1}, 'b': {'n': 2}}}))
            (folder / 'list.json').write_text(json.dumps([{'problem_id': 'b', 'faults': ['lost sample']}]))
            self.assertEqual(listed(folder, folder / 'list.json'), [('b', ['lost sample'], {'n': 2})])


if __name__ == '__main__':
    unittest.main()
