"""Regressions for source provenance and faithful corpus conversion."""

from argparse import Namespace
from io import BytesIO
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from zipfile import ZipFile

import fitz

from corpus.export_problem_corpus import (
    Pdf, PdfStore, checked_regions, export, load_coverage_reviews, material_sources,
    original_packet_order, physical_page, split_problem, insert_pdf_pages, copied_pdf_bytes,
)
from corpus.sources.import_usaco_corpus_html import HTML, MARKDOWN, checked_markdown, comparable, expand_html_blocks, html_block, pandoc, render_pdf
from corpus.sources.import_codeforces_corpus_html import (
    Sources as CodeforcesSources, import_task as import_codeforces_task,
    source_fragment as codeforces_fragment, normalize_content as normalize_codeforces_content,
    convert_codeforces_math, source_literal_math_revision_needed,
)
from crawler.transport import Page
from corpus.sources.codeforces_corpus_editorials import ENDPOINT, digest, linked_editorial, load_tutorial, select_task, validate_review
from corpus.check_problem_corpus import check_corpus, same_page, same_region, same_region_links
from corpus.sources.repository_corpus_editorials import markdown as repository_markdown, validate_review as validate_repository_review
from corpus.sources.import_repository_corpus_editorials import import_editorial as import_repository_editorial
from corpus.sources.usaco_corpus_sources import archive_binding, validate_binding as validate_usaco_binding
from corpus.sources.tjsct_corpus_statements import bind_source as bind_tjsct_source, edition as tjsct_edition, literal_markdown, verify_grid
from corpus.sources.bzoj_corpus_statements import source_statement as bzoj_source_statement, validate_review as validate_bzoj_review
from corpus.sources.import_bzoj_corpus_statements import import_task as import_bzoj_statement


