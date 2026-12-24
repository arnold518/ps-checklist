"""The automatic PDF conversion must be exact or say why it is not."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import tempfile
import unittest

import fitz

from scripts.convert_corpus_pdfs import english, section_reasons
from scripts.export_problem_corpus import CONVERTED, Pdf, PdfStore, section_transcription
from scripts.problem_corpus_tex_pdf import convert

TEXT = ['There are many towns in the country and each of them has a number.',
        'You are given the roads between the towns and you must find the length',
        'of the shortest path from the first town to the last one of them.']
PID = '00000000-0000-4000-8000-000000000001'


class Paper:
    """A small task PDF set in the fonts that LaTeX papers use."""
    def __init__(self):
        self.document = fitz.open()
        self.page = self.document.new_page(width=595, height=842)
        for name in ('tiro', 'tibo', 'cour'):
            self.page.insert_font(fontname='x' + name, fontbuffer=fitz.Font(name).buffer)
        self.write(72, 100, 'Problem A. Shortest Road', 17, 'xtibo')
        self.lines(TEXT, 140)

    def write(self, x, y, text, size=11, font='xtiro'):
        self.page.insert_text((x, y), text, fontsize=size, fontname=font)

    def lines(self, lines, y):
        for number, line in enumerate(lines):
            self.write(72, y + 13.5 * number, line)


class ConversionTest(unittest.TestCase):
    def test_paragraph_and_heading(self):
        result = convert(Paper().document)
        self.assertEqual(result.reasons, Counter())
        self.assertIn('Problem A. Shortest Road', result.blocks[0])
        self.assertEqual(result.blocks[1], ' '.join(TEXT))

    def test_superscript(self):
        paper = Paper()
        paper.write(72, 210, 'The number of towns is at most 10')
        width = fitz.Font('tiro').text_length('The number of towns is at most 10', 11)
        paper.write(72 + width, 206, '5', 7.5)
        paper.write(76 + width, 210, ' in each of the tests that you will be given.')
        result = convert(paper.document)
        self.assertEqual(result.reasons, Counter())
        self.assertRegex(result.markdown, r'at most \$10\^\{?5\}?\$ in each')

    def test_figure_is_reported_with_its_place(self):
        paper = Paper()
        pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 40), False)
        pixels.clear_with(90)
        paper.page.insert_image(fitz.Rect(200, 220, 380, 340), pixmap=pixels)
        paper.lines(TEXT, 380)
        result = convert(paper.document)
        self.assertEqual(result.reasons, Counter())
        self.assertEqual([figure['page'] for figure in result.figures], [1])
        self.assertEqual(result.blocks[2], '![Figure 1](figure:0)')

    def test_border_lines_are_not_figures(self):
        paper = Paper()
        paper.page.draw_rect(fitz.Rect(72, 600, 523, 600.4), fill=(0, 0, 0), color=None)
        self.assertEqual(convert(paper.document).figures, [])

    def test_unknown_font_is_queued(self):
        document = fitz.open()
        page = document.new_page()
        for number, line in enumerate(TEXT * 2):
            page.insert_text((72, 100 + 14 * number), line, fontname='helv')
        self.assertIn('Not a LaTeX PDF', convert(document).reasons)

    def test_page_without_text_is_queued(self):
        document = fitz.open()
        document.new_page()
        self.assertIn('No usable text layer', convert(document).reasons)


class SectionTest(unittest.TestCase):
    def test_language(self):
        self.assertTrue(english(' '.join(TEXT)))
        self.assertFalse(english('Es gibt viele Orte im Land und jeder von ihnen hat eine Nummer. '
                                 'Finde den kürzesten Weg vom ersten Ort zum letzten Ort im ganzen Land.'))

    def test_wrong_title_is_queued(self):
        result = convert(Paper().document)
        self.assertEqual(section_reasons('statement', 'Shortest Road', result, 1), Counter())
        self.assertIn('Title differs from the catalog', section_reasons('statement', 'Longest Road', result, 1))
        self.assertEqual(section_reasons('statement', '가장 짧은 길', result, 1), Counter())


class ProvenanceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.output = Path(folder.name)
        self.reviewed = self.output / 'reviewed'
        path = self.output / 'task.pdf'
        Paper().document.save(path)
        self.pdf = Pdf(hashlib.sha256(path.read_bytes()).hexdigest(), path, 'archived')
        self.source = {'url': 'https://example.com/task.pdf', 'contest_id': 'c', 'locator': None,
                       'source_sha256': self.pdf.digest}
        self.store = PdfStore(self.output, self.output, {})

    def save(self, root, body, **fields):
        folder = root / 'problems'
        folder.mkdir(parents=True, exist_ok=True)
        record = {'schema_version': 1, 'problem_id': PID, 'role': 'statement', 'status': 'ready',
                  'language': 'en', 'task_mode': None, 'pdf_sha256': self.pdf.digest, 'source': self.source,
                  'markdown_sha256': hashlib.sha256(body.encode()).hexdigest(), 'assets': [], 'issues': [],
                  'review_notes': 'Test.', **fields}
        (folder / f'{PID}.statement.md').write_text(body)
        (folder / f'{PID}.statement.json').write_text(json.dumps(record))

    def read(self):
        return section_transcription(self.reviewed, self.store, PID, 'statement', self.pdf, self.source)

    def test_conversion_is_not_called_a_review(self):
        self.assertIsNone(self.read())
        self.save(self.output / 'conversions', ' '.join(TEXT) + '\n',
                  converter={'name': 'convert_corpus_pdfs', 'version': '1'}, converted_pdf_pages=[1])
        self.assertEqual(self.read()['source']['method'], CONVERTED)
        self.save(self.reviewed, 'Reviewed. ' + ' '.join(TEXT) + '\n', reviewed_pdf_pages=[1])
        self.assertEqual(self.read()['source']['method'], 'manual')

    def test_conversion_may_not_claim_reviewed_pages(self):
        self.save(self.output / 'conversions', ' '.join(TEXT) + '\n',
                  converter={'name': 'convert_corpus_pdfs', 'version': '1'},
                  converted_pdf_pages=[1], reviewed_pdf_pages=[1])
        with self.assertRaises(ValueError):
            self.read()


if __name__ == '__main__':
    unittest.main()
