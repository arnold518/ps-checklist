"""Linked sources require exact publication, image and final-task evidence."""
import copy
import html
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from PIL import Image
import fitz

from corpus.sources.linked_corpus_markdown import (
    FORMAT, ast, check_math_geometry, digest, document_html, html_projections, markdown, nodes,
    publication, publication_directory, repair_named_destinations, source_projection,
)
from corpus.sources.published_corpus_pdfs import git_blob


class LinkedMarkdown(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.directory = self.output / 'incoming'
        self.directory.mkdir()
        self.pid = '11111111-1111-4111-8111-111111111111'
        self.cid = '22222222-2222-4222-8222-222222222222'
        lineup = ['33333333-3333-4333-8333-333333333333', '44444444-4444-4444-8444-444444444444', self.pid]
        self.url = 'https://hackmd.io/' + 'a' * 22
        self.judge = 'https://oj.uz/problem/view/BOI14_postmen'
        self.original = ('# Graph notes\n\nBefore[^1] and $N$.\n\n```python\n\tkeep  spaces\n```\n\n'
                         '![image](https://hackmd.io/_uploads/figure.png)\n\n'
                         '[Task](' + self.judge + ')\n\n[^1]: Final note.\n').encode()
        self.page = ('<div id="doc">' + html.escape(self.original.decode()) + '</div>').encode()
        image = io.BytesIO()
        Image.new('RGB', (3, 2), (20, 80, 160)).save(image, format='PNG')
        image = image.getvalue()
        name = 'assets/' + digest(image) + '.png'
        (self.directory / 'assets').mkdir()
        (self.directory / name).write_bytes(image)
        self.source = {
            'binding_format': FORMAT, 'problem_id': self.pid, 'contest_id': self.cid, 'role': 'editorial',
            'repository_url': 'https://github.com/example/editorials', 'revision': 'a' * 40,
            'readme_file': 'README.md', 'year': 2014, 'day': 2, 'index': 'C', 'catalog_title': 'Senior Postmen',
            'index_title': 'Postmen', 'catalog_lineup': lineup, 'statement_url': 'https://boi.cses.fi/files/boi2014_day2.pdf',
            'source_url': self.url, 'source_title': 'Graph notes', 'source_sha256': digest(self.original),
            'publication_sha256': digest(self.page), 'source_range': 'complete-document', 'language': 'en',
            'kind': 'community', 'judge_url': self.judge, 'review_notes': 'Complete article and its final task were compared.',
            'images': [{'url': 'https://hackmd.io/_uploads/figure.png', 'sha256': digest(image), 'file': name,
                        'width': 3, 'height': 2, 'source_line': 9}],
            'content_review': {'status': 'applicable', 'context': 'solution-notes',
                'statement_url': 'https://example.org/task.pdf', 'statement_sha256': 'd' * 64,
                'native_anchors': [{'first_line': 1, 'last_line': 1, 'text': '# Graph notes'},
                                   {'first_line': 3, 'last_line': 3, 'text': 'Before[^1] and $N$.'}],
                'differences': [], 'notes': 'The same graph-cycle edge partition is addressed.'},
        }
        self.problem = {'id': self.pid, 'title': 'Senior Postmen', 'link': {'ojuz': self.judge}}
        self.memberships = [{'contest_id': self.cid}]
        self.contests = {self.cid: {'title': 'Baltic Olympiad in Informatics 2014 Day 2',
            'problems': [{'problemId': pid, 'index': chr(65 + i)} for i, pid in enumerate(lineup)],
            'materials': [{'role': 'statement', 'url': self.source['statement_url']}],
            'problemMaterials': [{'role': 'statement', 'problemId': self.pid, 'url': 'https://example.org/task.pdf', 'archiveId': 'task'}]}}
        readme = ('| Year | A | B | C | D | E | F |\n|---|---|---|---|---|---|---|\n'
                  '| 2014 | A | B | C | D | E | [Postmen](' + self.url + ')* |\n').encode()
        commit = json.dumps({'sha': 'a' * 40, 'commit': {'tree': {'sha': 'b' * 40}}}).encode()
        tree = json.dumps({'sha': 'b' * 40, 'truncated': False, 'tree': [
            {'path': 'README.md', 'type': 'blob', 'sha': git_blob(readme)}]}).encode()
        snapshot = publication_directory(self.output, self.source)
        snapshot.mkdir(parents=True)
        for name, body in [('readme.md', readme), ('commit.json', commit), ('tree.json', tree)]:
            (snapshot / name).write_bytes(body)
        self.source.update(readme_sha256=digest(readme), readme_git_blob_sha1=git_blob(readme),
                           commit_sha256=digest(commit), tree_sha256=digest(tree))
        (self.output / 'inputs/archive-index.json').write_text(json.dumps({'task': {'sha256': 'd' * 64}}))

    def publication(self):
        publication(self.output, self.source, self.problem, self.memberships, self.contests, self.original, self.page)

    def test_complete_native_nodes_code_and_footnote_only_rebase_the_image_url(self):
        self.publication()
        body, images = markdown(self.source, self.original, self.directory)
        self.assertEqual(body, self.original.decode().replace(self.source['images'][0]['url'], images[0][0]['path']))
        self.assertEqual(nodes(ast(body), 'CodeBlock')[0]['c'][1], '\tkeep  spaces')
        self.assertEqual(len(nodes(ast(body), 'Note')), 1)
        self.assertEqual(images[0][0]['locator'], {'ordinal': 1, 'source_line': 9})

    def test_publication_and_download_must_be_the_same_complete_note(self):
        self.page = self.page.replace(b'Final note.', b'Other note.')
        self.source['publication_sha256'] = digest(self.page)
        with self.assertRaisesRegex(ValueError, 'differs from its native Markdown'):
            self.publication()

    def test_pinned_index_cannot_point_to_a_different_note(self):
        self.source['source_url'] = 'https://hackmd.io/' + 'b' * 22
        with self.assertRaisesRegex(ValueError, 'different article'):
            self.publication()

    def test_wrong_lineup_final_statement_or_judge_is_rejected(self):
        for field in ('lineup', 'statement', 'judge'):
            with self.subTest(field=field):
                before = copy.deepcopy(self.source)
                if field == 'lineup': self.source['catalog_lineup'].reverse()
                elif field == 'statement': self.source['content_review']['statement_sha256'] = 'e' * 64
                else: self.source['judge_url'] = 'https://oj.uz/problem/view/BOI14_other'
                with self.assertRaises(ValueError): self.publication()
                self.source = before

    def test_excerpt_or_official_reclassification_is_not_accepted(self):
        for key, value in [('source_range', 'first-section'), ('kind', 'official')]:
            before = self.source[key]
            self.source[key] = value
            with self.assertRaisesRegex(ValueError, 'complete original bytes and community'):
                self.publication()
            self.source[key] = before

    def test_native_image_bytes_dimensions_and_line_location_are_checked(self):
        for key, value in [('sha256', 'f' * 64), ('width', 4), ('source_line', 10)]:
            with self.subTest(key=key):
                record = self.source['images'][0]
                before = copy.deepcopy(record)
                record[key] = value
                with self.assertRaises(ValueError): markdown(self.source, self.original, self.directory)
                self.source['images'][0] = before

    def test_missing_images_and_raw_html_are_not_silently_dropped(self):
        images = self.source['images']
        self.source['images'] = []
        with self.assertRaisesRegex(ValueError, 'Every linked Markdown image'):
            markdown(self.source, self.original, self.directory)
        self.source['images'] = images
        self.original += b'\n<iframe src="https://example.org"></iframe>\n'
        self.source['source_sha256'] = digest(self.original)
        with self.assertRaisesRegex(ValueError, 'raw HTML'):
            markdown(self.source, self.original, self.directory)

    def test_literal_image_syntax_in_code_is_not_rewritten(self):
        self.original += b'\n```text\n![literal](https://hackmd.io/_uploads/figure.png)\n```\n'
        self.source['source_sha256'] = digest(self.original)
        with self.assertRaises(ValueError): markdown(self.source, self.original, self.directory)

    def test_footnote_content_is_projected_after_body_without_losing_source_words(self):
        body = 'Before[^1] and after.\n\n[^1]: Final note.\n'
        self.assertEqual(source_projection(body, {}), 'Before and after.Final note.')

    def test_html_embeds_exact_original_images_and_keeps_footnote_round_trip(self):
        font = b'OTTO' + struct.pack('>H', 1) + b'\0' * 6 + b'MATH' + b'\0' * 12
        body, images = markdown(self.source, self.original, self.directory)
        rendered = document_html(body, font, 'en', images)
        source_text, glyph_text = html_projections(rendered)
        self.assertIn('Final note.', source_text)
        self.assertNotIn('↩', source_text)
        self.assertIn('↩', glyph_text)
        self.assertIn('data:image/png;base64,', rendered)
        self.assertIn('data-source-path="' + images[0][0]['path'] + '"', rendered)
        self.assertIn('href="#fn1"', rendered)
        self.assertIn('href="#fnref1"', rendered)

    def math_pdf(self, *, swapped_limits=False, missing_token=False, extra_prose=False):
        # Draw upper limit first, as Chromium's PDF does, while MathML stores
        # the operator and lower limit before the upper limit.
        document = fitz.open()
        page = document.new_page(width=400, height=300)
        page.insert_text((135, 165 if swapped_limits else 125), 'n', fontsize=8)
        page.insert_text((135, 145), 'S', fontsize=12)
        page.insert_text((135, 125 if swapped_limits else 165), 'i', fontsize=8)
        if not missing_token: page.insert_text((150, 145), 'e', fontsize=12)
        if extra_prose: page.insert_text((20, 20), 'Extra source words', fontsize=10)
        rendered = '<article id="corpus-source"><math><semantics><mrow><munderover><mo>S</mo><mi>i</mi><mi>n</mi></munderover><mi>e</mi></mrow><annotation encoding="application/x-tex">sum</annotation></semantics></math></article>'
        metric = {'tex': 'sum', 'left': 100, 'right': 160, 'top': 96, 'bottom': 171, 'tokens': [
            {'tag': 'mo', 'text': 'S', 'left': 120, 'right': 139, 'top': 120, 'bottom': 145},
            {'tag': 'mi', 'text': 'i', 'left': 120, 'right': 130, 'top': 150, 'bottom': 171},
            {'tag': 'mi', 'text': 'n', 'left': 120, 'right': 138, 'top': 96, 'bottom': 118},
            {'tag': 'mi', 'text': 'e', 'left': 140, 'right': 154, 'top': 120, 'bottom': 145},
        ]}
        return document, rendered, [metric]

    def test_pdf_math_accepts_different_paint_order_with_correct_limit_positions(self):
        document, rendered, metrics = self.math_pdf()
        with document:
            proof = check_math_geometry(document[0], rendered, metrics)
        self.assertEqual(proof['math_regions_checked'], 1)
        self.assertEqual(proof['math_leaf_tokens_checked'], 4)

    def test_pdf_math_rejects_swapped_limits_or_a_missing_token(self):
        for options in ({'swapped_limits': True}, {'missing_token': True}):
            document, rendered, metrics = self.math_pdf(**options)
            with document, self.assertRaisesRegex(ValueError, 'token characters or script positions'):
                check_math_geometry(document[0], rendered, metrics)

    def test_math_geometry_cannot_hide_extra_prose(self):
        document, rendered, metrics = self.math_pdf(extra_prose=True)
        with document, self.assertRaisesRegex(ValueError, 'prose or punctuation'):
            check_math_geometry(document[0], rendered, metrics)

    def named_pdf(self):
        document = fitz.open()
        page = document.new_page(width=400, height=300)
        page.insert_text((20, 30), 'Source content stays identical')
        names = document.get_new_xref()
        document.update_object(names, f'<< /fn1 [{page.xref} 0 R /XYZ 0 270 0] /fnref1 [{page.xref} 0 R /XYZ 0 260 0] >>')
        document.xref_set_key(document.pdf_catalog(), 'Dests', str(names) + ' 0 R')
        result = document.tobytes()
        document.close()
        return result

    def test_named_destination_repair_preserves_all_page_pixels_and_anchor_names(self):
        original = self.named_pdf()
        anchors = {'fn1': {'left': 20, 'top': 100}, 'fnref1': {'left': 30, 'top': 60}}
        changed = repair_named_destinations(original, anchors)
        with fitz.open(stream=original) as before, fitz.open(stream=changed) as after:
            self.assertEqual(set(before.resolve_names()), set(after.resolve_names()))
            self.assertEqual(before[0].get_pixmap().samples, after[0].get_pixmap().samples)
            point = fitz.Point(*after.resolve_names()['fn1']['to']) * after[0].transformation_matrix
            self.assertAlmostEqual(point[0], 20 * .75 + 15 * 72 / 25.4, places=3)
            self.assertAlmostEqual(point[1], 100 * .75 + 15 * 72 / 25.4, places=3)

    def test_named_destination_without_a_browser_anchor_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'unique browser anchor'):
            repair_named_destinations(self.named_pdf(), {'fn1': {'left': 20, 'top': 100}})


if __name__ == '__main__': unittest.main()
