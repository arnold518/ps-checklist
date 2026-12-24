"""Compare native PDF editions before staging a source replacement.

This is an offline evidence gate, not a completeness review or global installer.
Text outside explicitly reviewed figure rectangles must be identical, including
sample whitespace tokens. Figure contents still require visual source review.
"""
from argparse import ArgumentParser
import copy
import difflib
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import fitz

from corpus import hand_checked
from corpus.recorded import recorded_path
from corpus.check_problem_corpus import same_region, same_region_links
from corpus.export_problem_corpus import PdfStore, insert_pdf_pages, read_json, write_file
from corpus.problem_corpus_pipeline import save, sha, single_writer


def outside_words(page, boxes):
    rectangles = [fitz.Rect(box) for box in boxes]
    for box in rectangles:
        if box.is_empty or box.is_infinite or not page.rect.contains(box):
            raise ValueError('A reviewed figure rectangle escapes its native page.')
    result = []
    for word in page.get_text('words', sort=True):
        rectangle = fitz.Rect(word[:4])
        hits = [box for box in rectangles if box.intersects(rectangle)]
        if hits and not any(box.contains(rectangle) for box in hits):
            raise ValueError('A figure rectangle cuts through a source word.')
        if not hits:
            result.append(word[4])
    return result


def compare_editions(original, alternative, figure_boxes):
    """Reject changed prose, samples, page counts, geometry and native actions."""
    if not original.page_count or original.page_count != alternative.page_count:
        raise ValueError('Native editions need the same nonempty physical page count.')
    if original.get_toc() or alternative.get_toc():
        raise ValueError('Document navigation requires a separate edition profile.')
    if any(not isinstance(page, int) or not 1 <= page <= len(original) for page in figure_boxes):
        raise ValueError('A reviewed figure page is outside the native editions.')
    rows = []
    for number, (old, new) in enumerate(zip(original, alternative), 1):
        # Different TeX PDF backends can round A4 by a fraction of one point.
        # Preserve each edition's own page geometry; never resize either copy.
        if any(abs(a-b) > .5 for a, b in zip(old.rect, new.rect)):
            raise ValueError('Native page geometry changed.')
        if any(list(page.annots() or []) or page.get_links() for page in (old, new)):
            raise ValueError('Native links or annotations require a separate edition profile.')
        boxes = figure_boxes.get(number, [])
        before, after = outside_words(old, boxes), outside_words(new, boxes)
        if not before or before != after:
            raise ValueError(f'Prose or sample tokens outside reviewed figures changed on page {number}.')
        a, b = old.get_text(sort=True).split(), new.get_text(sort=True).split()
        delta = [{'operation': op, 'old_tokens': a[i:j], 'new_tokens': b[k:l]}
                 for op, i, j, k, l in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
                 if op != 'equal']
        rows.append({'page': number, 'original_page_box': list(old.rect),
                     'alternative_page_box': list(new.rect), 'outside_figure_tokens': len(before),
                     'outside_figure_tokens_identical': True,
                     'reviewed_figure_boxes': boxes, 'all_text_token_changes': delta,
                     'original_drawing_groups': len(old.get_drawings()),
                     'alternative_drawing_groups': len(new.get_drawings()),
                     'original_bitmap_placements': len(old.get_image_info()),
                     'alternative_bitmap_placements': len(new.get_image_info())})
    return {'status': 'native-editions-text-equivalent-outside-reviewed-figures',
            'page_count': len(rows), 'pages': rows,
            'figure_contents_automatically_reviewed': False,
            'text_equivalence_establishes_graphic_completeness': False}


def checked_figure_box(page, coordinates):
    """Reject a crop through native words, vector ink or a bitmap placement."""
    box = fitz.Rect(coordinates)
    outside_words(page, [coordinates])
    marks = [fitz.Rect(rect) for kind, rect in page.get_bboxlog()
             if kind in ('fill-path', 'stroke-path', 'fill-image')]
    for mark in marks:
        if box.intersects(mark) and not box.contains(mark):
            raise ValueError('A figure rectangle cuts through native vector ink or an image.')
    return coordinates