class CorpusTests(unittest.TestCase):
    def test_reviewed_page_excerpts_resolve_named_links_and_check_navigation_without_rendering(self):
        from corpus.packet_corpus_equivalence import (
            EXCERPT_NAVIGATION, check_selected_navigation, page_navigation, selected_page_navigation,
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'archive'
            archive.mkdir()
            a, b, cid, aid = (str(uuid4()) for _ in range(4))
            with fitz.open() as source:
                for index, title in enumerate(('Context', 'B text', 'B diagram', 'A text')):
                    page = source.new_page(width=220, height=260)
                    page.insert_text((20, 30), title)
                    page.draw_rect(fitz.Rect(20, 110, 90, 180), fill=(index / 4, 0, 1))
                source[0].insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(20, 45, 110, 60),
                                      'page': 2, 'to': fitz.Point(35, 65), 'zoom': 2})
                source[1].insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(20, 45, 110, 60),
                                      'page': 2, 'to': fitz.Point(50, 90), 'zoom': 1.25})
                source[1].insert_link({'kind': fitz.LINK_URI, 'from': fitz.Rect(20, 80, 150, 98),
                                      'uri': 'https://example.org/source#references'})
                page = source.reload_page(source[1])
                link = next(link for link in page.get_links() if link['kind'] == fitz.LINK_GOTO)
                names = source.get_new_xref()
                source.update_object(names, f'<< /Dests << /Names [ (figure.1) [ {source[2].xref} 0 R /XYZ 50 170 1.25 ] ] >> >>')
                source.xref_set_key(source.pdf_catalog(), 'Names', f'{names} 0 R')
                source.xref_set_key(link['xref'], 'A', '<< /S /GoTo /D (figure.1) >>')
                for key, value in {'BS': 'null', 'Border': '[0 0 1]', 'C': '[1 0 0]', 'H': '/I', 'F': '4'}.items():
                    source.xref_set_key(link['xref'], key, value)
                raw = source.tobytes()
            fingerprint = hashlib.sha256(raw).hexdigest()
            (archive / fingerprint).write_bytes(raw)
            archives = {aid: {'key': fingerprint, 'sha256': fingerprint, 'size': len(raw),
                              'contentType': 'application/pdf'}}
            url = 'https://example.org/tasks.pdf'
            material = {'archiveId': aid, 'url': url}
            store = PdfStore(root, archive, archives)
            legacy = {'context_pages': [[1, 1]], 'pages': [2, 3]}
            unchanged = store.selected_pdf(material, legacy)
            locator = {**legacy, 'navigation': EXCERPT_NAVIGATION}
            selected = store.selected_pdf(material, locator)
            with fitz.open(archive / fingerprint) as original, fitz.open(selected.path) as excerpt:
                self.assertEqual(original[1].get_links()[0]['kind'], fitz.LINK_NAMED)
                self.assertEqual(check_selected_navigation(excerpt, original, locator), 3)
                self.assertEqual(excerpt[1].get_links()[0]['kind'], fitz.LINK_GOTO)
                self.assertEqual(page_navigation(excerpt[1])[0]['target']['point'], [50, 90])
                self.assertEqual(page_navigation(excerpt[1])[0]['target']['zoom'], 1.25)
                destination = excerpt.xref_get_key(excerpt[1].get_links()[0]['xref'], 'A/D')[1]
                self.assertIn('/XYZ 50 170 1.25', destination)
                copied_xref = excerpt[1].get_links()[0]['xref']
                self.assertEqual(excerpt.xref_get_key(copied_xref, 'BS')[0], 'null')
                self.assertEqual(excerpt.xref_get_key(copied_xref, 'Border')[1], '[0 0 1]')
                self.assertEqual(excerpt.xref_get_key(copied_xref, 'C')[1], '[1 0 0]')
                self.assertTrue(all(same_page(page, original[number]) for number, page in enumerate(excerpt)))
            self.assertEqual(store.selected_pdf(material, legacy).digest, unchanged.digest)
            self.assertEqual((archive / fingerprint).read_bytes(), raw)
            with fitz.open(selected.path) as changed_style, fitz.open(archive / fingerprint) as original:
                xref = changed_style[1].get_links()[0]['xref']
                changed_style.xref_set_key(xref, 'H', '/N')
                with self.assertRaisesRegex(ValueError, 'navigation targets or geometry'):
                    check_selected_navigation(changed_style, original, locator)
            for modification in ('rotation', 'annotation', 'missing_name', 'null_coordinate'):
                with fitz.open(stream=raw) as document:
                    if modification == 'rotation':
                        document[1].set_rotation(90)
                    elif modification == 'annotation':
                        document[1].add_text_annot((40, 90), 'Retain this source note.')
                    elif modification == 'missing_name':
                        xref = document[1].get_links()[0]['xref']
                        document.xref_set_key(xref, 'A/D', '(missing.figure)')
                    else:
                        xref = document[0].get_links()[0]['xref']
                        document.xref_set_key(xref, 'A/D', f'[{document[2].xref} 0 R /XYZ null 170 2]')
                    with self.assertRaises(ValueError, msg=modification):
                        selected_page_navigation(document, locator)
            for bad in ({**locator, 'pages': [2, 2]},
                        {**locator, 'navigation': 'unknown'},
                        {**locator, 'pages': [True, 3]},
                        {**locator, 'context_pages': [[1, 2]]},
                        {**locator, 'archive_member': 'task.pdf'},
                        {**locator, 'regions': [{'page': 1, 'box': [0, 0, 200, 200]}]}):
                with self.assertRaises(ValueError):
                    store.selected_pdf(material, bad)
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'year': '2000', 'category': ['ICPC'],
                'problems': [{'problemId': a, 'index': 'A'}, {'problemId': b, 'index': 'B'}],
                'problemMaterials': [], 'materials': [{'role': 'statement', 'url': url,
                    'archiveId': aid, 'language': 'en'}]}],
                'problems': [{'id': a, 'title': 'A text', 'link': {}}, {'id': b, 'title': 'B text', 'link': {}}]}
            selections = {a: {'statement': {'contest_id': cid, 'url': url,
                'source_sha256': fingerprint, 'locator': {'pages': [4, 4], 'navigation': EXCERPT_NAVIGATION}}},
                b: {'statement': {'contest_id': cid, 'url': url,
                    'source_sha256': fingerprint, 'locator': locator}}}
            inputs = root / 'inputs'
            inputs.mkdir()
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            index = inputs / 'archive-index.json'
            index.write_text(json.dumps(archives))
            selection_path = root / 'selections.json'
            selection_path.write_text(json.dumps(selections))
            args = Namespace(output=root, archive=archive, archive_index=index, selections=selection_path,
                contest=[], extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            packet = manifest['contests'][cid]['materials']['statement']
            self.assertEqual(packet['pdf']['kind'], 'compiled')
            self.assertEqual(packet['original_pdf']['sha256'], fingerprint)
            check_args = Namespace(output=root, archive=archive, selections=selection_path, check_pages=True)
            checked = check_corpus(check_args)
            self.assertEqual(checked['reviewed_navigation_excerpts'], 2)
            self.assertEqual(checked['reviewed_navigation_links'], 3)
            self.assertEqual(checked['compiled_pages_checked'], 4)
            first_manifest = (root / 'manifest.json').read_bytes()
            self.assertEqual(export(args, catalog, {})['contests'][cid]['materials']['statement']['pdf'], packet['pdf'])
            self.assertEqual((root / 'manifest.json').read_bytes(), first_manifest)
            check_args.check_pages = False
            self.assertEqual(check_corpus(check_args)['reviewed_navigation_links'], 3)
            with fitz.open(selected.path) as document:
                page = document[1]
                link = next(link for link in page.get_links() if link['kind'] == fitz.LINK_GOTO)
                page.delete_link(link)
                page.insert_link({**link, 'page': 1})
                changed = document.tobytes()
            with fitz.open(stream=changed) as bad, fitz.open(archive / fingerprint) as original:
                self.assertTrue(same_page(bad[1], original[1]))
                with self.assertRaisesRegex(ValueError, 'navigation targets or geometry'):
                    check_selected_navigation(bad, original, locator)
            changed_hash = hashlib.sha256(changed).hexdigest()
            changed_path = root / 'objects' / (changed_hash + '.pdf')
            changed_path.write_bytes(changed)
            manifest['problems'][b]['materials']['statement']['pdf']['sha256'] = changed_hash
            (root / 'manifest.json').write_text(json.dumps(manifest))
            slot = root / manifest['problems'][b]['materials']['statement']['pdf']['path']
            slot.unlink()
            slot.symlink_to(changed_path)
            with self.assertRaisesRegex(ValueError, 'navigation targets or geometry'):
                check_corpus(check_args)

    def test_packet_equivalence_preserves_resolved_named_targets_and_rejects_unreviewed_notes(self):
        from corpus.packet_corpus_equivalence import equivalent_page, page_navigation, same_navigation

        def named_link(document, page_number, destination, name):
            page = document[page_number]
            page.insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(20, 45, 110, 60),
                              'page': destination, 'to': fitz.Point(0, 0)})
            page = document.reload_page(page)
            xref = page.get_links()[0]['xref']
            names = document.get_new_xref()
            document.update_object(names, '<< /Dests << /Names [ (' + name + ') [ '
                + str(document[destination].xref) + ' 0 R /XYZ 0 260 0 ] ] >> >>')
            document.xref_set_key(document.pdf_catalog(), 'Names', str(names) + ' 0 R')
            document.xref_set_key(xref, 'A', '<< /S /GoTo /D (' + name + ') >>')

        with fitz.open() as packet, fitz.open() as member:
            for title in ['Other task', 'Task', 'Diagram']:
                packet.new_page(width=220, height=260).insert_text((20, 30), title)
            for title in ['Task', 'Diagram']:
                member.new_page(width=220, height=260).insert_text((20, 30), title)
            named_link(packet, 1, 2, 'native.figure')
            named_link(member, 0, 1, 'independent.figure')
            with fitz.open(stream=packet.tobytes()) as original, fitz.open(stream=member.tobytes()) as direct:
                self.assertEqual(original[1].get_links()[0]['kind'], fitz.LINK_NAMED)
                self.assertTrue(equivalent_page(direct[0], original[1], member_offset=1))
                self.assertFalse(equivalent_page(direct[0], original[1], member_offset=0))
                links = page_navigation(original[1])
                changed = json.loads(json.dumps(links))
                changed[0]['target']['zoom'] += .01
                self.assertFalse(same_navigation(links, changed))
                changed = json.loads(json.dumps(links))
                changed[0]['box'][0] += .03
                self.assertFalse(same_navigation(links, changed))
                direct[0].add_text_annot((20, 100), 'An original publication note requiring review.')
                with self.assertRaisesRegex(ValueError, 'annotations or form fields'):
                    equivalent_page(direct[0], original[1], member_offset=1)

    def test_packet_equivalence_reorders_independent_pdfs_and_rejects_stale_layout_links_and_bindings(self):
        from corpus.packet_corpus_equivalence import (
            equivalent_page, load_reviews, review_id, validate_binding,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive, inputs = root / 'archive', root / 'inputs'
            archive.mkdir()
            inputs.mkdir()
            a, b, cid = (str(uuid4()) for _ in range(3))
            original_url = 'https://publisher.example/contest.pdf'
            with fitz.open() as document:
                for title in ['Problem B', 'Problem A', 'Interior diagram']:
                    document.new_page(width=220, height=260).insert_text((20, 30), title)
                document[2].draw_rect(fitz.Rect(40, 65, 110, 130), fill=(1, 0, 0))
                document[0].insert_link({'kind': fitz.LINK_URI, 'from': fitz.Rect(20, 50, 120, 65),
                                         'uri': 'https://reference.example/B'})
                document[1].insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(20, 50, 120, 65),
                                         'page': 2, 'to': fitz.Point(0, 0)})
                original = document.tobytes()
                parts = {}
                for pid, first, last in [(a, 1, 2), (b, 0, 0)]:
                    with fitz.open() as part:
                        insert_pdf_pages(part, document, from_page=first, to_page=last)
                        part.set_metadata({'title': 'Independent archival container for ' + pid})
                        parts[pid] = part.tobytes()
            archives = {}
            def retain(body):
                aid, fingerprint = str(uuid4()), digest(body)
                (archive / fingerprint).write_bytes(body)
                archives[aid] = {'key': fingerprint, 'sha256': fingerprint, 'size': len(body),
                                 'contentType': 'application/pdf'}
                return aid, fingerprint
            original_id, original_sha = retain(original)
            part_ids = {pid: retain(body) for pid, body in parts.items()}
            catalog = {'contests': [{'id': cid, 'title': 'Independent PDF packet', 'year': '2000',
                'category': ['ICPC'], 'problems': [{'problemId': a, 'index': 'A'}, {'problemId': b, 'index': 'B'}],
                'materials': [{'role': 'statement', 'url': original_url, 'archiveId': original_id}],
                'problemMaterials': [{'problemId': pid, 'role': 'statement',
                    'url': 'https://judge.example/' + pid + '.pdf', 'archiveId': part_ids[pid][0]}
                    for pid in [a, b]]}],
                'problems': [{'id': a, 'title': 'Problem A', 'link': {}},
                             {'id': b, 'title': 'Problem B', 'link': {}}]}
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            (inputs / 'archive-index.json').write_text(json.dumps(archives))
            selections = root / 'selections.json'
            selections.write_text('{}')
            registry = root / 'packet-reviews.json'
            args = Namespace(contest=[], output=root, archive=archive,
                archive_index=inputs / 'archive-index.json', selections=selections,
                packet_reviews=registry, extract=True, assemble=True, scan_visuals=True)
            initial = export(args, catalog, {})
            self.assertEqual(initial['contests'][cid]['materials']['statement']['order_status'], 'unverified')
            raw = {'contest_id': cid, 'role': 'statement', 'url': original_url,
                'source_sha256': original_sha, 'method': 'whole-page-member-equivalence',
                'review_notes': 'All original/member pages and navigation were checked.',
                'members': [{'problem_id': pid, 'pdf_sha256': part_ids[pid][1],
                    'source': initial['problems'][pid]['materials']['statement']['pdf']['source'],
                    'pages': pages} for pid, pages in [(b, [1, 1]), (a, [2, 3])]],
                'evidence': {'version': 1, 'renderer': 'PyMuPDF ' + fitz.VersionBind,
                    'packet_pages': 3, 'pages_compared': 3, 'render_scales': {'0.8': 3},
                    'links_compared': 2, 'annotations': 0, 'widgets': 0}}
            registry.write_text(json.dumps({'schema_version': 1, 'packets': [raw]}))
            checked = export(args, catalog, {})
            material = checked['contests'][cid]['materials']['statement']
            self.assertEqual(material['order_status'], 'verified')
            self.assertEqual(material['coverage_status'], 'verified')
            self.assertEqual(material['original_order']['status'], 'different')
            self.assertEqual(material['original_pdf']['sha256'], original_sha)
            self.assertEqual((root / material['original_pdf']['path']).read_bytes(), original)
            with fitz.open(root / material['pdf']['path']) as packet:
                self.assertEqual([page.get_text().strip() for page in packet],
                                 ['Problem A', 'Interior diagram', 'Problem B'])
                self.assertEqual(packet[0].get_links()[0]['page'], 1)
                self.assertEqual(packet[2].get_links()[0]['uri'], 'https://reference.example/B')
            check_args = Namespace(output=root, archive=archive, selections=selections,
                                   packet_reviews=registry, check_pages=True)
            report = check_corpus(check_args)
            self.assertEqual(report['packet_equivalence_pages_checked'], 3)
            self.assertEqual(report['packet_equivalence_links_checked'], 2)
            self.assertEqual(report['compiled_pages_checked'], 3)
            self.assertEqual(export(args, catalog, {}), checked)
            contests = {cid: catalog['contests'][0]}
            _, shared = material_sources(contests)
            loaded = load_reviews(registry, contests, shared, archives)[cid, 'statement', original_sha]
            paths = {pid: archive / part_ids[pid][1] for pid in [a, b]}
            with fitz.open(paths[b]) as source, fitz.open(stream=parts[b]) as changed:
                link = changed[0].get_links()[0]
                changed[0].delete_link(link)
                changed[0].insert_link({'kind': fitz.LINK_URI, 'from': link['from'],
                                        'uri': 'https://wrong.example/target'})
                self.assertTrue(same_page(source[0], changed[0]))
                self.assertFalse(equivalent_page(source[0], changed[0]))
            # A changed interior diagram is still rejected if a fresh file hash
            # and matching provenance are supplied in a deliberately bad review.
            with fitz.open(stream=parts[a]) as changed:
                changed[1].draw_rect(fitz.Rect(40, 65, 110, 130), fill=(0, 1, 0))
                altered = changed.tobytes()
            altered_path = root / 'altered-member.pdf'
            altered_path.write_bytes(altered)
            altered_sha = digest(altered)
            forged = json.loads(json.dumps(raw))
            altered_problems = json.loads(json.dumps(checked['problems']))
            forged['members'][1]['pdf_sha256'] = altered_sha
            forged['members'][1]['source']['source_sha256'] = altered_sha
            altered_pdf = altered_problems[a]['materials']['statement']['pdf']
            altered_pdf['sha256'] = altered_sha
            altered_pdf['source']['source_sha256'] = altered_sha
            forged['review_id'] = review_id(forged)
            with self.assertRaisesRegex(ValueError, 'page content differs'):
                validate_binding(forged, catalog['contests'][0]['problems'], altered_problems,
                    'statement', original_sha, archive / original_sha, {**paths, a: altered_path},
                    check_pages=True)
            changed_problems = json.loads(json.dumps(checked['problems']))
            changed_problems[a]['materials']['statement']['pdf']['source']['url'] = 'https://wrong.example/A'
            with self.assertRaisesRegex(ValueError, 'source binding changed'):
                validate_binding(loaded, catalog['contests'][0]['problems'], changed_problems,
                    'statement', original_sha, archive / original_sha, paths)
            for modification in ('overlap', 'missing', 'duplicate', 'wrong_source', 'boolean_annotation_count'):
                bad = json.loads(json.dumps(raw))
                if modification == 'overlap':
                    bad['members'][1]['pages'] = [1, 2]
                elif modification == 'missing':
                    bad['members'].pop()
                elif modification == 'duplicate':
                    bad['members'][1]['problem_id'] = b
                elif modification == 'wrong_source':
                    bad['url'] = 'https://wrong.example/packet.pdf'
                else:
                    bad['evidence']['annotations'] = False
                registry.write_text(json.dumps({'schema_version': 1, 'packets': [bad]}))
                with self.assertRaises(ValueError, msg=modification):
                    load_reviews(registry, contests, shared, archives)
            registry.write_text(json.dumps({'schema_version': 1, 'packets': [raw]}))
            check_args.check_pages = False
            self.assertEqual(check_corpus(check_args)['packet_equivalence_pages_checked'], 0)

    def test_historical_bzoj_native_sections_keep_translations_samples_and_source_tags(self):
        import html
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'inputs').mkdir()
            pid, cid = str(uuid4()), str(uuid4())
            title = '[Usaco2005 Open]Native Sections'
            problem = {'id': pid, 'title': 'Native Sections', 'link': {'qoj': 'https://qoj.ac/problem/9999'}}
            contest = {'id': cid, 'title': 'USACO 2005 US Open Contest (Gold)', 'year': '2005',
                'contestLabel': 'US Open', 'category': ['Olympiad', 'USA Computing Olympiad (USACO)', 'Gold Division'],
                'problems': [{'problemId': pid, 'index': 'A'}]}
            sections = [('Description', '奶牛的质量不断变化，连续若干天构成一个模式。\n保留中文原文、所有空格和图示。'),
                ('Input', '* 第一行: N 和 K\n* 下列各行: 一个整数'), ('Output', '* 第一行: 最长模式的长度'),
                ('Sample Input', '  4  2  \n1\n2\n1\n2\n\n  1-->2\n  ^   |\n  4<--3'),
                ('Sample Output', '2\n\n输出解释: 模式出现两次。'), ('Hint', 'N/A'), ('Source', '后缀数组')]
            url = 'https://bzoj.org/d/noip2/p/P1001'

            def source(pairs, ordered_marker=False):
                content = '# ' + title + '\n' + ''.join('\n## ' + name + '\n\n' + value + '\n' for name, value in pairs)
                payload = {'problemId': 'P1001', 'problemNumId': 1,
                    'pdoc': {'pid': 'P1001', 'docId': 1, 'domainId': 'noip2', 'hidden': False,
                             'title': title, 'content': content}}
                visible = ''.join('<h2>' + name + '</h2><pre>' + html.escape(value) + '</pre>' for name, value in pairs)
                if ordered_marker:
                    visible = visible.replace('137. Count these digits.', '</pre><ol start="137"><li>Count these digits.</li></ol><pre>')
                return ('<div data-fragment-id="problem-description"><h1>' + title + '</h1>' + visible
                    + '</div><script>window.UiContextNew = ' + json.dumps(json.dumps(payload, ensure_ascii=False)) + ';</script>').encode()

            raw = source(sections)
            text, binding = bzoj_source_statement(raw, url, problem, contest, 'Native Chinese source and ASCII samples checked.')
            self.assertEqual(binding['version'], 2)
            self.assertEqual(binding['profile'], 'native-sections')
            self.assertEqual(binding['language'], 'zh')
            self.assertEqual(binding['source_label'], '后缀数组')
            self.assertIsNone(binding['source_division'])
            self.assertEqual(binding['omitted_mirror_placeholders'], {})
            self.assertIn('  4  2  \n', text)
            self.assertIn('Sample Output\n\n2\n\n输出解释:', text)
            path = root / 'inputs/source.html'
            path.write_bytes(raw)
            spec = {'problem_id': pid, 'contest_id': cid, 'url': url, 'source_path': 'inputs/source.html',
                    'source_sha256': digest(raw), 'review_note': 'Native Chinese source and ASCII samples checked.'}
            with sync_playwright() as runtime, runtime.chromium.launch() as browser:
                self.assertEqual(import_bzoj_statement(root, browser, spec, {cid: contest}, {pid: problem})['status'], 'checked')
                self.assertEqual(import_bzoj_statement(root, browser, spec, {cid: contest}, {pid: problem}), 'cached')
            prefix = root / 'inputs/judge-statements' / pid / 'statement'
            review = json.loads(prefix.with_suffix('.json').read_text())
            self.assertEqual(review['language'], 'zh')
            review['language'] = 'en'
            with self.assertRaisesRegex(ValueError, 'language differs'):
                validate_bzoj_review(root, prefix, review, problem, {cid: contest}, {pid: problem})
            with self.assertRaisesRegex(ValueError, 'visible statement differs'):
                bzoj_source_statement(raw.replace('输出解释: 模式出现两次。'.encode(), '输出解释: 此文本已改变。'.encode(), 1),
                                      url, problem, contest, spec['review_note'])
            with self.assertRaisesRegex(ValueError, 'complete native input'):
                bzoj_source_statement(source([(name, '' if name == 'Sample Output' else value) for name, value in sections]),
                                      url, problem, contest, spec['review_note'])
            with self.assertRaisesRegex(ValueError, 'different USACO division'):
                bzoj_source_statement(source([(name, 'silver' if name == 'Source' else value) for name, value in sections]),
                                      url, problem, contest, spec['review_note'])
            with self.assertRaisesRegex(ValueError, 'markup or media'):
                bzoj_source_statement(source([(name, value + '\n![lost](missing.gif)' if name == 'Sample Input' else value)
                                              for name, value in sections]), url, problem, contest, spec['review_note'])
            with self.assertRaisesRegex(ValueError, 'additional source sections'):
                bzoj_source_statement(source(sections + [('Scoring', 'Do not drop this.')]), url, problem, contest, spec['review_note'])
            description = ('Original prose: 135, 136,\n137. Count these digits.\n\nINPUT FORMAT:\nN\n'
                'SAMPLE INPUT:\n129 137\nOUTPUT FORMAT:\nTen counts\nSAMPLE OUTPUT:\n1 10 2 9 1 1 1 1 0 1')
            complete = [('Description', description)] + [(name, '') for name, _ in sections[1:-1]] + [('Source', '递推')]
            complete_text, complete_binding = bzoj_source_statement(source(complete, True), url, problem, contest, spec['review_note'])
            self.assertEqual(complete_binding['profile'], 'complete-description')
            self.assertIn('137. Count these digits.', complete_text)
            self.assertEqual(complete_binding['source_label'], '递推')
            self.assertEqual(len(complete_binding['omitted_mirror_placeholders']), 5)

    def test_historical_bzoj_native_text_rebuilds_and_rejects_source_and_layout_tampering(self):
        import html
        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'inputs').mkdir()
            (root / 'archive').mkdir()
            pid, cid = str(uuid4()), str(uuid4())
            title = '[Usaco2005 Open]Countable Numbers'
            description = ("Original source text with its ASCII table.\n\nPROBLEM NAME: cnums\n\nINPUT FORMAT:\n"
                "* Line 1: Two numbers\n\nSAMPLE INPUT (file cnums.in):\n\n  100\t105  \n\nOUTPUT FORMAT:\n"
                "* Line 1: A count\n\nSAMPLE OUTPUT (file cnums.out):\n\n5\n\nOUTPUT DETAILS:\n"
                "Num Binary  Count   Answer\n100 1100100    3      Yes\n101 1100101    4      Yes")
            placeholder = 'Input\nOutput\nSample Input\nSample Output\nSource'
            content = '# ' + title + '\r\n\r\n## Description\r\n\r\n' + description.replace('\n', '\r\r\n')
            for heading in ('Input', 'Output', 'Sample Input', 'Sample Output'):
                content += '\r\n\r\n## ' + heading + '\r\n\r\n' + placeholder.replace('\n', '\r\n')
            content += '\r\n\r\n## Hint\r\n\r\nN/A\r\n\r\n## Source\r\n\r\nbronze\r\n'
            payload = {'problemId': 'P1001', 'problemNumId': 1,
                       'pdoc': {'pid': 'P1001', 'docId': 1, 'domainId': 'noip2', 'hidden': False,
                                'title': title, 'content': content}}

            def source(data):
                return ('<title>' + title + ' - bzoj.org</title><div data-fragment-id="problem-description">'
                    '<h1>' + title + '</h1><h2>Description</h2><pre>' + html.escape(description) + '</pre>'
                    '<h2>Input</h2></div><script>window.UiContextNew = '
                    + json.dumps(json.dumps(data, ensure_ascii=False)) + ';</script>').encode()

            url = 'https://bzoj.org/d/noip2/p/P1001'
            problem = {'id': pid, 'title': 'Countable Numbers', 'link': {'qoj': 'https://qoj.ac/problem/9999'}}
            contest = {'id': cid, 'title': 'USACO 2005 US Open Contest (Bronze)', 'year': '2005',
                'contestLabel': 'US Open', 'category': ['Olympiad', 'USA Computing Olympiad (USACO)', 'Bronze Division'],
                'problems': [{'problemId': pid, 'index': 'A'}], 'materials': [], 'problemMaterials': []}
            catalog = {'contests': [contest], 'problems': [problem]}
            raw = source(payload)
            path = root / 'inputs/source.html'
            path.write_bytes(raw)
            spec = {'problem_id': pid, 'contest_id': cid, 'url': url, 'source_path': 'inputs/source.html',
                    'source_sha256': digest(raw), 'review_note': 'Checked title, edition, native text and all sample/table columns.'}
            with sync_playwright() as runtime, runtime.chromium.launch() as browser:
                imported = import_bzoj_statement(root, browser, spec, {cid: contest}, {pid: problem})
                self.assertEqual(imported['status'], 'checked')
                self.assertEqual(import_bzoj_statement(root, browser, spec, {cid: contest}, {pid: problem}), 'cached')
                native_md = (root / 'inputs/judge-statements' / pid / 'statement.md').read_text()
                reflowed_pdf = render_pdf(browser, problem['title'], native_md.replace('Count   Answer', 'Count Answer'),
                                          {}, 'en', include_title=False, preserve_preformatted=True)
            (root / 'inputs/catalog.json').write_text(json.dumps(catalog))
            (root / 'inputs/archive-index.json').write_text('{}')
            (root / 'selections.json').write_text('{}')
            args = Namespace(output=root, archive=root / 'archive', catalog=root / 'inputs/catalog.json',
                archive_index=root / 'inputs/archive-index.json', selections=root / 'selections.json',
                contest=[], extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            self.assertEqual(manifest['counts']['markdown_statement_ready'], 1)
            self.assertEqual(manifest['problems'][pid]['materials']['statement']['preferred_source']['source_family'], 'usaco-bzoj')
            checked = check_corpus(Namespace(output=root, archive=root / 'archive', selections=root / 'selections.json', check_pages=True))
            self.assertEqual(checked['compiled_pages_checked'], 1)
            prefix = root / 'inputs/judge-statements' / pid / 'statement'
            review = json.loads(prefix.with_suffix('.json').read_text())
            markdown = prefix.with_suffix('.md').read_text()
            self.assertIn('  100\t105  \n', markdown)
            prefix.with_suffix('.md').write_text(markdown.replace('Count   Answer', 'Count Answer'))
            with self.assertRaisesRegex(ValueError, 'native text, samples or whitespace'):
                validate_bzoj_review(root, prefix, review, problem, {cid: contest}, {pid: problem})
            prefix.with_suffix('.md').write_text(markdown)
            original_pdf = prefix.with_suffix('.pdf').read_bytes()
            prefix.with_suffix('.pdf').write_bytes(reflowed_pdf)
            with self.assertRaisesRegex(ValueError, 'ASCII spaces'):
                validate_bzoj_review(root, prefix, review, problem, {cid: contest}, {pid: problem})
            prefix.with_suffix('.pdf').write_bytes(original_pdf)
            with self.assertRaisesRegex(ValueError, 'unsupported media'):
                bzoj_source_statement(raw.replace(b'<pre>', b'<img src="missing.gif"><pre>', 1),
                                      url, problem, contest, spec['review_note'])
            # A different problem remains invalid even if the retained source
            # fingerprint is updated. A matching local file hash is insufficient.
            changed = json.loads(json.dumps(payload))
            changed['pdoc']['pid'] = 'P1002'
            with self.assertRaisesRegex(ValueError, 'identity disagree'):
                bzoj_source_statement(source(changed), url, problem, contest, spec['review_note'])
            changed = json.loads(json.dumps(payload))
            changed['pdoc']['content'] += '\r\n## Additional rules\r\nDo not omit this.\r\n'
            with self.assertRaisesRegex(ValueError, 'additional source sections'):
                bzoj_source_statement(source(changed), url, problem, contest, spec['review_note'])
            with self.assertRaisesRegex(ValueError, 'different USACO year'):
                bzoj_source_statement(raw, url, problem, {**contest, 'title': 'USACO 2006 US Open Contest (Bronze)', 'year': '2006'}, spec['review_note'])

    def test_archive_pdf_member_bytes_are_verified_against_the_source_zip(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive, inputs = root / 'archive', root / 'inputs'
            archive.mkdir()
            inputs.mkdir()
            pid, cid, aid = (str(uuid4()) for _ in range(3))
            with fitz.open() as document:
                page = document.new_page()
                page.insert_text((30, 30), 'Published solution A')
                page.draw_circle((100, 100), 20, fill=(1, 0, 0))
                page.insert_link({'kind': fitz.LINK_URI, 'from': fitz.Rect(30, 40, 160, 60),
                                  'uri': 'https://example.org/reference'})
                document.new_page().insert_text((30, 30), 'Continuation of A')
                original = document.tobytes()
            with fitz.open() as document:
                document.new_page().insert_text((30, 30), 'Unrelated solution B')
                wrong = document.tobytes()

            def package(member):
                stream = BytesIO()
                with ZipFile(stream, 'w') as container:
                    container.writestr('A-solution.pdf', member)
                    container.writestr('A-reference.cpp', '// Original accompanying code\n')
                return stream.getvalue()

            body = package(original)
            fingerprint = digest(body)
            (archive / fingerprint).write_bytes(body)
            archives = {aid: {'key': fingerprint, 'sha256': fingerprint, 'size': len(body),
                              'contentType': 'application/zip'}}
            index = inputs / 'archive-index.json'
            index.write_text(json.dumps(archives))
            url = 'https://example.org/solutions.zip'
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'year': '2000', 'category': ['Olympiad'],
                'problems': [{'problemId': pid, 'index': 'A'}], 'problemMaterials': [],
                'materials': [{'role': 'editorial', 'url': url, 'archiveId': aid}]}],
                'problems': [{'id': pid, 'title': 'Task', 'link': {}}]}
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            selected = {pid: {'editorial': {'contest_id': cid, 'url': url, 'source_sha256': fingerprint,
                                           'locator': {'archive_member': 'A-solution.pdf'}}}}
            selections = root / 'selections.json'
            selections.write_text(json.dumps(selected))
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            pdf = manifest['problems'][pid]['materials']['editorial']['pdf']
            self.assertEqual(pdf['kind'], 'archive_member')
            self.assertEqual((root / pdf['path']).read_bytes(), original)
            with fitz.open(root / pdf['path']) as document:
                self.assertEqual(len(document), 2)
                self.assertEqual(document[0].get_links()[0]['uri'], 'https://example.org/reference')
            check_args = Namespace(output=root, archive=archive, selections=selections, check_pages=True)
            checked = check_corpus(check_args)
            self.assertEqual(checked['archive_member_pdfs_checked'], 1)
            self.assertEqual(checked['compiled_pages_checked'], 2)
            store = PdfStore(root, archive, archives)
            for key, value in [('pages', [1, 1]), ('context_pages', [[1, 1]]),
                               ('regions', [{'page': 1, 'box': [0, 0, 100, 100]}])]:
                with self.assertRaisesRegex(ValueError, 'whole files'):
                    store.selected_pdf({'archiveId': aid, 'url': url},
                                       {'archive_member': 'A-solution.pdf', key: value})
            # Re-pin the ZIP and every source record while leaving the exported
            # PDF untouched. File hashes alone cannot detect this mismatch.
            changed = package(wrong)
            new_fingerprint = digest(changed)
            (archive / new_fingerprint).write_bytes(changed)
            archives[aid] = {'key': new_fingerprint, 'sha256': new_fingerprint, 'size': len(changed),
                             'contentType': 'application/zip'}
            index.write_text(json.dumps(archives))
            selections.write_text(json.dumps(selected).replace(fingerprint, new_fingerprint))
            (root / 'manifest.json').write_text(json.dumps(manifest).replace(fingerprint, new_fingerprint))
            markdown = root / 'problems' / (pid + '.md')
            markdown.write_text(markdown.read_text().replace(fingerprint, new_fingerprint))
            check_args.check_pages = False
            with self.assertRaisesRegex(ValueError, 'Archived PDF member content differs'):
                check_corpus(check_args)

    def test_historical_usaco_fall_date_comes_from_the_dated_title_with_season_year_retained(self):
        contest = {'title': 'USACO 2009 December Contest (Bronze)', 'year': '2010',
                   'contestLabel': 'December', 'category': ['Olympiad', 'Bronze Division']}
        self.assertEqual(tjsct_edition(contest), ('2009', 'December', 'bronze'))
        self.assertEqual(contest['year'], '2010')
        with self.assertRaisesRegex(ValueError, 'year, contest label or division'):
            tjsct_edition({**contest, 'year': '2011'})

    def test_historical_mirror_preserves_literal_text_and_rejects_reflowed_diagrams(self):
        import html

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = root / 'inputs'
            inputs.mkdir()
            archive = root / 'archive'
            archive.mkdir()
            cid, pids = str(uuid4()), [str(uuid4()), str(uuid4())]
            base = 'https://tjsct.wikidot.com'
            def source(url, title, content):
                raw = ('<title>' + title + ' - TJ Senior Computer Team</title><div id="page-content">'
                       + content + '</div><div id="license-area">Mirror license '
                       '<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC BY-SA</a></div>').encode()
                path = inputs / (digest(url) + '.html')
                path.write_bytes(raw)
                path.with_suffix('.json').write_text(json.dumps({'url': url, 'resolved_url': url,
                                                               'status': 200, 'sha256': digest(raw)}))
                return {'url': url, 'path': str(path.relative_to(root)), 'sha256': digest(raw)}
            index = source(base + '/usaco', 'Usaco', '<a href="/usaco-open11">Open 2011</a>')
            parent = source(base + '/usaco-open11', 'Usaco Open11',
                            '<a href="/usaco-open11-bronze">Bronze Problems</a>')
            prefix_text = 'BRONZE PROBLEMS\nTwo problems numbered 11 through 12\n\n'
            unit = ('Problem {number}: Task {letter} [Author, 2011]\n\nA   B\n|   |\n+---+\n\n'
                    'PROBLEM NAME: task{letter}\nINPUT FORMAT:\nRead N.\nSAMPLE INPUT (file task.in):\n2\n\n'
                    'OUTPUT FORMAT:\nPrint N.\nSAMPLE OUTPUT (file task.out):\n2\n\n')
            text = prefix_text + ''.join(unit.format(number=n, letter=l) for n, l in [(11, 'A'), (12, 'B')])
            page = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze', '<pre>\n' + html.escape(text) + '</pre>')
            problems = {pid: {'id': pid, 'title': 'Task ' + letter, 'link': {'qoj': 'https://qoj.ac/problem/' + str(i + 1)}}
                        for i, (pid, letter) in enumerate(zip(pids, 'AB'))}
            contest = {'id': cid, 'title': 'USACO 2011 US Open Contest (Bronze)', 'year': '2011',
                'category': ['Olympiad', 'USA Computing Olympiad (USACO)', 'Bronze Division'],
                'contestLabel': 'US Open', 'link': {}, 'materials': [],
                'problems': [{'problemId': pid, 'index': letter} for pid, letter in zip(pids, 'AB')]}
            binding, units = bind_tjsct_source(root, contest, problems, index, parent, page)
            self.assertEqual(binding['covered_members'], 2)
            points_page = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze', '<pre>\n'
                + html.escape(text.replace('Task A [Author', 'Task A [25 points] [Author')) + '</pre>')
            points_binding, points_units = bind_tjsct_source(root, contest, problems, index, parent, points_page)
            self.assertEqual(set(points_units), set(pids))
            self.assertIn('[25 points]', points_binding['members'][0]['heading'])
            self.assertIn('[25 points]', points_units[pids[0]]['text'])
            navigation_page = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze',
                '<p>Part of <a href="/usaco-open11">USACO Open 2011</a></p><pre>\n' + html.escape(text) + '</pre>')
            navigation_binding, navigation_units = bind_tjsct_source(root, contest, problems, index, parent, navigation_page)
            self.assertEqual(navigation_units, units)
            self.assertEqual(navigation_binding['source_navigation']['url'], parent['url'])
            related_page = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze', '<pre>\n'
                + html.escape(text) + '</pre><h2>Related Pages</h2><p>'
                '<a href="/usaco-open11-silver">OPEN11 Silver Problems</a><br/>'
                '<a href="/usaco-open11-gold">OPEN11 Gold Problems</a></p>')
            related_binding, related_units = bind_tjsct_source(root, contest, problems, index, parent, related_page)
            self.assertEqual(related_units, units)
            self.assertEqual(len(related_binding['source_related_navigation']['links']), 2)
            extra_related = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze', '<pre>\n'
                + html.escape(text) + '</pre><h2>Related Pages</h2><p>'
                '<a href="/usaco-open11-silver">OPEN11 Silver Problems</a> Additional task instructions.</p>')
            with self.assertRaisesRegex(ValueError, 'extra source prose'):
                bind_tjsct_source(root, contest, problems, index, parent, extra_related)
            bad_navigation = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze',
                '<p>Part of <a href="/usaco-open10">USACO Open 2011</a></p><pre>\n' + html.escape(text) + '</pre>')
            with self.assertRaisesRegex(ValueError, 'extra source prose'):
                bind_tjsct_source(root, contest, problems, index, parent, bad_navigation)
            extra_prose = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze',
                '<p>Additional statement instructions.</p><pre>\n' + html.escape(text) + '</pre>')
            with self.assertRaisesRegex(ValueError, 'extra source prose'):
                bind_tjsct_source(root, contest, problems, index, parent, extra_prose)
            figure_page = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze', '<pre>\n'
                + html.escape(text).replace('PROBLEM NAME: taskB', '</pre><img src="https://example.org/figure.gif"/>'
                                            '<pre>\nPROBLEM NAME: taskB') + '</pre>')
            figure_binding, figure_units = bind_tjsct_source(root, contest, problems, index, parent, figure_page)
            self.assertEqual(len(figure_binding['source_images']), 1)
            self.assertEqual(figure_units[pids[0]]['source_images'], [])
            self.assertEqual(len(figure_units[pids[1]]['source_images']), 1)
            page = source(base + '/usaco-open11-bronze', 'Usaco Open11 Bronze', '<pre>\n' + html.escape(text) + '</pre>')
            subset_problems = {**problems, pids[1]: {**problems[pids[1]], 'title': 'An unresolved translated title'}}
            subset_binding, subset_units = bind_tjsct_source(root, contest, subset_problems, index, parent, page)
            self.assertEqual(set(subset_units), {pids[0]})
            self.assertEqual(subset_binding['unmatched_source_members'][0]['title'], 'Task B')
            alias = {'contest_id': cid, 'problem_id': pids[1], 'catalog_index': 'B',
                'catalog_title': subset_problems[pids[1]]['title'], 'source_title': 'Task B',
                'problem_number': 12, 'problem_name': 'taskB',
                'unit_sha256': units[pids[1]]['locator']['unit_sha256'], 'review_note': 'Explicit fixture alias.'}
            alias_path = root / 'aliases.json'
            alias_path.write_text(json.dumps([alias]))
            with patch('corpus.sources.tjsct_corpus_statements.DEFAULT_ALIASES', alias_path):
                reviewed, selected_alias = bind_tjsct_source(root, contest, subset_problems, index, parent, page)
                self.assertEqual(reviewed['covered_members'], 2)
                self.assertEqual(selected_alias[pids[1]]['locator']['source_title_alias'], alias)
                alias_path.write_text(json.dumps([{**alias, 'unit_sha256': '0' * 64}]))
                _, selected_alias = bind_tjsct_source(root, contest, subset_problems, index, parent, page)
                self.assertNotIn(pids[1], selected_alias)
            for pid, selected in units.items():
                prefix = inputs / 'judge-statements' / pid / 'statement'
                prefix.parent.mkdir(parents=True)
                markdown = literal_markdown(selected['text'])
                with fitz.open() as document:
                    document.new_page().insert_text((20, 40), selected['text'], fontname='cour', fontsize=8)
                    pdf = document.tobytes()
                    verify_grid(document, selected['text'])
                parts = {'html': (root / page['path']).read_bytes(), 'md': markdown.encode(), 'pdf': pdf}
                review = {'contest_id': cid, 'judge': 'qoj', 'judge_url': problems[pid]['link']['qoj'],
                    'url': page['url'], 'method': 'markdown', 'language': 'en', 'assets': [],
                    'source_family': 'usaco-tjsct', 'source_binding': binding, 'locator': selected['locator'],
                    'render_options': {'include_title': False, 'preserve_preformatted': True},
                    **{key + '_sha256': digest(value) for key, value in parts.items()}}
                for extension, data in parts.items():
                    prefix.with_suffix('.' + extension).write_bytes(data)
                prefix.with_suffix('.json').write_text(json.dumps(review))
            catalog = {'contests': [contest], 'problems': list(problems.values())}
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            archive_index = inputs / 'archive-index.json'
            archive_index.write_text('{}')
            selections = root / 'selections.json'
            selections.write_text('{}')
            args = Namespace(contest=[], output=root, archive=archive, archive_index=archive_index,
                             selections=selections, extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            self.assertEqual(manifest['counts']['markdown_statement_ready'], 2)
            self.assertEqual(manifest['counts']['contest_statement_pdf'], 1)
            check_corpus(Namespace(output=root, archive=archive, selections=selections, check_pages=True))
            selected = units[pids[0]]
            self.assertIn('A   B\n|   |\n+---+', selected['text'])
            self.assertNotIn('Problem 12', selected['text'])
            with self.assertRaisesRegex(ValueError, 'year, contest label or division'):
                bind_tjsct_source(root, {**contest, 'year': '2012'}, problems, index, parent, page)
            with self.assertRaisesRegex(ValueError, 'source task order'):
                bind_tjsct_source(root, {**contest, 'problems': contest['problems'][::-1]}, problems, index, parent, page)
            with fitz.open() as damaged:
                damaged.new_page().insert_text((20, 40), selected['text'].replace('A   B', 'A B'), fontname='cour', fontsize=8)
                with self.assertRaisesRegex(ValueError, 'ASCII diagram grid'):
                    verify_grid(damaged, selected['text'])
            prefix = inputs / 'judge-statements' / pids[0] / 'statement'
            markdown = prefix.with_suffix('.md').read_text().replace('A   B', 'A B')
            prefix.with_suffix('.md').write_text(markdown)
            review = json.loads(prefix.with_suffix('.json').read_text())
            review['md_sha256'] = digest(markdown)
            prefix.with_suffix('.json').write_text(json.dumps(review))
            with self.assertRaisesRegex(ValueError, 'source whitespace'):
                export(args, catalog, {})
            october_contest = {**contest, 'title': 'USACO 2011 October Contest (Gold)',
                'contestLabel': 'October', 'category': ['Olympiad', 'USA Computing Olympiad (USACO)', 'Gold Division']}
            october_index = source(base + '/usaco', 'Usaco', '<a href="/usaco-oct11">October 2011</a>')
            october_parent = source(base + '/usaco-oct11', 'Usaco Oct11', '<a href="/usaco-oct11-gold">Problems</a>')
            october_page = source(base + '/usaco-oct11-gold', 'Usaco Oct11 Gold',
                '<pre>\n' + html.escape(text.replace('BRONZE PROBLEMS', 'GOLD PROBLEMS')) + '</pre>')
            october_binding, october_units = bind_tjsct_source(root, october_contest, problems,
                october_index, october_parent, october_page)
            self.assertEqual(set(october_units), set(pids))
            self.assertEqual(october_binding['parent_link_label'], 'Problems')
            wrong_division_page = source(base + '/usaco-oct11-gold', 'Usaco Oct11 Gold', '<pre>\n' + html.escape(text) + '</pre>')
            with self.assertRaisesRegex(ValueError, 'printed historical packet division'):
                bind_tjsct_source(root, october_contest, problems, october_index, october_parent, wrong_division_page)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for literal PDF conversion.')
    def test_literal_pdf_keeps_a_long_character_grid_on_one_page_and_rejects_wide_lines(self):
        from playwright.sync_api import sync_playwright

        text = ('A   B\n|   |\n+---+\n\n' * 25)
        with sync_playwright() as runtime, runtime.chromium.launch() as browser:
            raw = render_pdf(browser, 'Grid', literal_markdown(text), {},
                             include_title=False, preserve_preformatted=True)
            with fitz.open(stream=raw) as document:
                self.assertEqual(len(document), 1)
                self.assertGreater(document[0].rect.height, 842)
                verify_grid(document, text)
            with self.assertRaisesRegex(ValueError, 'printable page width'):
                render_pdf(browser, 'Wide grid', literal_markdown('X' * 300 + '\n'), {},
                           include_title=False, preserve_preformatted=True)
            wide = 'X' * 300 + '\n' + ' | ' * 100 + '\n'
            raw = render_pdf(browser, 'Wide grid', literal_markdown(wide), {}, include_title=False,
                             preserve_preformatted=True, allow_wide_preformatted=True)
            with fitz.open(stream=raw) as document:
                self.assertGreater(document[0].rect.width, 595)
                verify_grid(document, wide)

    def test_usaco_archive_binding_recovers_both_roles_and_rejects_incomplete_or_changed_sources(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            inputs = root / 'inputs'
            inputs.mkdir()
            archive = root / 'archive'
            archive.mkdir()
            cid, pids = str(uuid4()), [str(uuid4()), str(uuid4())]
            archive_url = 'https://usaco.org/index.php?page=open23results'
            panels = [('<div class="historypanel"><h1>' + str(i + 1) + '</h1><b>Task ' + letter + '</b>'
                '<a href="index.php?page=viewproblem2&amp;cpid=' + str(100 + i) + '">View problem</a>'
                '<a href="current/data/sol_' + letter + '.html">Solution</a></div>') for i, letter in enumerate('AB')]
            body = ('<h2>USACO 2023 US Open Contest, Bronze</h2>' + ''.join(panels)).encode()
            source_path = inputs / 'organizer.html'
            source_path.write_bytes(body)
            problems = {pid: {'id': pid, 'title': 'Task ' + letter, 'link': {'qoj': 'https://qoj.ac/problem/' + str(i + 1)}}
                        for i, (pid, letter) in enumerate(zip(pids, 'AB'))}
            contest = {'id': cid, 'title': 'USACO 2023 US Open Contest (Bronze)', 'year': '2023',
                'category': ['Olympiad', 'USA Computing Olympiad (USACO)', 'Bronze Division'],
                'contestLabel': 'US Open', 'link': {'official': archive_url},
                'problems': [{'problemId': pid, 'index': letter} for pid, letter in zip(pids, 'AB')],
                'materials': [], 'problemMaterials': [
                    {'problemId': pid, 'role': 'statement', 'url': problems[pid]['link']['qoj']} for pid in pids]}
            binding = archive_binding(contest, problems, body, archive_url, 'inputs/organizer.html')
            for item in binding['problems']:
                for role in ('statement', 'editorial'):
                    pid = item['problem_id']
                    prefix = inputs / 'html' / pid / role
                    prefix.parent.mkdir(parents=True, exist_ok=True)
                    html = ('<p>' + item['title'] + ' ' + role + '. Given a list of numbers, print the largest sum of two different elements.</p>').encode()
                    markdown = item['title'] + ' ' + role + '. Given a list of numbers, print the largest sum of two different elements.\n'
                    with fitz.open() as document:
                        document.new_page().insert_text((20, 40), markdown.strip())
                        pdf = document.tobytes()
                    review = {'contest_id': cid, 'url': item[role + '_url'], 'language': 'en', 'locator': None,
                        'assets': [], 'organizer': 'usaco', 'organizer_binding': binding,
                        'html_sha256': digest(html), 'md_sha256': digest(markdown), 'pdf_sha256': digest(pdf)}
                    for extension, data in [('html', html), ('md', markdown.encode()), ('pdf', pdf),
                                             ('json', json.dumps(review).encode())]:
                        prefix.with_suffix('.' + extension).write_bytes(data)
            catalog = {'contests': [contest], 'problems': list(problems.values())}
            catalog_path = inputs / 'catalog.json'
            catalog_path.write_text(json.dumps(catalog))
            saved_catalog = catalog_path.read_bytes()
            index = inputs / 'archive-index.json'
            index.write_text('{}')
            selections = root / 'selections.json'
            selections.write_text('{}')
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            self.assertEqual(manifest['counts']['markdown_statement_ready'], 2)
            self.assertEqual(manifest['counts']['markdown_editorial_ready'], 2)
            self.assertEqual(manifest['counts']['contest_statement_pdf'], 1)
            self.assertEqual(manifest['counts']['contest_editorial_pdf'], 1)
            check_corpus(Namespace(output=root, archive=archive, selections=selections, check_pages=True))
            self.assertEqual(catalog_path.read_bytes(), saved_catalog)
            review = json.loads((inputs / 'html' / pids[0] / 'editorial.json').read_text())
            with self.assertRaisesRegex(ValueError, 'statement/editorial source differs'):
                validate_usaco_binding(root, {**review, 'url': binding['problems'][0]['statement_url']},
                                       problems[pids[0]], 'editorial', {cid: contest}, problems)
            with self.assertRaisesRegex(ValueError, 'inside saved inputs'):
                validate_usaco_binding(root, {**review, 'organizer_binding': {**binding, 'archive_path': '../outside'}},
                                       problems[pids[0]], 'editorial', {cid: contest}, problems)
            with self.assertRaisesRegex(ValueError, 'entire catalog contest'):
                archive_binding(contest, problems, body.replace(panels[1].encode(), b''), archive_url, 'inputs/organizer.html')
            with self.assertRaisesRegex(ValueError, 'edition and division'):
                archive_binding({**contest, 'year': '2024'}, problems, body, archive_url, 'inputs/organizer.html')
            with self.assertRaisesRegex(ValueError, 'title, ordinal, or catalog index'):
                archive_binding({**contest, 'problems': contest['problems'][::-1]}, problems, body, archive_url, 'inputs/organizer.html')
            source_path.write_bytes(body + b'changed')
            with self.assertRaisesRegex(ValueError, 'organizer archive changed'):
                check_corpus(Namespace(output=root, archive=archive, selections=selections, check_pages=False))

    def test_judge_booklet_excerpt_retains_original_link_figures_and_physical_pages(self):
        from bs4 import BeautifulSoup

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'archive'
            archive.mkdir()
            inputs = root / 'inputs'
            inputs.mkdir()
            pid, cid = str(uuid4()), str(uuid4())
            judge = 'https://atcoder.jp/contests/review/tasks/review_a'
            linked = 'http://example.org/tasks.pdf'
            url = 'https://example.org/tasks.pdf'
            html = ('<div id="task-statement"><a href="' + linked + '">Official English</a></div>').encode()
            link = BeautifulSoup(html, 'lxml').select_one('a')
            with fitz.open() as document:
                document.new_page().insert_text((20, 40), 'Shared credits')
                document.new_page().insert_text((20, 40), 'Another task')
                page = document.new_page()
                page.insert_text((20, 40), 'Task A with a figure')
                page.draw_rect(fitz.Rect(30, 70, 80, 120), fill=(0, 0, 1))
                original = document.tobytes()
                with fitz.open() as excerpt:
                    for number in (0, 2):
                        insert_pdf_pages(excerpt, document, from_page=number, to_page=number)
                    pdf = copied_pdf_bytes(excerpt)
            original_path = inputs / 'booklet.pdf'
            original_path.write_bytes(original)
            prefix = inputs / 'judge-statements' / pid / 'statement'
            prefix.parent.mkdir(parents=True)
            prefix.with_suffix('.html').write_bytes(html)
            prefix.with_suffix('.pdf').write_bytes(pdf)
            review = {'judge': 'atcoder', 'judge_url': judge, 'url': url, 'contest_id': cid,
                'method': 'pdf', 'language': 'en', 'assets': [],
                'locator': {'pages': [3, 3], 'context_pages': [[1, 1]]},
                'html_sha256': digest(html), 'pdf_sha256': digest(pdf),
                'original_pdf': {'path': 'inputs/booklet.pdf', 'sha256': digest(original),
                    'source_link': {'selector': '#task-statement a[href]', 'url': linked,
                                    'element_sha256': digest(str(link))}}}
            prefix.with_suffix('.json').write_text(json.dumps(review))
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'category': ['Olympiad'], 'year': '2000',
                'problems': [{'index': 'A', 'problemId': pid}], 'materials': [],
                'problemMaterials': [{'problemId': pid, 'role': 'statement', 'url': judge}]}],
                'problems': [{'id': pid, 'title': 'Task A', 'link': {'atcoder': judge}}]}
            index = inputs / 'archive-index.json'
            index.write_text('{}')
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            selections = root / 'selections.json'
            selections.write_text('{}')
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            record = manifest['problems'][pid]['materials']['statement']['pdf']
            self.assertEqual(record['kind'], 'excerpt')
            self.assertEqual(record['source']['source_sha256'], digest(original))
            self.assertTrue(any(p['source_page'] == 3 for p in record['visual_pages']))
            with fitz.open(root / record['path']) as selected:
                self.assertEqual(len(selected), 2)
                self.assertNotIn('Another task', ''.join(p.get_text() for p in selected))
            checked = check_corpus(Namespace(output=root, archive=archive, selections=selections, check_pages=True))
            self.assertEqual(checked['compiled_pages_checked'], 2)
            self.assertEqual(original_path.read_bytes(), original)
            altered = json.loads((root / 'manifest.json').read_text())
            altered['problems'][pid]['materials']['statement']['preferred_source']['original_pdf']['sha256'] = '0' * 64
            (root / 'manifest.json').write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, 'Judge booklet provenance differs'):
                check_corpus(Namespace(output=root, archive=archive, selections=selections, check_pages=False))
            (root / 'manifest.json').write_text(json.dumps(manifest))
            original_path.write_bytes(original + b'changed')
            with self.assertRaisesRegex(ValueError, 'original changed'):
                check_corpus(Namespace(output=root, archive=archive, selections=selections, check_pages=False))
            original_path.write_bytes(original)
            broken = {**review, 'original_pdf': {**review['original_pdf'], 'path': '../outside.pdf'}}
            prefix.with_suffix('.json').write_text(json.dumps(broken))
            with self.assertRaisesRegex(ValueError, 'inside saved inputs'):
                export(args, catalog, {})
            broken = {**review, 'original_pdf': {**review['original_pdf'], 'source_link': {
                **review['original_pdf']['source_link'], 'element_sha256': '0' * 64}}}
            prefix.with_suffix('.json').write_text(json.dumps(broken))
            with self.assertRaisesRegex(ValueError, 'fingerprinted judge-page link'):
                export(args, catalog, {})

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_codeforces_unlinked_url_stays_literal_without_losing_real_links_or_targets(self):
        from bs4 import BeautifulSoup

        source = ('<div><p>Details at <a>https://example.org/grammar</a>.</p>'
                  '<p><a href="https://example.org/reference" title="Reference">Reference</a> '
                  '<a id="note">Named target</a> <a name="legacy">Legacy target</a>.</p></div>')
        soup = BeautifulSoup(source, 'lxml')
        block = soup.select_one('div')
        original_text = block.get_text()
        normalize_codeforces_content(block, soup, 'https://example.org/task')
        self.assertEqual(block.get_text(), original_text)
        self.assertEqual(block.select_one('a[href]')['href'], 'https://example.org/reference')
        self.assertEqual(block.select_one('a[href]')['title'], 'Reference')
        self.assertIsNotNone(block.select_one('a#note'))
        self.assertIsNotNone(block.select_one('a[name="legacy"]'))
        # Conversion covers the literal URL and a genuine link. Named anchors
        # are checked above for exact preservation by the source normalizer.
        fragment = str(block.select_one('p')) + '<p>' + str(block.select_one('a[href]')) + '</p>'
        markdown = checked_markdown(fragment, 'https://example.org/task')
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
        expected = comparable(json.loads(pandoc(fragment, HTML, 'json'))['blocks'], from_html=True)
        self.assertEqual(actual, expected)
        serialized = json.dumps(expand_html_blocks(actual))
        self.assertIn('https://example.org/grammar', serialized)
        self.assertEqual(serialized.count('"t": "Link"'), 1)

    def test_codeforces_literal_hash_is_portable_without_changing_macro_parameters_or_code(self):
        from bs4 import BeautifulSoup

        source = (r'$$$\texttt{#}$$$ and $$$\mathtt{#}$$$; '
                  r'$$$\def\f#1{\texttt{#1}}\f{A}$$$; $$$\texttt{\#}$$$')
        converted = convert_codeforces_math(source)
        self.assertEqual(converted, r'$\texttt{\#}$ and $\mathtt{\#}$; '
                         r'$\def\f#1{\texttt{#1}}\f{A}$; $\texttt{\#}$')
        soup = BeautifulSoup('<div><p>' + source + '</p><pre><code>'
                             + r'$$$\texttt{#}$$$' + '</code></pre></div>', 'lxml')
        block = soup.select_one('div')
        self.assertTrue(source_literal_math_revision_needed(block))
        normalize_codeforces_content(block, soup, 'https://codeforces.com/contest/1/problem/A')
        self.assertEqual(block.select_one('pre').get_text(), r'$$$\texttt{#}$$$')
        self.assertEqual(block.select_one('p').get_text(), converted)
        self.assertFalse(source_literal_math_revision_needed(block))

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_codeforces_literal_hash_refreshes_only_affected_legacy_receipts(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pid, cid = str(uuid4()), str(uuid4())
            judge = 'https://codeforces.com/contest/100/problem/A'
            task = {'id': pid, 'title': 'Task A', 'link': {'cf': judge}}
            prefix = root / 'inputs/judge-statements' / pid / 'statement'
            prefix.parent.mkdir(parents=True)
            with fitz.open() as document:
                document.new_page().insert_text((20, 40), 'Task A #')
                pdf = document.tobytes()
            sources = CodeforcesSources(root)
            try:
                for formula, expected in [(r'$$$n+1$$$', 'cached'), (r'$$$\texttt{#}$$$', 'checked')]:
                    html = ('<div class="problem-statement"><div class="header"><div class="title">A. Task A</div></div>'
                            '<div class="input-specification"><p>Read ' + formula + '.</p></div></div>').encode()
                    parts = {'html': html, 'md': b'Legacy generated Markdown.\n', 'pdf': pdf}
                    receipt = {'judge': 'cf', 'judge_url': judge, 'url': judge + '?locale=en',
                               'contest_id': cid, 'method': 'html', 'language': 'en',
                               'render_version': 8, 'converter_version': 5, 'assets': [],
                               **{key + '_sha256': digest(value) for key, value in parts.items()}}
                    for extension, data in parts.items():
                        prefix.with_suffix('.' + extension).write_bytes(data)
                    prefix.with_suffix('.json').write_text(json.dumps(receipt))
                    old = prefix.with_suffix('.json').read_bytes()
                    page = Page(judge + '?locale=en', html.decode(), '2026-12-01T00:00:00Z')
                    with patch.object(sources.transport, 'get', return_value=page) as fetch, \
                            patch('corpus.sources.import_codeforces_corpus_html.render_pdf', return_value=pdf):
                        self.assertEqual(import_codeforces_task(root, sources, None, task,
                            {'contest_id': cid}, None), expected)
                        if expected == 'cached':
                            fetch.assert_not_called()
                            self.assertEqual(prefix.with_suffix('.json').read_bytes(), old)
                        else:
                            self.assertIn(r'\texttt{\#}', prefix.with_suffix('.md').read_text())
                            self.assertEqual(json.loads(prefix.with_suffix('.json').read_text())['converter_version'], 6)
            finally:
                sources.close()

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for source block comparisons.')
    def test_repository_editorial_retains_comment_code_context_and_whitespace(self):
        cpp = b'/*\r\nA. Task A\r\n\r\nSolution by writer\r\n\r\n  a --> b\r\nx < y\r\n*/\r\n\r\nint main() {\treturn 0;} // ```\r\n'
        readme = b'# Shared context\r\n\r\nCredit: writer\r\n'
        source = {'repository_url': 'https://github.com/writer/editorials', 'revision': 'a' * 40,
                  'file': 'A/Source.cpp', 'source_sha256': digest(cpp), 'readme_sha256': digest(readme),
                  'git_blob_sha1': hashlib.sha1(b'blob ' + str(len(cpp)).encode() + b'\0' + cpp).hexdigest(),
                  'heading': 'A. Task A', 'author': 'writer'}
        result = repository_markdown(source, cpp, readme)
        document = json.loads(pandoc(result, MARKDOWN, 'json'))
        blocks = [node['c'][1] for node in document['blocks'] if node['t'] == 'CodeBlock']
        explanation, implementation = cpp.decode().replace('\r\n', '\n')[2:].split('*/', 1)
        self.assertEqual(blocks, [explanation, implementation])
        self.assertTrue(result.startswith('# Shared context\n\nCredit: writer\n'))
        with self.assertRaisesRegex(ValueError, 'source bytes differ'):
            repository_markdown(source, cpp + b' ', readme)
        with self.assertRaisesRegex(ValueError, r'safe C\+\+ source path'):
            repository_markdown({**source, 'file': '../A.cpp'}, cpp, readme)
        for illustration in [b'![Source diagram](diagram.png)', b'![Source diagram][figure]\n[figure]: diagram.png',
                             b'<svg><path d="M 0 0 L 1 1"/></svg>']:
            illustrated = readme + b'\n' + illustration + b'\n'
            with self.assertRaisesRegex(ValueError, 'explicit asset review'):
                repository_markdown({**source, 'readme_sha256': digest(illustrated)}, cpp, illustrated)
        broken = readme + b'\n```text\nAn unclosed source fence\n'
        with self.assertRaisesRegex(ValueError, 'Markdown parsing changed'):
            repository_markdown({**source, 'readme_sha256': digest(broken)}, cpp, broken)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for source block comparisons.')
    def test_repository_editorial_bindings_original_pdf_and_packet_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'archive'
            archive.mkdir()
            inputs = root / 'inputs'
            inputs.mkdir()
            snapshot = root / 'snapshot'
            snapshot.mkdir()
            readme = b'# Shared introduction\n\nPublished credit.\n'
            (snapshot / 'README.md').write_bytes(readme)
            cid, aid = str(uuid4()), str(uuid4())
            pids = [str(uuid4()), str(uuid4())]
            publication = 'https://codeforces.com/gym/100/attachments'
            repository = 'https://github.com/writer/editorials'
            page = (f'<div id="sidebar"><div class="sidebar-menu">'
                    f'<a href="{repository}">Tutorial (en)</a></div></div>').encode()
            cached = inputs / 'cf-source-cache' / (digest(publication.encode()) + '.html')
            cached.parent.mkdir()
            cached.write_bytes(page)
            cached.with_suffix('.json').write_text(json.dumps({'url': publication,
                'resolved_url': publication, 'sha256': digest(page)}))
            with fitz.open() as document:
                document.new_page().insert_text((20, 40), 'Original task A explanation')
                original = document.tobytes()
            fingerprint = digest(original)
            (archive / fingerprint).write_bytes(original)
            index = inputs / 'archive-index.json'
            index.write_text(json.dumps({aid: {'key': fingerprint, 'sha256': fingerprint,
                'size': len(original), 'contentType': 'application/pdf'}}))
            sources, problems = [], []
            for pid, letter in zip(pids, 'AB'):
                judge = f'https://codeforces.com/gym/100/problem/{letter}'
                cpp = f'/*\n{letter}. Task {letter}\n\nSolution by writer\n\nProof for {letter}.\n*/\nint {letter.lower()} = 1;\n'.encode()
                member = letter + '/Source.cpp'
                target = snapshot / member
                target.parent.mkdir()
                target.write_bytes(cpp)
                sources.append({'problem_id': pid, 'contest_id': cid, 'judge_url': judge,
                    'publication_url': publication, 'repository_url': repository, 'revision': 'a' * 40,
                    'file': member, 'source_sha256': digest(cpp), 'readme_sha256': digest(readme),
                    'git_blob_sha1': hashlib.sha1(b'blob ' + str(len(cpp)).encode() + b'\0' + cpp).hexdigest(),
                    'heading': f'{letter}. Task {letter}', 'author': 'writer', 'kind': 'community', 'language': 'en'})
                problems.append({'id': pid, 'title': 'Task ' + letter, 'link': {'cf': judge}})
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'category': ['ICPC'], 'year': '2000',
                'problems': [{'problemId': pid, 'index': letter} for pid, letter in zip(pids, 'AB')],
                'problemMaterials': [{'role': 'editorial', 'problemId': pids[0],
                    'url': 'https://example.org/original.pdf', 'archiveId': aid}]}], 'problems': problems}
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            registry = root / 'repository-bindings.json'
            registry.write_text(json.dumps({'schema_version': 1, 'sources': sources}))
            selections = root / 'selections.json'
            selections.write_text('{}')
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                selections=selections, extract=True, assemble=True, scan_visuals=True,
                repository_editorials=registry)
            export(args, catalog, {})
            memberships = {pid: [{'contest_id': cid, 'index': letter, 'group_id': None}]
                           for pid, letter in zip(pids, 'AB')}
            for source, problem in zip(sources, problems):
                def rendered(*values, **options):
                    with fitz.open() as document:
                        letter = source['heading'][0]
                        content = ('Shared introduction\nPublished credit.\n' + source['heading']
                                   + '\nSolution by writer\nProof for ' + letter + '.\nint '
                                   + letter.lower() + ' = 1;')
                        document.new_page().insert_text((20, 40), content)
                        return document.tobytes()
                with patch('corpus.sources.import_repository_corpus_editorials.render_pdf', rendered):
                    self.assertEqual(import_repository_editorial(root, snapshot, source, problem,
                        memberships[problem['id']], None, registry), 'checked')
            manifest = export(args, catalog, {})
            first = manifest['problems'][pids[0]]['materials']['editorial']
            second = manifest['problems'][pids[1]]['materials']['editorial']
            self.assertEqual(first['pdf']['sha256'], fingerprint)
            self.assertEqual(first['pdf']['kind'], 'archived')
            self.assertEqual(first['preferred_source']['editorial_kind'], 'community')
            self.assertEqual(second['pdf']['kind'], 'rendered_source')
            packet = manifest['contests'][cid]['materials']['editorial']['pdf']
            with fitz.open(root / packet['path']) as document:
                self.assertIn('Original task A', document[0].get_text())
                self.assertIn('B. Task B', document[1].get_text())
            check = Namespace(output=root, archive=archive, selections=selections,
                              repository_editorials=registry, check_pages=True)
            self.assertEqual(check_corpus(check)['source_receipts']['repository-editorials'], 2)
            saved = {pid: (root / 'problems' / (pid + '.md')).read_bytes() for pid in pids}
            self.assertEqual(export(args, catalog, {}), manifest)
            self.assertEqual(saved, {pid: (root / 'problems' / (pid + '.md')).read_bytes() for pid in pids})
            path = root / 'problems' / (pids[0] + '.md')
            path.write_text(path.read_text().replace('"kind": "community"', '"kind": "official"'))
            with self.assertRaisesRegex(ValueError, 'Repository editorial content or provenance'):
                check_corpus(check)
            path.write_bytes(saved[pids[0]])
            receipt = inputs / 'repository-editorials' / pids[1] / 'editorial.json'
            review = json.loads(receipt.read_text())
            with fitz.open() as truncated:
                truncated.new_page().insert_text((20, 40), 'B. Task B, with the proof and implementation lost.')
                broken = truncated.tobytes()
            pdf_path = receipt.with_suffix('.pdf')
            original_rendering = pdf_path.read_bytes()
            pdf_path.write_bytes(broken)
            receipt.write_text(json.dumps({**review, 'pdf_sha256': digest(broken)}))
            with self.assertRaisesRegex(ValueError, 'PDF text no longer matches'):
                validate_repository_review(root, problems[1], memberships[pids[1]], registry)
            pdf_path.write_bytes(original_rendering)
            receipt.write_text(json.dumps(review))
            changed = page.replace(repository.encode(), b'https://github.com/other/editorials')
            cached.write_bytes(changed)
            cached.with_suffix('.json').write_text(json.dumps({'url': publication,
                'resolved_url': publication, 'sha256': digest(changed)}))
            with self.assertRaisesRegex(ValueError, 'does not identify this editorial repository'):
                validate_repository_review(root, problems[0], memberships[pids[0]], registry)

    def test_document_conversion_keeps_original_and_checks_rendered_excerpt(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'archive'
            archive.mkdir()
            inputs = root / 'inputs'
            inputs.mkdir()
            pid, cid, aid = (str(uuid4()) for _ in range(3))
            source = b'Synthetic archived Word document fixture'
            fingerprint = digest(source)
            (archive / fingerprint).write_bytes(source)
            rendered = inputs / 'converted.pdf'
            with fitz.open() as document:
                page = document.new_page(width=200, height=200)
                page.insert_text((10, 20), 'Shared instructions')
                page = document.new_page(width=200, height=200)
                page.insert_text((10, 20), 'Problem A')
                page.draw_circle((80, 80), 20, fill=(0, 1, 0))
                document.save(rendered)
            render = {'path': 'inputs/converted.pdf', 'sha256': digest(rendered.read_bytes()),
                      'source_sha256': fingerprint,
                      'converter': {'name': 'Fixture renderer', 'version': '1', 'filter': 'PDF'},
                      'review_notes': ['Synthetic conversion fixture; no real Word conversion is asserted.']}
            locator = {'pages': [2, 2], 'context_pages': [[1, 1]], 'document_render': render}
            index = inputs / 'archive-index.json'
            index.write_text(json.dumps({aid: {'key': fingerprint, 'sha256': fingerprint,
                'size': len(source), 'contentType': 'application/msword'}}))
            url = 'https://example.org/statements.doc'
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'category': ['ICPC'], 'year': '2000',
                'problems': [{'problemId': pid, 'index': 'A'}],
                'materials': [{'role': 'statement', 'url': url, 'archiveId': aid}]}],
                'problems': [{'id': pid, 'title': 'Task', 'link': {}}]}
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            selections = root / 'selections.json'
            selections.write_text(json.dumps({pid: {'statement': {'contest_id': cid, 'url': url,
                'source_sha256': fingerprint, 'locator': locator}}}))
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            pdf = manifest['problems'][pid]['materials']['statement']['pdf']
            self.assertEqual(pdf['kind'], 'excerpt')
            self.assertEqual(pdf['source']['source_sha256'], fingerprint)
            self.assertEqual(pdf['source']['locator']['document_render'], render)
            self.assertEqual(manifest['problems'][pid]['materials']['statement']['markdown_status'], 'partial')
            self.assertEqual(manifest['contests'][cid]['materials']['statement']['pdf']['kind'], 'compiled')
            with fitz.open(root / pdf['path']) as excerpt, fitz.open(rendered) as reference:
                self.assertTrue(all(same_page(a, b) for a, b in zip(excerpt, reference, strict=True)))
            check = Namespace(output=root, archive=archive, selections=selections, check_pages=True)
            self.assertTrue(check_corpus(check)['page_content_checked'])
            self.assertEqual((archive / fingerprint).read_bytes(), source)
            store = PdfStore(root, archive, json.loads(index.read_text()))
            for changes, message in [({'source_sha256': '0' * 64}, 'original archived'),
                                     ({'path': '../outside.pdf'}, 'inside'),
                                     ({'converter': {}}, 'converter provenance')]:
                with self.assertRaisesRegex(ValueError, message):
                    store.rendered_document({'archiveId': aid},
                                            {'document_render': {**render, **changes}})
            rendered.write_bytes(rendered.read_bytes() + b'\nchanged')
            check.check_pages = False
            with self.assertRaisesRegex(ValueError, 'rendering has changed'):
                check_corpus(check)

    def test_visual_scan_includes_stencil_image_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'source.pdf'
            with fitz.open() as document:
                page = document.new_page(width=200, height=100)
                stencil = document.get_new_xref()
                document.update_object(stencil, '<< /Type /XObject /Subtype /Image '
                    '/Width 1 /Height 1 /ImageMask true /BitsPerComponent 1 >>')
                document.update_stream(stencil, b'\x00')
                resources = int(document.xref_get_key(page.xref, 'Resources')[1].split()[0])
                document.xref_set_key(resources, 'XObject', f'<< /Rule {stencil} 0 R >>')
                content = document.get_new_xref()
                document.update_object(content, '<< >>')
                document.update_stream(content, b'q 0 0 0 rg 150 0 0 1 10 50 cm /Rule Do Q')
                page.set_contents(content)
                expected = [list(box) for kind, box in page.get_bboxlog() if kind == 'fill-imgmask']
                self.assertEqual(len(expected), 1)
                document.save(path)
            store = PdfStore(root, root, {})
            pages = store.visual_pages(Pdf(digest(path.read_bytes()), path, 'archived'), {})
            self.assertEqual(pages[0]['raster_boxes'], expected)

    def test_column_regions_keep_continuations_figures_links_and_booklet_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'archive'
            archive.mkdir()
            pids = [str(uuid4()) for _ in range(3)]
            cid, aid = str(uuid4()), str(uuid4())
            with fitz.open() as document:
                page = document.new_page(width=400, height=500)
                page.insert_text((20, 20), 'Published contest header')
                page.insert_text((20, 60), 'Problem A. Left top')
                page.draw_rect(fitz.Rect(30, 90, 150, 140), fill=(0, 1, 0))
                page.insert_text((20, 300), 'Problem B. Left start')
                page.insert_text((20, 340), 'B left continuation')
                page.insert_text((220, 60), 'B right continuation')
                page.draw_circle((260, 120), 20, fill=(0, 0, 1))
                page.insert_link({'kind': fitz.LINK_URI, 'from': fitz.Rect(220, 45, 360, 65),
                                 'uri': 'https://example.org/diagram'})
                page.insert_text((220, 300), 'Problem C. Right bottom')
                page.insert_text((20, 480), 'Printed footer')
                raw = document.tobytes()
            sha = digest(raw)
            (archive / sha).write_bytes(raw)
            url = 'https://example.org/booklet.pdf'
            index = root / 'archive-index.json'
            index.write_text(json.dumps({aid: {'key': sha, 'sha256': sha, 'size': len(raw),
                                              'contentType': 'application/pdf'}}))
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'category': ['ICPC'], 'year': '2000',
                'problems': [{'problemId': pid, 'index': letter} for pid, letter in zip(pids, 'ABC')],
                'materials': [{'role': 'statement', 'url': url, 'archiveId': aid}]}],
                'problems': [{'id': pid, 'title': letter, 'link': {}} for pid, letter in zip(pids, 'ABC')]}
            top = {'page': 1, 'column': 0, 'box': [0, 0, 400, 35], 'context': True}
            bottom = {'page': 1, 'column': 3, 'box': [0, 460, 400, 500], 'context': True}
            a = {'page': 1, 'column': 1, 'box': [10, 40, 195, 280]}
            b_left = {'page': 1, 'column': 1, 'box': [10, 280, 195, 460]}
            b_right = {'page': 1, 'column': 2, 'box': [205, 40, 390, 280]}
            c = {'page': 1, 'column': 2, 'box': [205, 280, 390, 460]}
            selections = root / 'selections.json'
            selections.write_text(json.dumps({pid: {'statement': {
                'contest_id': cid, 'url': url, 'source_sha256': sha,
                'locator': {'regions': [top, *body, bottom]}}}
                for pid, body in zip(pids, ([a], [b_left, b_right], [c]))}))
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, extract=True, assemble=True, scan_visuals=True)
            manifest = export(args, catalog, {})
            saved_files = {pid: (root / 'problems' / (pid + '.md')).read_bytes() for pid in pids}
            self.assertEqual(export(args, catalog, {}), manifest)
            self.assertEqual({pid: (root / 'problems' / (pid + '.md')).read_bytes() for pid in pids},
                             saved_files)
            order = manifest['contests'][cid]['materials']['statement']['original_order']
            self.assertEqual(order['status'], 'verified')
            self.assertEqual(order['position_fields'], ['page', 'column', 'y'])
            self.assertEqual(order['members'][-1]['source_start'], [1, 2, 280])
            members = catalog['contests'][0]['problems']
            self.assertEqual(original_packet_order(members[::-1], manifest['problems'], 'statement', sha)
                             ['status'], 'different')
            selected = manifest['problems'][pids[1]]['materials']['statement']['pdf']
            with fitz.open(root / selected['path']) as excerpt, fitz.open(archive / sha) as original:
                self.assertEqual(len(excerpt), 4)
                text = '\n'.join(page.get_text() for page in excerpt)
                self.assertIn('B left continuation', text)
                self.assertIn('B right continuation', text)
                self.assertNotIn('Problem A.', text)
                self.assertNotIn('Problem C.', text)
                for page, region in zip(excerpt, [top, b_left, b_right, bottom]):
                    self.assertTrue(same_region(page, original, region))
                self.assertEqual(excerpt[2].get_links()[0]['uri'], 'https://example.org/diagram')
                with self.assertRaisesRegex(ValueError, 'without overlap'):
                    checked_regions(original, [b_right, b_left])
                with self.assertRaisesRegex(ValueError, 'without overlap'):
                    checked_regions(original, [b_left, {**b_right, 'column': 1}])
                with self.assertRaisesRegex(ValueError, 'column zero'):
                    checked_regions(original, [{**a, 'column': 0}])
            inputs = root / 'inputs'
            inputs.mkdir()
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            (inputs / 'archive-index.json').write_bytes(index.read_bytes())
            result = check_corpus(Namespace(output=root, archive=archive, selections=selections, check_pages=True))
            self.assertEqual(result['counts']['problem_statement_pdf'], 3)
            self.assertEqual((archive / sha).read_bytes(), raw)

    def test_pdf_figure_keeps_soft_mask_and_refreshes_unchanged_draft(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'archive'
            archive.mkdir()
            pid, cid, aid = (str(uuid4()) for _ in range(3))
            pixels = bytes([255, 0, 0, 255, 0, 0, 0, 0,
                            0, 255, 0, 255, 0, 0, 0, 0])
            original = fitz.Pixmap(fitz.csRGB, 2, 2, pixels, True)
            with fitz.open() as document:
                page = document.new_page(width=100, height=100)
                page.insert_text((10, 80), 'Published explanation.')
                xref = page.insert_image(fitz.Rect(0, 0, 20, 20), stream=original.tobytes('png'))
                source_pixels = page.get_pixmap().samples
                legacy = document.extract_image(xref)['image']
                raw = document.tobytes()
            sha = digest(raw)
            (archive / sha).write_bytes(raw)
            index = root / 'archive-index.json'
            index.write_text(json.dumps({aid: {'key': sha, 'sha256': sha, 'size': len(raw),
                                              'contentType': 'application/pdf'}}))
            url = 'https://example.org/editorial.pdf'
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'category': ['ICPC'], 'year': '2000',
                'problems': [{'problemId': pid, 'index': 'A'}], 'materials': [],
                'problemMaterials': [{'problemId': pid, 'role': 'editorial', 'url': url, 'archiveId': aid}]}],
                'problems': [{'id': pid, 'title': 'Task', 'link': {}}]}
            selections = root / 'selections.json'
            selections.write_text(json.dumps({pid: {'editorial': {
                'contest_id': cid, 'url': url, 'source_sha256': sha,
                'figures': [{'page': 1, 'box': [0, 0, 20, 20], 'xref': xref, 'alt': 'Diagram'}]}}}))
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, extract=True, assemble=True, scan_visuals=True)
            real_figure = PdfStore.figure

            def legacy_figure(store, *values, **options):
                asset = real_figure(store, *values, **options)
                old_sha = digest(legacy)
                (store.output / 'assets' / (old_sha + '.png')).write_bytes(legacy)
                return {**asset, 'path': '../assets/' + old_sha + '.png', 'sha256': old_sha}

            with patch.object(PdfStore, 'figure', legacy_figure):
                first = export(args, catalog, {})
            old_material = first['problems'][pid]['materials']['editorial']
            current = export(args, catalog, {})
            material = current['problems'][pid]['materials']['editorial']
            self.assertEqual(material['pdf'], old_material['pdf'])
            self.assertEqual(material['markdown_status'], 'partial')
            asset = material['assets'][0]
            self.assertNotEqual(asset['sha256'], old_material['assets'][0]['sha256'])
            image = fitz.Pixmap(root / 'problems' / asset['path'])
            self.assertEqual((image.width, image.height, image.alpha), (2, 2, 1))
            self.assertEqual(image.samples, pixels)
            # Compare the composited image to the original PDF, independently
            # of the extraction code and metadata hashes.
            with fitz.open() as reference:
                page = reference.new_page(width=100, height=100)
                page.insert_text((10, 80), 'Published explanation.')
                page.insert_image(fitz.Rect(0, 0, 20, 20), filename=str(root / 'problems' / asset['path']))
                self.assertEqual(page.get_pixmap().samples, source_pixels)
            metadata, _, bodies = split_problem((root / 'problems' / (pid + '.md')).read_text(), pid)
            self.assertEqual(metadata['editorial']['assets'], [asset])
            self.assertIn(asset['path'], bodies['editorial'])
            self.assertNotIn(old_material['assets'][0]['path'], bodies['editorial'])
            self.assertEqual(export(args, catalog, {}), current)
            inputs = root / 'inputs'
            inputs.mkdir()
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            (inputs / 'archive-index.json').write_bytes(index.read_bytes())
            check_args = Namespace(output=root, archive=archive, selections=selections, check_pages=True)
            self.assertEqual(check_corpus(check_args)['counts']['problem_editorial_pdf'], 1)
            # The old RGB image is a valid file with a matching hash. A source
            # comparison must still reject it because its PDF alpha is missing.
            material['source_figures'] = old_material['assets']
            (root / 'manifest.json').write_text(json.dumps(current))
            with self.assertRaisesRegex(ValueError, 'image, mask, or region'):
                check_corpus(check_args)

    def test_reviewed_pdf_transcription_rebuilds_with_images_and_rejects_stale_reviews(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pid, cid, aid = (str(uuid4()) for _ in range(3))
            archive = root / 'archive'
            archive.mkdir()
            # Model a statement with no text layer, plus a continuation page.
            images = []
            with fitz.open() as document:
                for text in ['Published task.', 'Bound N <= 10. Sample: 1']:
                    page = document.new_page(width=300, height=400)
                    page.insert_text((30, 30), text)
                    page.draw_rect(fitz.Rect(40, 60, 120, 120), fill=(.2, .6, .3))
                    images.append(page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes('png'))
            with fitz.open() as document:
                for image in images:
                    page = document.new_page(width=300, height=400)
                    page.insert_image(page.rect, stream=image)
                raw = document.tobytes()
                self.assertFalse(any(page.get_text().strip() for page in document))
            sha = digest(raw)
            (archive / sha).write_bytes(raw)
            url = 'https://example.org/task.pdf'
            archives = {aid: {'key': sha, 'sha256': sha, 'size': len(raw), 'contentType': 'application/pdf'}}
            index = root / 'archive-index.json'
            index.write_text(json.dumps(archives))
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'category': ['Olympiad'], 'year': '2000',
                'problems': [{'problemId': pid, 'index': 'A'}], 'materials': [],
                'problemMaterials': [{'problemId': pid, 'role': 'statement', 'url': url, 'archiveId': aid}]}],
                'problems': [{'id': pid, 'title': 'Task', 'link': {}}]}
            selections = root / 'selections.json'
            selections.write_text('{}')
            transcriptions = root / 'transcriptions'
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, transcriptions=transcriptions,
                             extract=True, assemble=True, scan_visuals=True)
            first = export(args, catalog, {})
            self.assertEqual(first['problems'][pid]['materials']['statement']['markdown_status'], 'pending')
            pdf = first['problems'][pid]['materials']['statement']['pdf']
            store = PdfStore(root, archive, archives)
            asset = store.figure(Pdf(sha, archive / sha, 'archived'), pdf['source'], {},
                                 {'page': 1, 'box': [35, 55, 125, 125], 'alt': 'Task diagram'})
            (transcriptions / 'problems').mkdir(parents=True)
            (transcriptions / 'assets').mkdir()
            image_path = transcriptions / 'assets' / Path(asset['path']).name
            image_path.write_bytes((root / 'problems' / asset['path']).read_bytes())
            body = ('Published task. Given a list of numbers, print the largest sum of two different elements.\n\n![Task diagram](' + asset['path']
                    + ')\n\nBound $N\\le10$. Sample:\n\n```text\n\t1\n\n```\n')
            md = transcriptions / 'problems' / (pid + '.statement.md')
            md.write_text(body)
            review = {'schema_version': 1, 'problem_id': pid, 'role': 'statement', 'status': 'ready',
                      'source': pdf['source'], 'pdf_sha256': sha, 'markdown_sha256': digest(body),
                      'language': 'en', 'task_mode': 'batch', 'reviewed_pdf_pages': [1, 2],
                      'review_notes': 'Compared both source pages and the diagram.', 'assets': [asset], 'issues': []}
            review_path = transcriptions / 'problems' / (pid + '.statement.json')
            review_path.write_text(json.dumps(review))
            current = export(args, catalog, {})
            self.assertEqual(current['problems'][pid]['materials']['statement']['markdown_status'], 'ready')
            self.assertEqual(current['problems'][pid]['materials']['statement']['pdf'], pdf)
            path = root / 'problems' / (pid + '.md')
            metadata, _, bodies = split_problem(path.read_text(), pid)
            self.assertEqual(metadata['task_mode'], 'batch')
            self.assertEqual(bodies['statement'].strip('\n'), body.strip('\n'))
            self.assertEqual(metadata['statement']['assets'], [asset])
            saved = path.read_bytes()
            self.assertEqual(export(args, catalog, {}), current)
            self.assertEqual(path.read_bytes(), saved)
            # A clean rebuild needs only the pinned PDFs and versioned review,
            # and installs its own content-addressed copy of the figure.
            fresh = root / 'fresh'
            fresh_args = Namespace(**{**vars(args), 'output': fresh})
            rebuilt = export(fresh_args, catalog, {})
            self.assertEqual(rebuilt['problems'][pid]['materials']['statement'],
                             current['problems'][pid]['materials']['statement'])
            self.assertEqual((fresh / 'problems' / asset['path']).read_bytes(), image_path.read_bytes())
            # Output edits are retained; they cannot silently keep the reviewed claim.
            path.write_text(saved.decode().replace('Bound $N\\le10$', 'Bound $N\\le11$'))
            with self.assertRaisesRegex(ValueError, 'Preserved Markdown edits need reconciliation'):
                export(args, catalog, {})
            self.assertIn('N\\le11', path.read_text())
            path.write_bytes(saved)
            review['reviewed_pdf_pages'] = [1]
            review_path.write_text(json.dumps(review))
            with self.assertRaisesRegex(ValueError, 'required pages'):
                export(args, catalog, {})
            review['reviewed_pdf_pages'] = [1, 2]
            review['pdf_sha256'] = '0' * 64
            review_path.write_text(json.dumps(review))
            with self.assertRaisesRegex(ValueError, 'PDF provenance differs'):
                export(args, catalog, {})
            review['pdf_sha256'] = sha
            review_path.write_text(json.dumps(review))
            md.write_text(body + 'Unreviewed extra text.\n')
            with self.assertRaisesRegex(ValueError, 'Markdown differs from its review'):
                export(args, catalog, {})
            md.write_text(body)
            original_image = image_path.read_bytes()
            image_path.write_bytes(original_image + b'changed')
            with self.assertRaisesRegex(ValueError, 'image bytes differ'):
                export(args, catalog, {})
            image_path.write_bytes(original_image)
            review['assets'][0]['locator']['box'] = [40, 60, 125, 125]
            review_path.write_text(json.dumps(review))
            with self.assertRaisesRegex(ValueError, 'image differs from its PDF location'):
                export(args, catalog, {})
            review['assets'][0]['locator']['box'] = [35, 55, 125, 125]
            review_path.write_text(json.dumps(review))
            inputs = root / 'inputs'
            inputs.mkdir(exist_ok=True)
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            (inputs / 'archive-index.json').write_text(json.dumps(archives))
            result = check_corpus(Namespace(output=root, archive=archive, selections=selections,
                                           transcriptions=transcriptions, check_pages=True))
            self.assertEqual(result['reviewed_pdf_transcriptions'], 1)
            self.assertEqual(result['compiled_pages_checked'], 2)
            # A reviewed editorial also pins its publication classification.
            catalog['contests'][0]['problemMaterials'].append({
                'problemId': pid, 'role': 'editorial', 'url': url, 'archiveId': aid})
            review.update(role='editorial', kind='official')
            editorial_review = transcriptions / 'problems' / (pid + '.editorial.json')
            editorial_review.write_text(json.dumps(review))
            editorial_review.with_suffix('.md').write_text(body)
            export(args, catalog, {})
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            check_args = Namespace(output=root, archive=archive, selections=selections,
                                   transcriptions=transcriptions, check_pages=True)
            self.assertEqual(check_corpus(check_args)['reviewed_pdf_transcriptions'], 2)
            metadata, _, _ = split_problem(path.read_text(), pid)
            self.assertEqual(metadata['editorial']['kind'], 'official')
            path.write_text(path.read_text().replace('"kind": "official"', '"kind": "community"'))
            with self.assertRaisesRegex(ValueError, 'Transcription differs from the corpus'):
                check_corpus(check_args)

    def test_partial_contest_source_is_scoped_preserved_and_cannot_claim_coverage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            a, b, c, cid, aid = (str(uuid4()) for _ in range(5))
            archive = root / 'archive'
            archive.mkdir()
            with fitz.open() as document:
                page = document.new_page()
                page.insert_text((30, 30), 'Unofficial solution for Problem A only')
                page.draw_circle((100, 100), 20, fill=(1, 0, 0))
                figure = page.get_pixmap(clip=fitz.Rect(70, 70, 130, 130)).tobytes('png')
                raw = document.tobytes()
            sha = digest(raw)
            (archive / sha).write_bytes(raw)
            url, alias = 'https://example.org/a.pdf', 'https://example.org/a-mirror.pdf'
            index = root / 'archive-index.json'
            archives = {aid: {'key': sha, 'sha256': sha, 'size': len(raw), 'contentType': 'application/pdf'}}
            index.write_text(json.dumps(archives))
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'category': ['ICPC'], 'year': '2000',
                'problems': [{'problemId': pid, 'index': letter} for pid, letter in [(a, 'A'), (b, 'B'), (c, 'C')]],
                'materials': [{'role': 'editorial', 'url': link, 'archiveId': aid} for link in [url, alias]],
                'problemMaterials': []}], 'problems': [{'id': pid, 'title': letter, 'link': {}}
                                                      for pid, letter in [(a, 'A'), (b, 'B'), (c, 'C')]]}
            selections = root / 'selections.json'
            selected = {pid: {'editorial': {'contest_id': cid, 'url': url, 'source_sha256': sha,
                                          'locator': {'pages': [1, 1]}}} for pid in [a, b]}
            selections.write_text(json.dumps(selected))
            coverage_path = root / 'coverage.json'
            inputs = root / 'inputs'
            inputs.mkdir()
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            (inputs / 'archive-index.json').write_text(json.dumps(archives))
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                             selections=selections, coverage_reviews=coverage_path,
                             extract=True, assemble=True, scan_visuals=True)
            first = export(args, catalog, {})
            old_slot = root / first['contests'][cid]['materials']['editorial']['pdf']['path']
            self.assertTrue(old_slot.exists())
            # Preserve a person's transcription, sample whitespace, and image,
            # while withdrawing its ready claim after its source is disproven.
            path = root / 'problems' / (b + '.md')
            metadata, title, bodies = split_problem(path.read_text(), b)
            image_sha = digest(figure)
            asset_path = '../assets/' + image_sha + '.png'
            (root / 'assets').mkdir(exist_ok=True)
            (root / 'assets' / (image_sha + '.png')).write_bytes(figure)
            bodies['editorial'] = '\nManual transcription.\n\n```text\n\t1  2\n\n```\n\n![Diagram](' + asset_path + ')\n'
            metadata['editorial'].update(status='ready', issues=[], assets=[{
                'path': asset_path, 'sha256': image_sha, 'source_url': url,
                'source_sha256': sha, 'alt': 'Diagram', 'locator': {'page': 1, 'box': [70, 70, 130, 130]}}])
            path.write_text('---\n' + json.dumps(metadata) + '\n---\n' + title
                            + '\n## Statement\n' + bodies['statement'] + '\n## Editorial\n' + bodies['editorial'])
            review = {'contest_id': cid, 'role': 'editorial', 'url': url, 'source_sha256': sha,
                      'covered_problem_ids': [a], 'finding': 'This source explains A only.'}
            coverage_path.write_text(json.dumps({'schema_version': 1, 'sources': [review]}))
            with self.assertRaisesRegex(ValueError, 'reviewed source must still resolve uniquely'):
                export(args, catalog, {})
            del selected[b]
            selections.write_text(json.dumps(selected))
            current = export(args, catalog, {})
            material = current['contests'][cid]['materials']['editorial']
            self.assertIsNone(material['pdf'])
            self.assertEqual(material['coverage_status'], 'missing')
            self.assertEqual(material['original_coverage']['status'], 'partial')
            self.assertEqual(material['original_coverage']['excluded_problem_ids'], [b, c])
            self.assertEqual((root / material['original_pdf']['path']).read_bytes(), raw)
            self.assertFalse(old_slot.exists() or old_slot.is_symlink())
            self.assertFalse((root / 'pdf/problems' / b / 'editorial.pdf').is_symlink())
            self.assertEqual(current['problems'][c]['materials']['editorial']['markdown_status'], 'missing')
            self.assertEqual(len(current['problems'][c]['materials']['editorial']['excluded_sources']), 2)
            revised, _, actual = split_problem(path.read_text(), b)
            self.assertEqual(actual['editorial'], bodies['editorial'])
            self.assertEqual(revised['editorial']['status'], 'partial')
            self.assertEqual(revised['editorial']['assets'], metadata['editorial']['assets'])
            self.assertEqual((root / 'assets' / (image_sha + '.png')).read_bytes(), figure)
            # Repeat exports keep the source scope and manual content stable.
            self.assertEqual(export(args, catalog, {}), current)
            check_args = Namespace(output=root, archive=archive, selections=selections,
                                   coverage_reviews=coverage_path, check_pages=True)
            result = check_corpus(check_args)
            self.assertEqual(result['excluded_problem_source_bindings'], 4)
            self.assertEqual(result['preserved_contest_originals'], 1)
            old_slot.symlink_to(archive / sha)
            with self.assertRaisesRegex(ValueError, 'partial contest PDF slot is still present'):
                check_corpus(check_args)
            old_slot.unlink()
            # Scope revisions refresh empty sections in both directions, while
            # preserved manual content still requires its own review.
            coverage_path.write_text(json.dumps({'schema_version': 1, 'sources': []}))
            restored = export(args, catalog, {})
            self.assertEqual(restored['problems'][c]['materials']['editorial']['markdown_status'], 'pending')
            self.assertFalse(split_problem(path.read_text(), b)[0]['editorial'].get('excluded_sources'))
            self.assertEqual(split_problem(path.read_text(), b)[0]['editorial']['status'], 'partial')
            self.assertEqual(split_problem(path.read_text(), b)[2]['editorial'], bodies['editorial'])
            coverage_path.write_text(json.dumps({'schema_version': 1, 'sources': [review]}))
            self.assertEqual(export(args, catalog, {})['problems'][c]['materials']['editorial']['markdown_status'], 'missing')
            # Independent sources can complete the contest without changing
            # the partial booklet's actual scope or overwriting manual work.
            for pid, letter in [(b, 'B'), (c, 'C')]:
                with fitz.open() as document:
                    document.new_page().insert_text((30, 30), 'Actual solution for ' + letter)
                    body = document.tobytes()
                fingerprint, source_id = digest(body), str(uuid4())
                (archive / fingerprint).write_bytes(body)
                archives[source_id] = {'key': fingerprint, 'sha256': fingerprint,
                                       'size': len(body), 'contentType': 'application/pdf'}
                catalog['contests'][0]['problemMaterials'].append({
                    'problemId': pid, 'role': 'editorial', 'url': 'https://example.org/' + letter + '.pdf',
                    'archiveId': source_id})
            index.write_text(json.dumps(archives))
            (inputs / 'archive-index.json').write_text(json.dumps(archives))
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            completed = export(args, catalog, {})
            packet = completed['contests'][cid]['materials']['editorial']
            self.assertEqual(packet['coverage_status'], 'verified')
            self.assertEqual(packet['pdf']['kind'], 'compiled')
            self.assertEqual(packet['original_coverage']['status'], 'partial')
            self.assertEqual(split_problem(path.read_text(), b)[2]['editorial'], bodies['editorial'])
            self.assertEqual(completed['problems'][c]['materials']['editorial']['markdown_status'], 'partial')
            self.assertIn('Actual solution for C', (root / 'problems' / (c + '.md')).read_text())
            self.assertEqual(check_corpus(check_args)['compiled_pages_checked'], 3)
            # A mirror of the same bytes cannot assert conflicting coverage.
            other = {**review, 'url': alias, 'covered_problem_ids': [b]}
            coverage_path.write_text(json.dumps({'schema_version': 1, 'sources': [review, other]}))
            with self.assertRaisesRegex(ValueError, 'conflicting coverage'):
                export(args, catalog, {})
            review['source_sha256'] = '0' * 64
            coverage_path.write_text(json.dumps({'schema_version': 1, 'sources': [review]}))
            with self.assertRaisesRegex(ValueError, 'coverage archive changed'):
                export(args, catalog, {})

    def test_combined_days_keep_original_and_build_only_each_days_tasks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive, inputs = root / 'archive', root / 'inputs'
            archive.mkdir()
            inputs.mkdir()
            a, b, day1, day2, aid = (str(uuid4()) for _ in range(5))
            with fitz.open() as document:
                for title, color in [('Day one task', (1, 0, 0)), ('Day two task', (0, 0, 1))]:
                    page = document.new_page()
                    page.insert_text((30, 30), title)
                    page.draw_circle((100, 100), 20, fill=color)
                body = document.tobytes()
            fingerprint = digest(body)
            (archive / fingerprint).write_bytes(body)
            url = 'https://example.org/both-days.pdf'
            catalog = {'contests': [{'id': cid, 'title': title, 'year': '2000', 'category': ['Olympiad'],
                'problems': [{'problemId': pid, 'index': 'A'}], 'problemMaterials': [],
                'materials': [{'role': 'editorial', 'url': url, 'archiveId': aid}]}
                for cid, pid, title in [(day1, a, 'Day one'), (day2, b, 'Day two')]],
                'problems': [{'id': pid, 'title': title, 'link': {}}
                             for pid, title in [(a, 'Day one task'), (b, 'Day two task')]]}
            index = inputs / 'archive-index.json'
            index.write_text(json.dumps({aid: {'key': fingerprint, 'sha256': fingerprint,
                                              'size': len(body), 'contentType': 'application/pdf'}}))
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            selections = root / 'selections.json'
            selections.write_text(json.dumps({pid: {'editorial': {'contest_id': cid, 'url': url,
                'source_sha256': fingerprint, 'locator': {'pages': [page, page]}}}
                for cid, pid, page in [(day1, a, 1), (day2, b, 2)]}))
            coverage = root / 'coverage.json'
            args = Namespace(contest=[], output=root, archive=archive, archive_index=index,
                selections=selections, coverage_reviews=coverage, extract=True, assemble=True, scan_visuals=True)
            initial = export(args, catalog, {})
            self.assertEqual(initial['contests'][day1]['materials']['editorial']['pdf']['kind'], 'archived')
            reviews = [{'contest_id': cid, 'role': 'editorial', 'url': url, 'source_sha256': fingerprint,
                'covered_problem_ids': [pid], 'additional_problem_ids': [other],
                'finding': 'The original includes both competition days.'}
                for cid, pid, other in [(day1, a, b), (day2, b, a)]]
            coverage.write_text(json.dumps({'schema_version': 1, 'sources': reviews}))
            # Without assembly, the old combined PDF must not remain in either day's slot.
            args.assemble = False
            scoped = export(args, catalog, {})
            for cid in (day1, day2):
                material = scoped['contests'][cid]['materials']['editorial']
                self.assertIsNone(material['pdf'])
                self.assertEqual((root / material['original_pdf']['path']).read_bytes(), body)
                slot = root / 'pdf/contests' / cid / 'editorial.pdf'
                self.assertFalse(slot.exists() or slot.is_symlink())
            args.assemble = True
            complete = export(args, catalog, {})
            for cid, label, other in [(day1, 'Day one task', b), (day2, 'Day two task', a)]:
                material = complete['contests'][cid]['materials']['editorial']
                self.assertEqual(material['pdf']['kind'], 'compiled')
                self.assertEqual(material['order_status'], 'verified')
                self.assertEqual(material['original_coverage']['additional_problem_ids'], [other])
                self.assertEqual((root / material['original_pdf']['path']).read_bytes(), body)
                with fitz.open(root / material['pdf']['path']) as packet:
                    self.assertEqual(packet.page_count, 1)
                    self.assertEqual(packet[0].get_text().strip(), label)
            check_args = Namespace(output=root, archive=archive, selections=selections,
                                   coverage_reviews=coverage, check_pages=True)
            checked = check_corpus(check_args)
            self.assertEqual(checked['compiled_pages_checked'], 2)
            self.assertEqual(checked['preserved_contest_originals'], 2)
            self.assertEqual(export(args, catalog, {}), complete)
            # Duplicate membership in the additional list is invalid evidence.
            reviews[0]['additional_problem_ids'] = [a]
            coverage.write_text(json.dumps({'schema_version': 1, 'sources': reviews}))
            with self.assertRaisesRegex(ValueError, 'Invalid source coverage review'):
                export(args, catalog, {})

    def test_html_coverage_evidence_must_remain_pinned_inside_inputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            a, b, cid = (str(uuid4()) for _ in range(3))
            url = 'https://example.org/article'
            contests = {cid: {'id': cid, 'problems': [{'problemId': a}, {'problemId': b}],
                             'materials': [{'role': 'editorial', 'url': url}]}}
            sources = material_sources(contests)
            evidence = root / 'inputs/article.html'
            evidence.parent.mkdir()
            evidence.write_text('<article>Problem A only.</article>')
            review = {'contest_id': cid, 'role': 'editorial', 'url': url,
                      'source_sha256': digest(evidence.read_bytes()), 'evidence_path': 'inputs/article.html',
                      'covered_problem_ids': [a], 'finding': 'Only A is covered.'}
            path = root / 'coverage.json'
            path.write_text(json.dumps({'schema_version': 1, 'sources': [review]}))
            self.assertEqual(len(load_coverage_reviews(path, contests, sources, {}, root, root / 'archive')), 1)
            evidence.write_text('<article>Different source content.</article>')
            with self.assertRaisesRegex(ValueError, 'coverage evidence changed'):
                load_coverage_reviews(path, contests, sources, {}, root, root / 'archive')
            review['evidence_path'] = '../outside.html'
            path.write_text(json.dumps({'schema_version': 1, 'sources': [review]}))
            with self.assertRaisesRegex(ValueError, 'saved under corpus inputs'):
                load_coverage_reviews(path, contests, sources, {}, root, root / 'archive')

    def test_page_comparison_checks_text_layout(self):
        with fitz.open() as document:
            for position in [(30, 30), (30, 60)]:
                document.new_page().insert_text(position, 'Same text, different layout')
            self.assertEqual(document[0].get_text(), document[1].get_text())
            self.assertFalse(same_page(document[0], document[1]))

    def test_out_of_order_original_is_preserved_and_packet_checks_interior_figures(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            a, b, cid, aid = (str(uuid4()) for _ in range(4))
            archive = root / 'archive'
            archive.mkdir()
            with fitz.open() as original:
                for title in ['Shared instructions', 'Problem B', 'Diagram', 'Problem A', 'Diagram']:
                    original.new_page().insert_text((30, 30), title)
                original[2].draw_rect(fitz.Rect(40, 60, 140, 160), fill=(0, 0, 1))
                original[4].draw_rect(fitz.Rect(40, 60, 140, 160), fill=(1, 0, 0))
                # A page's blend color space can be an indirect object. It
                # must be deep-copied into both excerpts and compiled packets.
                color_space = original.get_new_xref()
                original.update_object(color_space,
                    '[/CalRGB << /WhitePoint [.9505 1 1.089] /Gamma [2.2 2.2 2.2] >>]')
                group = original.get_new_xref()
                original.update_object(group,
                    f'<< /Type /Group /S /Transparency /CS {color_space} 0 R >>')
                for page in original:
                    original.xref_set_key(page.xref, 'Group', f'{group} 0 R')
                self.assertEqual(original[2].get_text(), original[4].get_text())
                self.assertFalse(same_page(original[2], original[4]))
                raw = original.tobytes()
            sha = digest(raw)
            (archive / sha).write_bytes(raw)
            archives = {aid: {'key': sha, 'sha256': sha, 'size': len(raw), 'contentType': 'application/pdf'}}
            index = root / 'archive-index.json'
            index.write_text(json.dumps(archives))
            url = 'https://example.org/editorials.pdf'
            catalog = {'contests': [{'id': cid, 'title': 'Contest', 'year': '2000', 'category': ['ICPC'],
                                    'problems': [{'problemId': a, 'index': 'A'}, {'problemId': b, 'index': 'B'}],
                                    'problemMaterials': [], 'materials': [{'role': 'editorial', 'url': url,
                                                                          'archiveId': aid, 'language': 'en'}]}],
                       'problems': [{'id': a, 'title': 'Problem A', 'link': {}},
                                    {'id': b, 'title': 'Problem B', 'link': {}}]}
            selections = root / 'selections.json'
            selections.write_text(json.dumps({pid: {'editorial': {'contest_id': cid, 'url': url,
                'source_sha256': sha, 'locator': {'context_pages': [[1, 1]], 'pages': pages}}}
                for pid, pages in [(a, [4, 5]), (b, [2, 3])]}))
            inputs = root / 'inputs'
            inputs.mkdir()
            (inputs / 'catalog.json').write_text(json.dumps(catalog))
            (inputs / 'archive-index.json').write_text(json.dumps(archives))
            args = Namespace(contest=[], output=root, archive_index=index, archive=archive,
                             selections=selections, extract=True, assemble=True, scan_visuals=False)
            manifest = export(args, catalog, {})
            role = manifest['contests'][cid]['materials']['editorial']
            self.assertEqual(role['order_status'], 'verified')
            self.assertEqual(role['original_order']['status'], 'different')
            self.assertEqual(role['pdf']['kind'], 'compiled')
            self.assertEqual(role['original_pdf']['sha256'], sha)
            self.assertEqual((root / role['original_pdf']['path']).read_bytes(), raw)
            packet = root / role['pdf']['path']
            with fitz.open(packet) as document:
                self.assertTrue(all(document.xref_get_key(page.xref, 'Group')[0] != 'null' for page in document))
                self.assertEqual([page.get_text().strip() for page in document],
                                 ['Shared instructions', 'Problem A', 'Diagram',
                                  'Shared instructions', 'Problem B', 'Diagram'])
                with fitz.open(archive / sha) as original:
                    self.assertTrue(same_page(document[2], original[4]))
            # An unchanged rerun reuses the reordered packet and its original.
            second = export(args, catalog, {})['contests'][cid]['materials']['editorial']
            self.assertEqual(second, role)
            check_args = Namespace(output=root, archive=archive, selections=selections, check_pages=True)
            result = check_corpus(check_args)
            self.assertEqual(result['preserved_contest_originals'], 1)
            self.assertEqual(result['compiled_pages_checked'], 6)
            # Both task PDFs start with the same cover. A first-page-only or
            # text-only check would miss a wrong diagram on an interior page.
            with fitz.open(packet) as document, fitz.open() as bad:
                bad.insert_pdf(document, from_page=0, to_page=1)
                bad.insert_pdf(document, from_page=5, to_page=5)
                bad.insert_pdf(document, from_page=3, to_page=5)
                changed = bad.tobytes()
            store = PdfStore(root, archive, archives)
            changed_pdf = store.object(changed, 'compiled')
            role['pdf'] = store.slot('contests', cid, 'editorial', changed_pdf)
            (root / 'manifest.json').write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, 'Compiled packet page content differs'):
                check_corpus(check_args)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_codeforces_bare_equations_become_math_without_rewriting_code(self):
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(r'''<div><p>\begin{equation}\frac{a+b}{2}=c\end{equation}</p>
            <p>$$$$$$\begin{equation}a+b=2c\end{equation}$$$$$$</p>
            <p>$$$ \begin{array}{cc}1&amp;2\\3&amp;4\end{array} $$$</p>
            <p>100%: $$$ \text{node $$$1$$$ has $$$2$$$ children} $$$</p>
            <pre><code>\begin{equation}literal code\end{equation}</code></pre></div>''', 'html.parser')
        normalize_codeforces_content(soup.div, soup, 'https://codeforces.com/blog/entry/1')
        markdown = checked_markdown(soup.div.decode_contents(), 'https://codeforces.com/blog/entry/1')
        blocks = json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks']
        math = [item['c'] for block in blocks if block['t'] == 'Para' for item in block['c'] if item['t'] == 'Math']
        self.assertEqual(math, [[{'t': 'DisplayMath'}, r'\begin{equation}\frac{a+b}{2}=c\end{equation}'],
                                [{'t': 'DisplayMath'}, r'\begin{equation}a+b=2c\end{equation}'],
                                [{'t': 'InlineMath'}, r'\begin{array}{cc}1&2\\3&4\end{array}'],
                                [{'t': 'InlineMath'}, r'\text{node $1$ has $2$ children}']])
        self.assertEqual(blocks[-1]['c'][1], r'\begin{equation}literal code\end{equation}')

    def test_region_excerpt_keeps_figures_and_links_without_neighbor_problem(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with fitz.open() as document:
                page = document.new_page(width=400, height=841.89)
                document.xref_set_key(page.xref, 'Group',
                    '<< /Type /Group /S /Transparency '
                    '/CS [/CalRGB << /WhitePoint [.9505 1 1.089] /Gamma [2.2 2.2 2.2] >>] >>')
                page.insert_text((30, 30), 'Shared instructions')
                page.insert_text((30, 120), 'Problem A. Complete source solution')
                page.draw_rect(fitz.Rect(40, 150, 140, 220), fill=(.1, .6, .3))
                page.insert_text((30, 300), 'Problem B. Unrelated solution')
                page.draw_circle((100, 350), 25, fill=(1, 0, 0))
                page.insert_link({'kind': fitz.LINK_URI, 'from': fitz.Rect(30, 105, 250, 125),
                                  'uri': 'https://example.org/task-a'})
                page.insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(30, 130, 140, 145),
                                  'page': 0, 'to': fitz.Point(30, 300)})
                raw = document.tobytes()
            archive = root / 'archive'
            archive.mkdir()
            sha = digest(raw)
            (archive / sha).write_bytes(raw)
            source = {'archiveId': 'source', 'url': 'https://example.org/source.pdf'}
            store = PdfStore(root / 'out', archive, {'source': {'key': sha, 'sha256': sha,
                                                              'size': len(raw), 'contentType': 'application/pdf'}})
            locator = {'regions': [{'page': 1, 'box': [0, 0, 400, 60], 'context': True},
                                   {'page': 1, 'box': [0, 100.53, 400, 260.77]}]}
            selected = store.selected_pdf(source, locator)
            with fitz.open(selected.path) as excerpt, fitz.open(archive / sha) as original:
                self.assertEqual(len(excerpt), 2)
                self.assertIn('Shared instructions', excerpt[0].get_text())
                self.assertIn('Problem A.', excerpt[1].get_text())
                self.assertNotIn('Problem B.', ''.join(page.get_text() for page in excerpt))
                self.assertTrue(same_region(excerpt[1], original, locator['regions'][1]))
                self.assertEqual(excerpt[1].get_links()[0]['uri'], 'https://example.org/task-a')
                self.assertEqual(excerpt[1].get_links()[1]['uri'], 'https://example.org/source.pdf#page=1')
                self.assertTrue(same_region_links(excerpt[1], original[0], locator['regions'][1], source['url']))
                self.assertFalse(same_region(excerpt[1], original, {'page': 1, 'box': [0, 280, 400, 440]}))
                # The visual audit must reject changed figures even if text is unchanged.
                excerpt[1].draw_rect(fitz.Rect(40, 50, 140, 120), fill=(1, 0, 0))
                self.assertFalse(same_region(excerpt[1], original, locator['regions'][1]))
            self.assertEqual((archive / sha).read_bytes(), raw)
            self.assertEqual([physical_page(locator, n) for n in (1, 2)], [1, 1])
            with self.assertRaises(ValueError):
                physical_page(locator, 3)
            with self.assertRaisesRegex(ValueError, 'without overlap'):
                store.selected_pdf(source, {'regions': [{'page': 1, 'box': [0, 90, 400, 270]},
                                                       {'page': 1, 'box': [0, 200, 400, 400]}]})
            with self.assertRaisesRegex(ValueError, 'finite bounds'):
                store.selected_pdf(source, {'regions': [{'page': 1, 'box': [0, 0, 400, float('nan')]}]})

    def test_editorial_selects_one_task_and_rejects_wrong_or_changed_payload(self):
        url = 'https://codeforces.com/blog/entry/1'
        judge = 'https://codeforces.com/contest/100/problem/A'
        body = b'''<div class="topic"><div class="title"><a href="/blog/entry/1">Contest tutorials</a></div>
            <div class="info">By <a href="/profile/writer">writer</a></div><div class="content">
            <div class="ttypography"><p>Shared credit.</p><div class="spoiler"><b>Problem A</b>
            <p>Task A author.</p><div class="problemTutorial" problemCode="100A">Tutorial is loading...</div></div>
            <div class="spoiler"><b>Problem B</b><p>Task B author.</p>
            <div class="problemTutorial" problemCode="100B">Tutorial is loading...</div></div></div></div></div>'''
        _, selected, locator = select_task(body, url, judge, 'Task A')
        self.assertIn('Shared credit.', selected.get_text())
        self.assertIn('Task A author.', selected.get_text())
        self.assertIn('writer', selected.get_text())
        self.assertNotIn('Task B author.', selected.get_text())
        payload = json.dumps({'success': 'true', 'public': 'true', 'html': '''
            <h3><a href="/contest/100/problem/A">100A - Task A</a></h3>
            <div class="problem-statement"><p>This is the complete source explanation.
            It includes the original proof, complexity, and all subtask details.</p>
            <img src="/figure.png" alt="Source diagram"><pre><code>  exact code\n\n</code></pre></div>'''}).encode()
        with self.assertRaises(ValueError):
            load_tutorial(payload, 'https://codeforces.com/contest/100/problem/B')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            prefix = root / 'inputs/html/task/editorial'
            prefix.parent.mkdir(parents=True)
            prefix.with_suffix('.html').write_bytes(body)
            prefix.with_suffix('.tutorial.json').write_bytes(payload)
            review = {'judge_url': judge, 'url': url, 'locator': locator, 'source_parts': [{
                'path': 'inputs/html/task/editorial.tutorial.json', 'url': ENDPOINT,
                'method': 'POST', 'parameters': {'problemCode': '100A'}, 'sha256': digest(payload)}]}
            problem = {'title': 'Task A', 'link': {'cf': judge}}
            _, content = validate_review(root, prefix, review, problem)
            self.assertIsNone(content.select_one('.problemTutorial'))
            self.assertEqual(content.select_one('img')['src'], '/figure.png')
            self.assertEqual(content.select_one('code').get_text(), '  exact code\n\n')
            prefix.with_suffix('.tutorial.json').write_bytes(payload + b' ')
            with self.assertRaisesRegex(ValueError, 'response changed'):
                validate_review(root, prefix, review, problem)
        # A task heading elsewhere in the article must not be silently dropped.
        extra = body.replace(b'<p>Shared credit.</p>', b'<p><a href="/contest/100/problem/A">Task A</a></p>')
        with self.assertRaisesRegex(ValueError, 'explicit boundaries'):
            select_task(extra, url, judge, 'Task A')

    def test_editorial_author_headings_bind_credits_to_the_matching_tutorial(self):
        url = 'https://codeforces.com/blog/entry/2'
        body = b'''<div class="topic"><div class="title"><a href="/blog/entry/2">Contest editorial</a></div>
            <div class="content"><div class="ttypography"><p>Shared introduction.</p>
            <ul><li>A: Author: writer_a, Prepared by: tester_a</li></ul>
            <div class="spoiler"><div class="problemTutorial" problemCode="100A">Tutorial is loading...</div></div>
            <ul><li>B: Author: writer_b, Prepared by: tester_b</li></ul>
            <div class="spoiler"><div class="problemTutorial" problemCode="100B">Tutorial is loading...</div></div>
            </div></div></div>'''
        _, selected, locator = select_task(body, url, 'https://codeforces.com/contest/100/problem/B', 'Task B')
        self.assertEqual(locator['layout'], 'credit_headings')
        self.assertIn('Shared introduction.', selected.get_text())
        self.assertIn('writer_b', selected.get_text())
        self.assertIn('tester_b', selected.get_text())
        self.assertNotIn('writer_a', selected.get_text())
        self.assertEqual([p['problemcode'] for p in selected.select('.problemTutorial')], ['100B'])
        with self.assertRaisesRegex(ValueError, 'explicit boundaries'):
            select_task(body.replace(b'B: Author:', b'C: Author:'), url,
                        'https://codeforces.com/contest/100/problem/B', 'Task B')

    def test_single_problem_editorial_is_not_assigned_to_other_contest_tasks(self):
        body = '''<div class="topic"><div class="title"><a href="/blog/entry/1">
            Solution to problem M. Algoland and Berland</a></div><div class="content"><div class="ttypography">
            <p>My solution to <a href="/contest/100/problem/M">Problem M</a>.</p><p>Original proof.</p>
            </div></div></div>'''
        url = 'https://codeforces.com/blog/entry/1'
        _, content, _ = select_task(body, url, 'https://codeforces.com/contest/100/problem/M', 'Algoland and Berland')
        self.assertIn('Original proof.', content.get_text())
        with self.assertRaisesRegex(ValueError, 'single-problem editorial'):
            select_task(body, url, 'https://codeforces.com/contest/100/problem/A', 'Another task')

    def test_editorial_task_headings_keep_credits_and_all_reference_code(self):
        body = '''<div class="topic"><div class="title"><a href="/blog/entry/1">Contest tutorials</a></div>
            <div class="content"><div class="ttypography"><p>Shared introduction.</p>
            <p><a href="/contest/100/problem/A">100A - Task A</a></p><p>Idea: author A.</p>
            <div class="problemTutorial" problemCode="100A">Tutorial is loading...</div>
            <div class="spoiler"><b>Solution one</b><pre><code>  first\n\n$$$literal$$$\n</code></pre></div>
            <div class="spoiler"><b>Solution two</b><pre><code>  second\n</code></pre></div>
            <p><a href="/contest/100/problem/B">100B - Task B</a></p><p>Idea: author B.</p>
            <div class="problemTutorial" problemCode="100B">Tutorial is loading...</div>
            <pre><code>other task code</code></pre></div></div></div>'''
        _, selected, locator = select_task(body, 'https://codeforces.com/blog/entry/1',
                                           'https://codeforces.com/contest/100/problem/A', 'Task A')
        self.assertEqual(locator['layout'], 'task_headings')
        self.assertIn('Shared introduction.', selected.get_text())
        self.assertIn('Idea: author A.', selected.get_text())
        self.assertEqual([code.get_text() for code in selected.select('pre code')],
                         ['  first\n\n$$$literal$$$\n', '  second\n'])
        self.assertNotIn('author B', selected.get_text())
        self.assertNotIn('other task code', selected.get_text())

    def test_static_editorial_keeps_disclaimer_and_supplementary_problem_content(self):
        body = '''<div class="topic"><div class="title"><a href="/blog/entry/1">Unofficial editorial</a></div>
            <div class="content"><div class="ttypography"><p>These are not official solutions.</p>
            <p>Thanks to the reviewer.</p><p><a href="/gym/100/problem/A">100A - Task A</a></p>
            <div class="spoiler">Hint A</div><div class="spoiler">Proof A. Compare with
            <a href="/gym/100/problem/B">Task B</a>.</div><div class="spoiler">Extra complexity case A.
            <pre><code>  exact input\n\n</code></pre><img src="case.png" alt="Case diagram"></div>
            <div class="spoiler">Reference code A.</div><p><a href="/gym/100/problem/B">100B - Task B</a></p>
            <div class="spoiler">Proof and code for another problem.</div></div></div></div>'''
        _, selected, locator = select_task(body, 'https://codeforces.com/blog/entry/1',
                                           'https://codeforces.com/gym/100/problem/A', 'Task A')
        self.assertEqual(locator['layout'], 'task_headings')
        for text in ('not official solutions', 'reviewer', 'Hint A', 'Proof A',
                     'Extra complexity case A', 'Reference code A'):
            self.assertIn(text, selected.get_text())
        self.assertEqual(selected.select_one('pre code').get_text(), '  exact input\n\n')
        self.assertEqual(selected.select_one('img')['src'], 'case.png')
        self.assertNotIn('another problem', selected.get_text())

    def test_shared_native_editorial_keeps_selected_original_pdf(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pid, cid, archive_id = (str(uuid4()) for _ in range(3))
            archive = root / 'archive'
            archive.mkdir()
            with fitz.open() as document:
                document.new_page().insert_text((30, 30), 'Cover')
                document.new_page().insert_text((30, 30), 'Original task editorial')
                pdf = document.tobytes()
            sha = digest(pdf)
            (archive / sha).write_bytes(pdf)
            index = root / 'archive-index.json'
            index.write_text(json.dumps({archive_id: {'key': sha, 'sha256': sha, 'size': len(pdf),
                                                       'contentType': 'application/pdf'}}))
            url = 'https://codeforces.com/blog/entry/1'
            pdf_url = 'https://example.org/editorials.pdf'
            judge = 'https://codeforces.com/contest/100/problem/M'
            contest = {'id': cid, 'title': 'Contest', 'category': ['ICPC'], 'year': '2000',
                       'problems': [{'problemId': pid, 'index': 'M'}], 'problemMaterials': [],
                       'materials': [{'role': 'editorial', 'url': url, 'language': 'en'},
                                     {'role': 'editorial', 'url': pdf_url, 'language': 'en', 'archiveId': archive_id}]}
            problem = {'id': pid, 'title': 'Algoland and Berland', 'link': {'cf': judge}}
            catalog = {'contests': [contest], 'problems': [problem]}
            selections = root / 'selections.json'
            selections.write_text(json.dumps({pid: {'editorial': {'contest_id': cid, 'url': pdf_url,
                                                                 'source_sha256': sha, 'locator': {'pages': [2, 2]}}}}))
            args = Namespace(contest=[], output=root, archive_index=index, archive=archive,
                             selections=selections, extract=True, assemble=True, scan_visuals=False)
            initial = export(args, catalog, {})['problems'][pid]['materials']['editorial']
            self.assertEqual(initial['markdown_status'], 'partial')
            body = b'''<div class="topic"><div class="title"><a href="/blog/entry/1">Algoland and Berland</a></div>
                <div class="content"><div class="ttypography"><a href="/contest/100/problem/M">Problem M</a>
                <p>Complete community solution.</p></div></div></div>'''
            _, _, locator = select_task(body, url, judge, problem['title'])
            target = root / 'inputs/html' / pid / 'editorial'
            target.parent.mkdir(parents=True)
            parts = {'html': body, 'md': b'Complete community solution.\n', 'pdf': pdf}
            receipt = {'judge': 'cf', 'judge_url': judge, 'url': url, 'contest_id': cid, 'kind': 'community',
                       'language': 'en', 'locator': locator, 'assets': [],
                       **{key + '_sha256': digest(value) for key, value in parts.items()}}
            for key, value in parts.items():
                target.with_suffix('.' + key).write_bytes(value)
            target.with_suffix('.json').write_text(json.dumps(receipt))
            updated = export(args, catalog, {})['problems'][pid]['materials']['editorial']
            metadata, _, content = split_problem((root / 'problems' / (pid + '.md')).read_text(), pid)
            self.assertEqual(content['editorial'].strip(), 'Complete community solution.')
            self.assertEqual(metadata['editorial']['kind'], 'community')
            self.assertEqual(updated['markdown_status'], 'ready')
            self.assertEqual(updated['pdf']['sha256'], initial['pdf']['sha256'])
            self.assertEqual(updated['pdf']['source']['url'], pdf_url)
            # A judge-linked alternative needs the actual task-page link, even
            # when the catalog already supplies the original PDF.
            contest['materials'] = [contest['materials'][1]]
            with self.assertRaisesRegex(ValueError, 'one catalog source'):
                export(args, catalog, {})
            task_page = b'''<div class="problem-statement"><div class="header">
                <div class="title">M. Algoland and Berland</div></div></div>
                <div id="sidebar"><div class="sidebar-menu"><a href="/blog/entry/1">Tutorial (en)</a></div></div>'''
            task_url = judge + '?locale=en'
            cache = root / 'inputs/cf-source-cache' / (digest(task_url) + '.html')
            cache.parent.mkdir(parents=True)
            cache.write_bytes(task_page)
            observation = {'url': task_url, 'resolved_url': task_url, 'fetched_at': '2026-12-01T00:00:00Z',
                           'sha256': digest(task_page)}
            cache.with_suffix('.json').write_text(json.dumps(observation))
            receipt['judge_binding'] = linked_editorial(root, problem, url)
            self.assertIsNotNone(receipt['judge_binding'])
            target.with_suffix('.json').write_text(json.dumps(receipt))
            discovered = export(args, catalog, {})['problems'][pid]['materials']['editorial']
            self.assertEqual(discovered['markdown_status'], 'ready')
            self.assertEqual(discovered['pdf']['sha256'], initial['pdf']['sha256'])
            self.assertEqual(discovered['preferred_source']['judge_binding'], receipt['judge_binding'])
            changed = task_page.replace(b'/blog/entry/1', b'/blog/entry/2')
            cache.write_bytes(changed)
            observation['sha256'] = digest(changed)
            cache.with_suffix('.json').write_text(json.dumps(observation))
            with self.assertRaisesRegex(ValueError, 'source link differs'):
                export(args, catalog, {})

    def test_shared_instructions_are_kept_and_source_pages_remain_mapped(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / 'archive'
            archive.mkdir()
            with fitz.open() as document:
                for label in ('Cover', 'Shared input rules', 'Task A', 'Task A diagram', 'Task B'):
                    document.new_page().insert_text((30, 30), label)
                raw = document.tobytes()
            digest = hashlib.sha256(raw).hexdigest()
            (archive / digest).write_bytes(raw)
            archive_id = str(uuid4())
            metadata = {archive_id: {'sha256': digest, 'key': digest, 'size': len(raw),
                                     'contentType': 'application/pdf'}}
            store = PdfStore(root / 'out', archive, metadata)
            locator = {'context_pages': [[2, 2]], 'pages': [3, 4]}
            pdf = store.selected_pdf({'archiveId': archive_id, 'url': 'https://example.org/packet.pdf'}, locator)
            with fitz.open(pdf.path) as excerpt:
                self.assertEqual([page.get_text().strip() for page in excerpt],
                                 ['Shared input rules', 'Task A', 'Task A diagram'])
            self.assertEqual([physical_page(locator, page) for page in (1, 2, 3)], [2, 3, 4])
            with self.assertRaises(ValueError):
                physical_page(locator, 4)

    def test_native_markdown_keeps_its_provenance_and_user_edits_survive_export(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pid, cid = str(uuid4()), str(uuid4())
            receipt = root / 'inputs/judge-statements' / pid / 'statement'
            receipt.parent.mkdir(parents=True)
            with fitz.open() as document:
                document.new_page().insert_text((30, 30), 'Source task')
                pdf = document.tobytes()
            parts = {'html': b'<p>Source task</p>', 'md': b'Exact source text. Given a list of numbers, print the largest sum of two different elements.\n', 'pdf': pdf}
            source = {'contest_id': cid, 'url': 'https://www.biko.kr/problem/1',
                      'judge_url': 'https://oj.uz/problem/view/TASK', 'method': 'markdown', 'language': 'ko',
                      'locator': {'revision': 1}, 'assets': [],
                      **{key + '_sha256': hashlib.sha256(body).hexdigest() for key, body in parts.items()}}
            for key, body in parts.items():
                receipt.with_suffix('.' + key).write_bytes(body)
            receipt.with_suffix('.json').write_text(json.dumps(source))
            index = root / 'archive-index.json'
            index.write_text('{}')
            contest = {'id': cid, 'title': 'Contest', 'category': ['Olympiad'], 'year': '2000',
                       'problems': [{'problemId': pid, 'index': 'A'}], 'materials': [], 'problemMaterials': []}
            problem = {'id': pid, 'title': 'Source task', 'link': {'ojuz': source['judge_url']}}
            catalog = {'contests': [contest], 'problems': [problem]}
            args = Namespace(contest=[], output=root, archive_index=index, archive=root / 'archive',
                             selections=root / 'selections.json', extract=True, assemble=True, scan_visuals=False)
            result = export(args, catalog, {})
            path = root / 'problems' / (pid + '.md')
            metadata, _, contents = split_problem(path.read_text(), pid)
            self.assertEqual(metadata['statement']['sources'][0]['method'], 'markdown')
            self.assertEqual(metadata['statement']['status'], 'ready')
            self.assertEqual(contents['statement'].strip(), 'Exact source text. Given a list of numbers, print the largest sum of two different elements.')
            self.assertEqual(result['problems'][pid]['materials']['statement']['markdown_sources'],
                             metadata['statement']['sources'])
            # A converter correction can refresh an unchanged generated body and
            # its review status without mistaking later manual edits for output.
            corrected = b'Exact source text. Given a list of numbers, print the largest sum of two different elements.\n\nRestored source paragraph.\n'
            receipt.with_suffix('.md').write_bytes(corrected)
            source['md_sha256'] = hashlib.sha256(corrected).hexdigest()
            source['issues'] = ['A source formula still needs review.']
            receipt.with_suffix('.json').write_text(json.dumps(source))
            export(args, catalog, {})
            metadata, _, contents = split_problem(path.read_text(), pid)
            self.assertEqual(contents['statement'].strip(), corrected.decode().strip())
            self.assertEqual(metadata['statement']['status'], 'partial')
            self.assertEqual(metadata['statement']['issues'], source['issues'])
            edited = path.read_text().replace('Exact source text. Given a list of numbers, print the largest sum of two different elements.', 'Reviewed source text.')
            path.write_text(edited)
            export(args, catalog, {})
            self.assertEqual(path.read_text(), edited)

    def test_native_statement_upgrades_unchanged_pdf_text_and_keeps_original_pdf(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pid, cid, archive_id = str(uuid4()), str(uuid4()), str(uuid4())
            archive = root / 'archive'
            archive.mkdir()
            with fitz.open() as document:
                document.new_page().insert_text((30, 30), 'Original statement. Given a list of numbers, print the largest sum of two different elements.')
                pdf = document.tobytes()
            sha = hashlib.sha256(pdf).hexdigest()
            (archive / sha).write_bytes(pdf)
            index = root / 'archive-index.json'
            index.write_text(json.dumps({archive_id: {'key': sha, 'sha256': sha, 'size': len(pdf),
                                                       'contentType': 'application/pdf'}}))
            statement_url = 'https://example.org/original.pdf'
            judge_url = 'https://atcoder.jp/contests/example/tasks/example_a'
            contest = {'id': cid, 'title': 'Contest', 'category': ['Olympiad'], 'year': '2000',
                       'problems': [{'problemId': pid, 'index': 'A'}], 'materials': [],
                       'problemMaterials': [{'problemId': pid, 'role': 'statement', 'url': statement_url,
                                             'language': 'en', 'archiveId': archive_id}]}
            problem = {'id': pid, 'title': 'Task', 'link': {'atcoder': judge_url}}
            catalog = {'contests': [contest], 'problems': [problem]}
            args = Namespace(contest=[], output=root, archive_index=index, archive=archive,
                             selections=root / 'selections.json', extract=True, assemble=True, scan_visuals=False)
            first = export(args, catalog, {})
            self.assertEqual(first['problems'][pid]['materials']['statement']['markdown_status'], 'partial')
            target = root / 'inputs/judge-statements' / pid / 'statement'
            target.parent.mkdir(parents=True)
            parts = {'html': b'<p>Original statement. Given a list of numbers, print the largest sum of two different elements.</p>', 'md': b'Original statement. Given a list of numbers, print the largest sum of two different elements.\n', 'pdf': pdf}
            receipt = {'judge': 'atcoder', 'judge_url': judge_url, 'url': judge_url, 'contest_id': cid,
                       'language': 'en', 'method': 'html', 'locator': {'anchor': 'task-statement'}, 'assets': [],
                       **{name + '_sha256': hashlib.sha256(body).hexdigest() for name, body in parts.items()}}
            for extension, body in parts.items():
                target.with_suffix('.' + extension).write_bytes(body)
            target.with_suffix('.json').write_text(json.dumps(receipt))
            updated = export(args, catalog, {})
            material = updated['problems'][pid]['materials']['statement']
            self.assertEqual(material['markdown_status'], 'ready')
            self.assertEqual(material['markdown_sources'][0]['url'], judge_url)
            self.assertEqual(material['pdf']['source']['url'], statement_url)
            self.assertEqual(material['pdf']['sha256'], sha)

    def test_native_statement_upgrades_excerpt_and_keeps_pdf_figure_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pid, cid, archive_id = str(uuid4()), str(uuid4()), str(uuid4())
            archive = root / 'archive'
            archive.mkdir()
            with fitz.open() as document:
                document.new_page().insert_text((30, 30), 'Contest cover')
                page = document.new_page()
                page.insert_text((30, 30), 'Original statement. Given a list of numbers, print the largest sum of two different elements.')
                page.draw_rect(fitz.Rect(40, 60, 100, 110), fill=(1, 0, 0))
                raw = document.tobytes()
            digest = hashlib.sha256(raw).hexdigest()
            (archive / digest).write_bytes(raw)
            index = root / 'archive-index.json'
            index.write_text(json.dumps({archive_id: {'key': digest, 'sha256': digest,
                                                       'size': len(raw), 'contentType': 'application/pdf'}}))
            statement_url = 'https://example.org/contest.pdf'
            judge_url = 'https://codeforces.com/gym/1/problem/A'
            contest = {'id': cid, 'title': 'Contest', 'category': ['ICPC'], 'year': '2000',
                       'problems': [{'problemId': pid, 'index': 'A'}], 'problemMaterials': [],
                       'materials': [{'role': 'statement', 'url': statement_url, 'language': 'en',
                                      'archiveId': archive_id}]}
            catalog = {'contests': [contest], 'problems': [{'id': pid, 'title': 'Task', 'link': {'cf': judge_url}}]}
            selections = root / 'selections.json'
            selections.write_text(json.dumps({pid: {'statement': {
                'contest_id': cid, 'url': statement_url, 'source_sha256': digest,
                'locator': {'pages': [2, 2]},
                'figures': [{'page': 1, 'box': [40, 60, 100, 110], 'alt': 'Source figure'}],
            }}}))
            args = Namespace(contest=[], output=root, archive_index=index, archive=archive,
                             selections=selections, extract=True, assemble=True, scan_visuals=False)
            initial = export(args, catalog, {})['problems'][pid]['materials']['statement']
            self.assertEqual(initial['markdown_status'], 'partial')
            figure = initial['assets'][0]
            native_asset = {'kind': 'image', 'path': figure['path'], 'sha256': figure['sha256'],
                            'source_url': 'https://example.org/figure.png', 'locator': {'ordinal': 1},
                            'alt': 'Source figure'}
            markdown = f'Original statement. Given a list of numbers, print the largest sum of two different elements.\n\n![Source figure]({figure["path"]})\n'
            target = root / 'inputs/judge-statements' / pid / 'statement'
            target.parent.mkdir(parents=True)
            parts = {'html': b'<p>Original statement. Given a list of numbers, print the largest sum of two different elements.</p><img src="figure.png">',
                     'md': markdown.encode(), 'pdf': raw}
            receipt = {'judge': 'cf', 'judge_url': judge_url, 'url': judge_url + '?locale=en',
                       'contest_id': cid, 'language': 'en', 'method': 'html',
                       'locator': {'selector': '.problem-statement'}, 'assets': [native_asset],
                       **{extension + '_sha256': hashlib.sha256(data).hexdigest()
                          for extension, data in parts.items()}}
            for extension, data in parts.items():
                target.with_suffix('.' + extension).write_bytes(data)
            target.with_suffix('.json').write_text(json.dumps(receipt))
            material = export(args, catalog, {})['problems'][pid]['materials']['statement']
            metadata, _, contents = split_problem((root / 'problems' / (pid + '.md')).read_text(), pid)
            self.assertEqual(material['markdown_status'], 'ready')
            self.assertEqual(contents['statement'].strip(), markdown.strip())
            self.assertEqual(metadata['statement']['assets'], [native_asset])
            self.assertEqual(material['pdf']['sha256'], initial['pdf']['sha256'])
            self.assertEqual(material['pdf']['source']['url'], statement_url)
            self.assertEqual(material['source_figures'][0]['source_sha256'], digest)
            self.assertEqual(material['source_figures'][0]['locator']['page'], 2)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_code_leading_newlines_backticks_and_spaces_are_preserved(self):
        fragment = '<p>Example</p><pre><code>\n\n  a  b\n\tindented\tcell\n  ```\n</code></pre>'
        markdown = checked_markdown(fragment, 'https://example.org/task')
        expected = comparable(json.loads(pandoc(fragment, HTML, 'json'))['blocks'], from_html=True)
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
        self.assertEqual(expected, actual)
        self.assertIn('  a  b', markdown)
        self.assertIn('\tindented\tcell', markdown)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_sample_code_inside_table_keeps_columns_and_whitespace(self):
        source = ('<h3>Sample inputs and outputs</h3><table cellpadding="4" width="100%">'
                  '<tr><td>task.in</td><td>task.out</td></tr>'
                  '<tr><td valign="top" data-valign="original"><pre>\n\n1\t 2\n\n</pre></td><td><pre>  3\n</pre></td></tr>'
                  '<tr><td><pre>4 5\n</pre></td><td><pre>9\n\n</pre></td></tr></table>'
                  '<p>Keep the explanation after the samples.</p>')
        markdown = checked_markdown(source, 'https://example.org/samples')
        expected = comparable(json.loads(pandoc(source, HTML, 'json'))['blocks'], from_html=True)
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
        self.assertEqual(expected, actual)
        self.assertIn('1\t 2', markdown)
        self.assertNotIn('CorpusCode', markdown)
        self.assertIn('cellpadding="4"', markdown)
        self.assertIn('valign="top"', markdown)
        self.assertIn('data-valign="original"', markdown)
        self.assertIn('Keep the explanation after the samples.', markdown)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_meaningful_code_blank_lines_survive_markdown_and_html_fallback(self):
        source = '<pre><code>\n\n\tline\tdata\n\n\n</code></pre>'
        markdown = checked_markdown(source, 'https://example.org/code')
        document = json.loads(pandoc(markdown, MARKDOWN, 'json'))
        self.assertEqual(document['blocks'][0]['c'][1], '\n\n\tline\tdata\n\n')
        html = html_block(document)
        restored = json.loads(pandoc(html, HTML, 'json'))
        self.assertEqual(comparable(restored['blocks'], from_html=True),
                         comparable(document['blocks'], from_html=False))

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_table_rules_cannot_silently_disappear_from_native_pdf(self):
        markdown = r'$$\begin{array}{|c|c|}\hline 1&2\\\hline 3&4\\\hline\end{array}$$'
        with self.assertRaisesRegex(ValueError, 'retain TeX table rules'):
            render_pdf(None, 'Table', markdown, {})

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_superscript_and_protected_link_attributes_survive_html_fallback(self):
        fragment = '<p>Analysis by <a class="author" data-id="1" href="mailto:a@example.org">Author</a>.</p><p>Bound 2<sup>8</sup>.</p>'
        markdown = checked_markdown(fragment, 'https://example.org/editorial')
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
        expected = comparable(json.loads(pandoc(fragment, HTML, 'json'))['blocks'], from_html=True)
        self.assertEqual(actual, expected)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_adjacent_lists_code_and_literal_backslashes_survive_fallback(self):
        fragment = """<p>Literal '\\' and /\\\\.</p>
<pre><code>
int main() {

    return 0;
}
</code></pre>
<ul><li>First list</li></ul>
<ul><li>Second list</li></ul>"""
        markdown = checked_markdown(fragment, 'https://example.org/editorial')
        actual = comparable(json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks'], from_html=False)
        expected = comparable(json.loads(pandoc(fragment, HTML, 'json'))['blocks'], from_html=True)
        self.assertEqual(actual, expected)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_preserved_html_formulas_are_parsed_for_pdf_rendering(self):
        text = '<div>\n<p>Bound $N^2$.</p>\n</div>\n'
        raw = json.loads(pandoc(text, MARKDOWN, 'json'))
        self.assertEqual(raw['blocks'][0]['t'], 'RawBlock')
        expanded = expand_html_blocks(raw)
        self.assertEqual(expanded['blocks'][0]['t'], 'Para')
        formula = next(item for item in expanded['blocks'][0]['c'] if item['t'] == 'Math')
        self.assertEqual(formula['c'][1], 'N^2')
        rendered = pandoc(json.dumps(expanded), 'json', 'html', '--mathml')
        self.assertIn('<math', rendered)

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_figure_paragraph_inside_tight_list_keeps_its_source_boundary(self):
        fragment = '''<ul><li>First item.</li><li>Marks cannot be rotated.
<center><img src="https://example.org/marks.png" class="tex-graphics"
style="max-width:100%;max-height:100%;"></center></li><li>Last item.</li></ul>'''
        markdown = checked_markdown(fragment, 'https://example.org/task')
        document = expand_html_blocks(json.loads(pandoc(markdown, MARKDOWN, 'json')))
        item = document['blocks'][0]['c'][1]
        self.assertEqual(len(item), 2)
        self.assertEqual(item[1]['c'][0]['t'], 'Image')

    @unittest.skipUnless(shutil.which('pandoc'), 'Pandoc is required for HTML conversion.')
    def test_codeforces_math_limits_and_highlighted_sample_whitespace_are_preserved(self):
        source = '''<div class="problem-statement"><div class="header">
<div class="title">A. Source task</div>
<div class="time-limit"><div class="property-title">time limit per test</div>2 seconds</div>
<div class="input-file"><div class="property-title">input</div>data.in</div></div>
<div><p>Take $$$n^2$$$ items.</p><p>$$$$$$a+b=3$$$$$$</p></div>
<p><span class="tex-font-style-tt">$$$x+1$$$</span></p>
<p><span class="tex-font-style-bf">blue</span>
<span class="tex-font-style-underline">positive</span>
<span class="tex-font-style-tt">file.bin</span>
<span class="tex-font-style-sc">Conquer the World</span></p>
<p>Inline <span class="tex-font-style-tt">? $$$P$$$ <em>name</em>
<img src="https://example.org/formula.png" align="middle"></span> formula.</p>
<div class="sample-tests"><div class="section-title">Example</div>
<div class="sample-test"><div class="input"><div class="title">Input
<div class="input-output-copier">Copy</div></div><pre>
<div class="test-example-line"></div><div class="test-example-line">  1  2</div>
<div class="test-example-line"></div><div class="test-example-line">$$$literal$$$</div></pre>
</div></div></div></div>'''
        block, title = codeforces_fragment(source, 'https://codeforces.com/gym/1/problem/A', 'A')
        self.assertEqual(title, 'A. Source task')
        markdown = checked_markdown(block.decode_contents(), 'https://codeforces.com/gym/1/problem/A')
        document = expand_html_blocks(json.loads(pandoc(markdown, MARKDOWN, 'json')))

        def nodes(value):
            if isinstance(value, list):
                for item in value:
                    yield from nodes(item)
            elif isinstance(value, dict):
                yield value
                for item in value.values():
                    yield from nodes(item)

        parsed = list(nodes(document))
        formulas = [node['c'] for node in parsed if node.get('t') == 'Math']
        self.assertEqual(formulas, [[{'t': 'InlineMath'}, 'n^2'], [{'t': 'DisplayMath'}, 'a+b=3'],
                                    [{'t': 'InlineMath'}, 'x+1'], [{'t': 'InlineMath'}, 'P']])
        code = [node['c'][1] for node in parsed if node.get('t') == 'CodeBlock']
        self.assertEqual(code, ['\n  1  2\n\n$$$literal$$$'])
        self.assertIn('2 seconds', markdown)
        self.assertIn('data.in', markdown)
        self.assertTrue(any(node.get('t') == 'Strong' and {'t': 'Str', 'c': 'blue'} in node['c']
                            for node in parsed))
        self.assertTrue(any(node.get('t') == 'Underline' and {'t': 'Str', 'c': 'positive'} in node['c']
                            for node in parsed))
        self.assertTrue(any(node.get('t') == 'Code' and node['c'][1] == 'file.bin' for node in parsed))
        self.assertIn('CONQUER THE WORLD', markdown)
        images = [node for node in parsed if node.get('t') == 'Image']
        self.assertEqual(len(images), 1)
        self.assertIn('vertical-align:middle;', dict(images[0]['c'][0][2])['style'])
        self.assertNotIn('Copy', markdown)

    def test_codeforces_wrong_identity_and_document_shell_do_not_become_statements(self):
        body = '<div class="problem-statement"><div class="header"><div class="title">B. Task</div></div><iframe src="task.pdf"></iframe></div>'
        with self.assertRaises(ValueError):
            codeforces_fragment(body, 'https://codeforces.com/gym/1/problem/A', 'A')
        self.assertEqual(codeforces_fragment(body, 'https://codeforces.com/gym/1/problem/B', 'B'), (None, None))

    def test_codeforces_attachment_fallback_is_bound_to_the_same_contest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = CodeforcesSources(root)
            task = {'id': str(uuid4()), 'link': {'cf': 'https://codeforces.com/gym/1/problem/A'}}
            try:
                page = Page('https://codeforces.com/gym/1/attachments', '<h1>Contest attachments</h1>',
                            '2026-12-01T00:00:00Z')
                with patch.object(sources.transport, 'get', return_value=page):
                    self.assertEqual(import_codeforces_task(root, sources, None, task,
                                                           {'contest_id': str(uuid4())}, None),
                                     'contest_attachments')
                self.assertFalse((root / 'inputs/judge-statements' / task['id'] / 'statement.json').exists())
                other = Page('https://codeforces.com/gym/2/attachments', '<h1>Other contest</h1>',
                             '2026-12-01T00:00:00Z')
                with patch.object(sources.transport, 'get', return_value=other), self.assertRaises(ValueError):
                    sources.page('https://codeforces.com/gym/1/problem/B?locale=en')
            finally:
                sources.close()

    @unittest.skipUnless(shutil.which('pandoc') and importlib.util.find_spec('playwright'),
                         'Pandoc and Playwright are required for PDF rendering.')
    def test_tall_source_figure_prints_whole_on_one_page_without_resampling(self):
        from playwright.sync_api import sync_playwright

        pixels = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 300, 1200), False)
        pixels.clear_with(255)
        pixels.set_rect(fitz.IRect(0, 0, 300, 80), (255, 0, 0))
        pixels.set_rect(fitz.IRect(0, 1120, 300, 1200), (0, 0, 255))
        image = pixels.tobytes('png')
        key = '../assets/' + hashlib.sha256(image).hexdigest() + '.png'
        with sync_playwright() as runtime:
            if not Path(runtime.chromium.executable_path).is_file():
                self.skipTest('Install the Playwright Chromium browser for PDF rendering.')
            with runtime.chromium.launch() as browser:
                markdown = (f'<div>\n<p><img src="{key}" alt="Figure" '
                            'style="max-width:100%;max-height:100%;"></p>\n</div>\n')
                body = render_pdf(browser, 'Tall source figure', markdown, {key: {'data': image}})
        with fitz.open(stream=body) as document:
            placements = [(page, item) for page in document for item in page.get_image_info()]
            self.assertEqual(len(placements), 1)
            page, item = placements[0]
            self.assertEqual((item['width'], item['height']), (300, 1200))
            self.assertTrue(page.rect.contains(fitz.Rect(item['bbox'])))


if __name__ == '__main__':
    unittest.main()
