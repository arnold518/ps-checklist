"""Order evidence for reflowed booklets with independently reviewed coverage."""
from argparse import Namespace
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import fitz

from corpus.check_problem_corpus import check_corpus
from corpus.export_problem_corpus import export, load_coverage_reviews, material_sources, original_packet_order
from corpus.sources.native_corpus_order import METHOD


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class NativeOrderTests(unittest.TestCase):
    def fixture(self, root, catalog_reversed=False):
        output, archive = root / 'out', root / 'archive'
        archive.mkdir()
        (output / 'inputs').mkdir(parents=True)
        a, b, cid = (str(uuid4()) for _ in range(3))
        archives = {}

        def pdf(lines):
            with fitz.open() as doc:
                for title, body in lines:
                    p = doc.new_page(width=300, height=320)
                    p.insert_text((20, 35), title, fontsize=14)
                    p.insert_text((20, 100), body, fontsize=10)
                raw = doc.tobytes()
            aid, fingerprint = str(uuid4()), digest(raw)
            (archive / fingerprint).write_bytes(raw)
            archives[aid] = {'key': fingerprint, 'sha256': fingerprint, 'size': len(raw),
                             'contentType': 'application/pdf'}
            return aid, fingerprint

        packet_aid, packet_sha = pdf([('B. Beta', 'Beta first paragraph.'),
            ('Beta continued', 'Beta second paragraph.'), ('A. Alpha', 'Alpha first and second paragraphs.')])
        a_aid, _ = pdf([('Alpha', 'Alpha first paragraph.'), ('Alpha continued', 'Alpha second paragraph.')])
        b_aid, _ = pdf([('Beta', 'Beta first paragraph. Beta second paragraph.')])
        url = 'https://example.org/booklet.pdf'
        members = [{'problemId': b, 'index': 'B'}, {'problemId': a, 'index': 'A'}]
        if catalog_reversed:
            members.reverse()
        contest = {'id': cid, 'title': 'Example contest', 'category': ['ICPC'], 'year': '2000',
            'problems': members, 'materials': [{'role': 'statement', 'url': url, 'archiveId': packet_aid}],
            'problemMaterials': [{'problemId': pid, 'role': 'statement',
                'url': 'https://example.org/' + letter + '.pdf', 'archiveId': aid}
                for pid, letter, aid in [(a, 'alpha', a_aid), (b, 'beta', b_aid)]]}
        catalog = {'contests': [contest], 'problems': [{'id': pid, 'title': title, 'link': {}}
                    for pid, title in [(a, 'Alpha'), (b, 'Beta')]]}
        for name, value in [('catalog', catalog), ('archive-index', archives)]:
            (output / 'inputs' / (name + '.json')).write_text(json.dumps(value))
        coverage = root / 'coverage.json'
        (root / 'selections.json').write_text('{}')
        args = Namespace(output=output, archive=archive, archive_index=output / 'inputs/archive-index.json',
            contest=[], selections=root / 'selections.json', coverage_reviews=coverage,
            transcriptions=root / 'transcriptions', extract=True, assemble=True, scan_visuals=True)
        baseline = export(args, catalog, {})
        review = {'contest_id': cid, 'role': 'statement', 'url': url, 'source_sha256': packet_sha,
            'covered_problem_ids': [a, b], 'finding': 'Both complete problem bodies were reviewed in this booklet.',
            'order_review': {'method': METHOD, 'packet_pages': 3, 'review_notes': 'Native titles identify both tasks.',
                             'members': []}}
        with fitz.open(archive / packet_sha) as doc:
            for pid, pages in [(b, [1, 2]), (a, [3, 3])]:
                part = baseline['problems'][pid]['materials']['statement']['pdf']
                box = [18, 18, 170, 40]
                review['order_review']['members'].append({'problem_id': pid, 'pdf_sha256': part['sha256'],
                    'source': part['source'], 'pages': pages,
                    'heading': {'page': pages[0], 'box': box,
                                'text': doc[pages[0] - 1].get_text('text', clip=fitz.Rect(box))}})
        coverage.write_text(json.dumps({'schema_version': 1, 'sources': [review]}))
        return args, catalog, archives, review, baseline

    def load(self, args, catalog, archives):
        return load_coverage_reviews(args.coverage_reviews, {c['id']: c for c in catalog['contests']},
            material_sources({c['id']: c for c in catalog['contests']}), archives, args.output, args.archive)

    def save(self, args, reviews):
        args.coverage_reviews.write_text(json.dumps({'schema_version': 1, 'sources': reviews}))

    def check(self, args):
        values = vars(args).copy()
        values['check_pages'] = True
        return check_corpus(Namespace(**values))

    def test_native_anchors_accept_different_member_page_counts_and_keep_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, review, _ = self.fixture(Path(tmp))
            result = export(args, catalog, {})
            material = result['contests'][review['contest_id']]['materials']['statement']
            self.assertEqual(material['order_status'], 'verified')
            self.assertEqual(material['coverage_status'], 'verified')
            self.assertEqual(material['pdf']['kind'], 'archived')
            self.assertEqual(material['pdf']['sha256'], review['source_sha256'])
            self.assertEqual(material['original_order']['method'], METHOD)
            self.assertNotIn('original_pdf', material)
            proof = self.check(args)
            self.assertEqual(proof['packet_equivalence_pages_checked'], 0)

    def test_different_catalog_order_builds_packet_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, review, _ = self.fixture(Path(tmp), True)
            result = export(args, catalog, {})
            material = result['contests'][review['contest_id']]['materials']['statement']
            self.assertEqual(material['order_status'], 'verified')
            self.assertEqual(material['original_order']['status'], 'different')
            self.assertEqual(material['pdf']['kind'], 'compiled')
            self.assertEqual(material['original_pdf']['sha256'], review['source_sha256'])
            self.assertEqual(self.check(args)['compiled_pages_checked'], 3)
            before = (args.output / 'manifest.json').read_bytes()
            export(args, catalog, {})
            self.assertEqual((args.output / 'manifest.json').read_bytes(), before)

    def test_anchor_text_and_clipped_letters_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, review, _ = self.fixture(Path(tmp))
            bad = copy.deepcopy(review)
            bad['order_review']['members'][0]['heading']['text'] = 'A different title\n'
            self.save(args, [bad])
            with self.assertRaisesRegex(ValueError, 'anchor text changed'):
                self.load(args, catalog, archives)
            bad = copy.deepcopy(review)
            heading = bad['order_review']['members'][0]['heading']
            with fitz.open(args.archive / review['source_sha256']) as doc:
                heading['box'][0] = 25
                heading['text'] = doc[0].get_text('text', clip=fitz.Rect(heading['box']))
            self.assertTrue(heading['text'].strip())
            self.save(args, [bad])
            with self.assertRaisesRegex(ValueError, 'clips a source glyph'):
                self.load(args, catalog, archives)

    def test_invalid_partition_membership_and_anchor_geometry_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, review, _ = self.fixture(Path(tmp))
            def mutate(case, order):
                first, second = order['members']
                if case == 'gap': second['pages'] = [4, 4]
                elif case == 'overlap': second['pages'] = [2, 3]
                elif case == 'duplicate': second['problem_id'] = first['problem_id']
                elif case == 'missing': order['members'].pop()
                elif case == 'page_count': order['packet_pages'] = 4
                elif case == 'anchor_page': first['heading']['page'] = 2
                elif case == 'outside': first['heading']['box'][0] = -1
                elif case == 'nonfinite': first['heading']['box'][0] = float('nan')
            for case in ('gap', 'overlap', 'duplicate', 'missing', 'page_count', 'anchor_page', 'outside', 'nonfinite'):
                with self.subTest(case=case):
                    bad = copy.deepcopy(review)
                    mutate(case, bad['order_review'])
                    self.save(args, [bad])
                    with self.assertRaises(ValueError):
                        self.load(args, catalog, archives)

    def test_incomplete_or_broader_coverage_cannot_use_heading_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, review, _ = self.fixture(Path(tmp))
            for case in ('partial', 'broader'):
                bad = copy.deepcopy(review)
                if case == 'partial': bad['covered_problem_ids'].pop()
                else: bad['additional_problem_ids'] = [str(uuid4())]
                self.save(args, [bad])
                with self.assertRaisesRegex(ValueError, 'complete, exactly scoped'):
                    self.load(args, catalog, archives)

    def test_member_pdf_source_and_review_identity_are_pinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, raw, baseline = self.fixture(Path(tmp))
            review = next(iter(self.load(args, catalog, archives).values()))
            members = catalog['contests'][0]['problems']
            pid = members[0]['problemId']
            for field in ('sha256', 'source'):
                changed = copy.deepcopy(baseline['problems'])
                pdf = changed[pid]['materials']['statement']['pdf']
                if field == 'sha256': pdf[field] = '0' * 64
                else: pdf[field]['url'] = 'https://example.org/new-version.pdf'
                with self.assertRaisesRegex(ValueError, 'PDF or source binding changed'):
                    original_packet_order(members, changed, 'statement', raw['source_sha256'], source_review=review)
            review['order_review']['review_notes'] += ' changed'
            with self.assertRaisesRegex(ValueError, 'differs from the selected source'):
                original_packet_order(members, baseline['problems'], 'statement', raw['source_sha256'], source_review=review)

    def test_identical_source_aliases_must_agree_on_native_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, review, _ = self.fixture(Path(tmp))
            alias = copy.deepcopy(catalog['contests'][0]['materials'][0])
            alias['url'] = 'https://example.org/mirror.pdf'
            catalog['contests'][0]['materials'].append(alias)
            second = copy.deepcopy(review)
            second['url'] = alias['url']
            self.save(args, [review, second])
            self.assertEqual(len(self.load(args, catalog, archives)), 2)
            second.pop('order_review')
            self.save(args, [review, second])
            with self.assertRaisesRegex(ValueError, 'conflicting native heading order'):
                self.load(args, catalog, archives)

    def test_independent_order_reviews_must_agree_and_cannot_hide_stale_bindings(self):
        with tempfile.TemporaryDirectory() as tmp:
            args, catalog, archives, raw, baseline = self.fixture(Path(tmp))
            review = next(iter(self.load(args, catalog, archives).values()))
            members = catalog['contests'][0]['problems']
            with patch('corpus.export_problem_corpus.equivalent_packet_order', return_value={'status': 'different'}):
                with self.assertRaisesRegex(ValueError, 'Independent PDF order reviews disagree'):
                    original_packet_order(members, baseline['problems'], 'statement', raw['source_sha256'],
                                          source_review=review, equivalence={})
            changed = copy.deepcopy(baseline['problems'])
            changed[members[0]['problemId']]['materials']['statement']['pdf']['sha256'] = '0' * 64
            with patch('corpus.export_problem_corpus.equivalent_packet_order', return_value={'status': 'verified'}):
                with self.assertRaisesRegex(ValueError, 'PDF or source binding changed'):
                    original_packet_order(members, changed, 'statement', raw['source_sha256'],
                                          source_review=review, equivalence={})


if __name__ == '__main__':
    unittest.main()
