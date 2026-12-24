"""Propose exact-heading editorial splits, prove native coverage, and stage PDFs.

Conservative profile: one column, A.. task headings, ruled common header/footer,
no navigation/annotations/widgets. It refuses unsupported or ambiguous layouts.
This does not approve fresh Markdown, edit registries, or install global PDFs.
"""
from argparse import ArgumentParser
from collections import defaultdict
import copy
import json
from pathlib import Path
import re
import sys
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import fitz

from corpus import hand_checked
from corpus.check_problem_corpus import same_region, same_region_links
from corpus.export_problem_corpus import (
    DEFAULT_OUTPUT, PdfStore, checked_regions, extract_text, physical_page,
    read_json, source_info, write_file,
)
from corpus.problem_corpus_pipeline import Cache, environment, save, sha, single_writer
from storage.archive import LOCAL_ROOT

PROFILE = 'single-column-exact-task-headings-v1'
HEADING = re.compile(r'^Problem ([A-Z][A-Z0-9]*)\. (.+)$')


def normalized(text):
    # Identity matching only. Native extracted text and PDF glyphs are not edited.
    return ' '.join(unicodedata.normalize('NFKC', text).translate(
        str.maketrans({'’': "'", '‘': "'", '“': '"', '”': '"'})).split())


def inspect_page(page):
    raw = page.get_text('rawdict', flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
    chars, headings = [], []
    for block in raw['blocks']:
        for line in block.get('lines', []):
            text = ''.join(c['c'] for s in line['spans'] for c in s['chars'])
            match = HEADING.fullmatch(text.strip())
            if match and max(s['size'] for s in line['spans']) >= 12:
                headings.append({'index': match[1], 'title': match[2],
                                 'text': text, 'box': list(line['bbox'])})
            for span in line['spans']:
                for char in span['chars']:
                    if not char['c'].isspace():
                        chars.append({'text': char['c'], 'font': span['font'],
                                      'origin': list(char['origin']), 'box': list(char['bbox'])})
    if page.rotation or page.get_links() or list(page.annots() or []) or list(page.widgets() or []):
        raise ValueError('Rotated pages or native navigation/annotations need another profile.')
    ink = [fitz.Rect(c['box']) for c in chars]
    rules = []
    for drawing in page.get_drawings():
        pad = (drawing.get('width') or 0) / 2
        ink.append(fitz.Rect(drawing['rect']) + (-pad, -pad, pad, pad))
        for item in drawing['items']:
            if (item[0] == 'l' and abs(item[1].y - item[2].y) < .01
                    and abs(item[1].x - item[2].x) > .65 * page.rect.width):
                rules.append(item[1].y)
    images = page.get_image_info()
    ink.extend(fitz.Rect(image['bbox']) for image in images)
    rules = sorted(set(round(y, 4) for y in rules))
    if len(rules) != 2 or rules[0] > 90 or rules[-1] < page.rect.height - 90:
        raise ValueError('Exactly two common header/footer rules are required.')
    top, bottom = rules[0] + 2, rules[-1] - 2
    for cut in (top, bottom):
        if any(box.y0 < cut < box.y1 for box in ink):
            raise ValueError('A proposed context boundary crosses native ink.')
    return {'headings': headings, 'chars': chars, 'ink': ink, 'top': top, 'bottom': bottom,
            'header_text': page.get_text(clip=fitz.Rect(0, 0, page.rect.width, top)),
            'footer_text': page.get_text(clip=fitz.Rect(0, bottom, page.rect.width, page.rect.height)),
            'bitmap_placements': len(images)}


def propose(document, members, problems):
    if not members:
        raise ValueError('A booklet needs a complete contest lineup.')
    identities = [m['index'] for m in members]
    if len(set(identities)) != len(members):
        raise ValueError('Task indices are ambiguous.')
    inspected = [inspect_page(page) for page in document]
    observed = [h for page in inspected for h in page['headings']]
    if [h['index'] for h in observed] != identities:
        raise ValueError('Native task headings do not match the complete ordered contest lineup.')
    for member, heading in zip(members, observed, strict=True):
        title = problems[member['problemId']]['title']
        if normalized(heading['title']) != normalized(title):
            raise ValueError('Native task title differs from its catalog identity: ' + member['index'])
    if max(h['box'][0] for h in observed) - min(h['box'][0] for h in observed) > 1:
        raise ValueError('Task headings are not aligned in one column.')
    by_index = {m['index']: m['problemId'] for m in members}
    regions = defaultdict(list)
    active = None
    page_audits = []
    for number, (page, evidence) in enumerate(zip(document, inspected, strict=True), 1):
        top, bottom = evidence['top'], evidence['bottom']
        segments = []
        start = top
        for heading in evidence['headings']:
            y = heading['box'][1]
            if not top <= y < bottom:
                raise ValueError('Task heading lies outside the proposed body.')
            if active is not None:
                previous = [box.y1 for box in evidence['ink'] if top <= box.y0 and box.y1 <= y]
                end_of_previous = max(previous, default=top)
                if end_of_previous >= y - .2:
                    raise ValueError('There is no safe whitespace gap before a task heading.')
                cut = (end_of_previous + y) / 2
                if cut > start:
                    segments.append((active, start, cut))
                start = cut
            active = heading['index']
        if active is None:
            raise ValueError('Unassigned introductory text needs explicit shared context review.')
        segments.append((active, start, bottom))
        # A page whose first heading starts at the top belongs to the new task,
        # rather than giving its empty top margin to the preceding task.
        segments = [(index, y0, y1) for index, y0, y1 in segments
                    if any(y0 <= c['box'][1] and c['box'][3] <= y1 for c in evidence['chars'])]
        for index, y0, y1 in segments:
            pid = by_index[index]
            regions[pid].extend([
                {'page': number, 'box': [0, 0, page.rect.width, top], 'context': True},
                {'page': number, 'box': [0, y0, page.rect.width, y1]},
                {'page': number, 'box': [0, bottom, page.rect.width, page.rect.height], 'context': True},
            ])
        cuts = sorted({top, bottom, *[y for _, y0, y1 in segments for y in (y0, y1)]})
        if any(box.y0 < cut < box.y1 for cut in cuts for box in evidence['ink']):
            raise ValueError('A task boundary crosses native glyphs, strokes, or image bounds.')
        selected = [fitz.Rect(r['box']) for pid in regions for r in regions[pid] if r['page'] == number]
        if any(not any((r + (-.001, -.001, .001, .001)).contains(box) for r in selected)
               for box in evidence['ink']):
            raise ValueError('A native glyph, drawn path, or image would be omitted.')
        page_audits.append({'page': number, 'native_nonspace_glyphs': len(evidence['chars']),
                            'headings': evidence['headings'],
                            'native_bitmap_placements': evidence['bitmap_placements'],
                            'all_native_ink_covered': True, 'no_cuts_cross_native_ink': True,
                            'header_text': evidence['header_text'], 'footer_text': evidence['footer_text']})
    if set(regions) != {m['problemId'] for m in members}:
        raise ValueError('The source did not provide every task.')
    for ranges in regions.values():
        checked_regions(document, ranges)
    return dict(regions), page_audits


def glyph_selection(document, regions):
    """Native glyph identity/geometry with repeated context deduplicated."""
    result = set()
    for region in regions:
        page = document[region['page'] - 1]
        box = fitz.Rect(region['box']) + (-.001, -.001, .001, .001)
        raw = page.get_text('rawdict', flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
        for block in raw['blocks']:
            for line in block.get('lines', []):
                for span in line['spans']:
                    for char in span['chars']:
                        if not char['c'].isspace() and box.contains(fitz.Rect(char['bbox'])):
                            result.add((region['page'], span['font'], char['c'], *char['origin']))
    return result


def stage_book(corpus, output, contest_id, *, archive=LOCAL_ROOT, compare_reviewed=False):
    corpus, output = Path(corpus).resolve(), Path(output).resolve()
    if output.is_relative_to(corpus) or corpus.is_relative_to(output) or hand_checked(output):
        raise ValueError('Shared booklet preparation requires an isolated output.')
    started = time.monotonic()
    manifest_hash = sha(corpus / 'manifest.json')
    manifest = read_json(corpus / 'manifest.json')
    contest = manifest['contests'][contest_id]
    members = contest['problems']
    ids = {m['problemId'] for m in members}
    if any({x['contest_id'] for x in manifest['problems'][p]['memberships']} != {contest_id} for p in ids):
        raise ValueError('This pilot requires complete single-contest membership closure.')
    material = contest['materials']['editorial']
    if not material.get('pdf') or material['pdf']['kind'] != 'archived':
        raise ValueError('A retained original archived editorial booklet is required.')
    sources = [s for s in material['sources'] if s.get('archive_id')
               and s.get('source_sha256') == material['pdf']['sha256']]
    if len(sources) != 1:
        raise ValueError('The source booklet does not have a unique archive binding.')
    source = sources[0]
    archives = read_json(corpus / 'inputs/archive-index.json')
    metadata = archives[source['archive_id']]
    original = Path(archive) / metadata['sha256']
    if sha(original) != source['source_sha256'] or original.stat().st_size != metadata['size']:
        raise ValueError('Native source archive bytes changed.')
    env = environment()
    env['booklet_mapper_sha256'] = sha(Path(__file__))
    cache = Cache(output, env)
    inputs = {'profile': PROFILE, 'source': source, 'members': members,
              'titles': {p: manifest['problems'][p]['title'] for p in ids}}
    with single_writer(output):
        def build(folder):
            with fitz.open(original) as document:
                regions, audits = propose(document, members, manifest['problems'])
                native_headings = {h['index']: h['title'] for page in audits
                                   for h in page['headings']}
            save(folder / 'proposed-regions.json', regions)
            save(folder / 'native-headings.json', native_headings)
            save(folder / 'source-page-coverage.json', audits)
            return {'problems': len(regions), 'native_source_pages': len(audits)}

        mapping, mapped = cache.step('booklet-map', inputs, build)
        regions = read_json(mapping / 'proposed-regions.json')
        native_headings = read_json(mapping / 'native-headings.json')
        raw_source = {'archiveId': source['archive_id'], 'url': source['url'],
                      'scope': 'contest', 'contest_id': contest_id, 'language': source.get('language')}
        proposals, records = {}, []
        store = PdfStore(output, Path(archive), archives)
        with fitz.open(original) as document:
            for member in members:
                pid = member['problemId']
                locator = {'regions': regions[pid], 'heading': 'Problem ' + member['index'] + '. ' +
                           native_headings[member['index']]}
                info = source_info(raw_source, archives, locator)

                def prepare(folder):
                    pdf = store.selected_pdf(raw_source, locator)
                    write_file(folder / 'editorial.pdf', pdf.path.read_bytes())
                    write_file(folder / 'problems/editorial.md', extract_text(pdf).encode())
                    checks = []
                    with fitz.open(pdf.path) as excerpt:
                        for i, region in enumerate(regions[pid]):
                            if not (same_region(excerpt[i], document, region)
                                    and same_region_links(excerpt[i], document[region['page'] - 1], region, source['url'])):
                                raise ValueError('A native excerpt differs from its source region.')
                            checks.append({'region': region, 'native_comparison_passed': True})
                    save(folder / 'native-region-checks.json', checks)
                    return {'PDF_sha256': pdf.digest, 'source': info, 'regions_checked': len(checks),
                            'markdown_status': 'partial', 'fresh_Markdown_reviewed': False}

                folder, record = cache.step('booklet-excerpt', {'source': info}, prepare)
                comparisons = None
                if compare_reviewed:
                    previous = manifest['problems'][pid]['materials']['editorial'].get('pdf')
                    if not previous or previous.get('source', {}).get('source_sha256') != source['source_sha256']:
                        raise ValueError('The completed comparison fixture uses a different original source.')
                    gold = previous['source'].get('locator', {}).get('regions')
                    if not gold:
                        raise ValueError('A completed region-selection fixture is required.')
                    equal = glyph_selection(document, regions[pid]) == glyph_selection(document, gold)
                    if not equal:
                        raise ValueError('Proposed task glyph coverage differs from its reviewed source regions.')
                    comparisons = {'all_selected_native_glyph_identities_and_origins_equal': True,
                                   'identical_PDF_bytes_claimed': False,
                                   'blank_margin_cuts_may_differ': True}
                proposals[pid] = {'editorial': {'contest_id': contest_id, 'url': source['url'],
                                               'source_sha256': source['source_sha256'], 'locator': locator}}
                records.append({**member, **record, 'artifact_root': str(folder.relative_to(output)),
                                'comparison_with_completed_regions': comparisons})
        save(output / 'source-selection-proposals.json', proposals)
        report = {'status': 'native-editorial-PDFs-staged-Markdown-partial', 'profile': PROFILE,
                  'contest_id': contest_id, 'contest_title': contest['title'],
                  'source': source, 'native_source_pages': mapped['native_source_pages'],
                  'problem_PDFs_staged': len(records),
                  'PDFs_missing_globally_before_stage': sum(not manifest['problems'][p]['materials']['editorial']['pdf'] for p in ids),
                  'regions_compared': sum(r['regions_checked'] for r in records),
                  'records': records, 'stage_events': cache.events,
                  'model_calls': 0, 'network_requests': 0, 'global_install_performed': False,
                  'elapsed_seconds': time.monotonic() - started,
                  'global_manifest_unchanged': sha(corpus / 'manifest.json') == manifest_hash}
        save(output / 'report.json', report)
        return report


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--contest', required=True)
    parser.add_argument('--compare-reviewed', action='store_true')
    args = parser.parse_args()
    result = stage_book(args.corpus, args.output, args.contest, compare_reviewed=args.compare_reviewed)
    print(json.dumps({k: v for k, v in result.items() if k not in ('records', 'stage_events')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