def stage(corpus, profile_path, output):
    corpus, output = Path(corpus).resolve(), Path(output).resolve()
    profile = read_json(profile_path)
    if (corpus == output or output.is_relative_to(corpus) or corpus.is_relative_to(output)
            or hand_checked(output)):
        raise ValueError('Use isolated edition staging outside the corpus and raw registries.')
    if sha(corpus/'manifest.json') != profile['baseline_manifest_sha256']:
        raise ValueError('The reviewed edition baseline changed.')
    manifest = read_json(corpus/'manifest.json')
    cid, role = profile['contest_id'], profile['role']
    if role not in ('statement', 'editorial'):
        raise ValueError('Unknown native edition role.')
    contest = manifest['contests'][cid]
    if contest['problems'] != profile['catalog_lineup']:
        raise ValueError('The reviewed edition lineup changed.')
    paths = {key: recorded_path(profile[key]['path']) for key in ('original', 'alternative')}
    for key, path in paths.items():
        if sha(path) != profile[key]['sha256']:
            raise ValueError('Native edition bytes changed: '+key)
    old_contest = contest['materials'][role]['pdf']
    if old_contest['sha256'] != profile['original']['sha256']:
        raise ValueError('The retained original is not the selected contest booklet.')
    if sha(corpus/old_contest['path']) != old_contest['sha256']:
        raise ValueError('The selected original contest PDF changed.')
    boxes = {int(k): v for k, v in profile['reviewed_figure_boxes'].items()}
    with fitz.open(paths['original']) as original, fitz.open(paths['alternative']) as alternative:
        comparison = compare_editions(original, alternative, boxes)
        with single_writer(output):
            if (output/'edition-staging-receipt.json').exists():
                raise ValueError('A completed edition stage is immutable; use a new output.')
            store = PdfStore(output, output/'unused-archive', {})
            old_book = store.object(paths['original'].read_bytes(), 'archived')
            new_book = store.object(paths['alternative'].read_bytes(), 'archived')
            retained = {'contest': copy.deepcopy(old_contest), 'problems': {}}
            retained['contest']['path'] = store.slot('retained/contests', cid, role, old_book)['path']
            scoped = {'schema_version': 1, 'problems': {}, 'contests': {cid: copy.deepcopy(contest)}}
            rows = []
            for member in contest['problems']:
                pid = member['problemId']
                record = copy.deepcopy(manifest['problems'][pid])
                material = record['materials'][role]
                previous = material['pdf']
                source = previous['source']
                locator = source.get('locator') or {}
                if (source['url'] != profile['original']['url'] or source['contest_id'] != cid
                        or source['source_sha256'] != old_book.digest or set(locator) != {'pages', 'heading'}):
                    raise ValueError('The prior problem PDF is not a simple excerpt of this original.')
                first, last = locator['pages']
                if not 1 <= first <= last <= len(alternative):
                    raise ValueError('A problem excerpt escapes its edition.')
                if locator['heading'] not in ' '.join(alternative[first-1].get_text().split()):
                    raise ValueError('The native problem heading changed.')
                if sha(corpus/previous['path']) != previous['sha256']:
                    raise ValueError('The selected original problem PDF changed.')
                with fitz.open() as document:
                    insert_pdf_pages(document, alternative, from_page=first-1, to_page=last-1)
                    pdf = store.object(document.tobytes(garbage=4, deflate=True, no_new_id=True), 'excerpt')
                with fitz.open(pdf.path) as excerpt:
                    for index, page in enumerate(excerpt):
                        region = {'page': first+index, 'box': list(alternative[first+index-1].rect)}
                        if (not same_region(page, alternative, region)
                                or not same_region_links(page, alternative[first+index-1], region,
                                                         profile['alternative']['url'])):
                            raise ValueError('An alternative excerpt lost native page content.')
                retained_pdf = store.object((corpus/previous['path']).read_bytes(), previous['kind'])
                retained_slot = {**previous, 'path': store.slot('retained/problems', pid, role, retained_pdf)['path']}
                write_file(output/'retained-markdown'/(pid+'.md'), (corpus/'problems'/(pid+'.md')).read_bytes())
                retained['problems'][pid] = {'material': copy.deepcopy(material), 'pdf': retained_slot,
                    'whole_markdown': {'path': 'retained-markdown/'+pid+'.md',
                                       'sha256': sha(output/'retained-markdown'/(pid+'.md'))}}
                new_source = {**source, 'url': profile['alternative']['url'], 'archive_id': None,
                              'material_id': None, 'source_sha256': new_book.digest, 'method': None}
                material['pdf'] = {**store.slot('problems', pid, role, pdf), 'source': new_source}
                material['preferred_source'] = new_source
                material['markdown_status'] = 'partial'
                material['markdown_sources'] = []
                material['assets'] = []
                material.pop('source_figures', None)
                scoped['problems'][pid] = record
                rows.append({'problem_id': pid, 'index': member['index'], 'pdf': material['pdf'],
                             'native_pages_compared': last-first+1, 'native_page_content_preserved': True})
            contest_material = scoped['contests'][cid]['materials'][role]
            contest_material['pdf'] = store.slot('contests', cid, role, new_book)
            save(output/'manifest.json', scoped)
            save(output/'inputs/archive-index.json', {})
            runtime = 'inputs/renderers/mathjax-3.2.2-tex-svg-full.js'
            write_file(output/runtime, (corpus/runtime).read_bytes())
            save(output/'profile.json', profile)
            save(output/'edition-comparison.json', comparison)
            save(output/'retained-source-versions.json', retained)
            receipt = {'status': 'alternate-native-edition-staged-not-installed-or-Markdown-approved',
                       'baseline_manifest_sha256': profile['baseline_manifest_sha256'],
                       'staged_manifest_sha256': sha(output/'manifest.json'),
                       'profile_sha256': sha(output/'profile.json'),
                       'retained_source_versions_sha256': sha(output/'retained-source-versions.json'),
                       'edition_comparison_sha256': sha(output/'edition-comparison.json'),
                       'problem_PDFs': len(rows), 'native_pages_compared': sum(r['native_pages_compared'] for r in rows),
                       'original_and_alternative_retained': True, 'global_corpus_modified': False,
                       'records': rows}
            save(output/'edition-staging-receipt.json', receipt)
            return receipt


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, required=True)
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    receipt = stage(args.corpus, args.profile, args.output)
    print({k: v for k, v in receipt.items() if k != 'records'})


if __name__ == '__main__':
    main()
