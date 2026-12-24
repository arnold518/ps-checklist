"""Stage ruled portrait analysis books, including shared introductory tables.

Repeated margin rules identify publication context independently of body tables.
Every glyph, image and drawn path must remain within an assigned native region.
Fresh Markdown stays partial; this module never installs global inputs.
"""
from argparse import ArgumentParser
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import fitz

from corpus import hand_checked
from corpus.check_problem_corpus import same_region, same_region_links
from corpus.export_problem_corpus import (
    DEFAULT_OUTPUT, PdfStore, checked_regions, extract_text, read_json,
    source_info, write_file,
)
from corpus.presentation_corpus_navigation import annotation_xrefs
from corpus.problem_corpus_pipeline import Cache, environment, save, sha, single_writer
from corpus.batches.problem_corpus_shared_book import HEADING, glyph_selection, normalized
from corpus.batches.problem_corpus_slides import statement_aliases
from storage.archive import LOCAL_ROOT

PROFILE = 'portrait-repeated-margin-rules-and-shared-summary-v1'


def inspect(page):
    lines, ink, rules = [], [], set()
    raw = page.get_text('rawdict', flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)
    for block in raw['blocks']:
        for line in block.get('lines', []):
            text = ''.join(c['c'] for s in line['spans'] for c in s['chars'])
            lines.append({'text': text, 'box': list(line['bbox']),
                          'size': max(s['size'] for s in line['spans']),
                          'fonts': sorted({s['font'] for s in line['spans']})})
            ink.extend(fitz.Rect(c['bbox']) for s in line['spans']
                       for c in s['chars'] if not c['c'].isspace())
    drawings = []
    for drawing in page.get_drawings():
        pad = (drawing.get('width') or 0) / 2
        box = fitz.Rect(drawing['rect']) + (-pad, -pad, pad, pad)
        drawings.append(box)
        ink.append(box)
        for item in drawing['items']:
            if (item[0] == 'l' and abs(item[1].y - item[2].y) < .01
                    and abs(item[1].x - item[2].x) > .65 * page.rect.width):
                rules.add(round(item[1].y, 3))
    images = [fitz.Rect(image['bbox']) for image in page.get_image_info()]
    ink.extend(images)
    return {'lines': lines, 'ink': ink, 'rules': rules,
            'images': images, 'drawings': drawings}


def native_artwork_selection(document, regions):
    result = set()
    for region in regions:
        page = document[region['page'] - 1]
        box = fitz.Rect(region['box']) + (-.001, -.001, .001, .001)
        evidence = inspect(page)
        for kind in ('images', 'drawings'):
            for i, native in enumerate(evidence[kind]):
                if box.contains(native):
                    result.add((region['page'], kind, i, *native))
    return result


def propose(document, members, titles, year):
    if (not members or len({m['index'] for m in members}) != len(members)
            or len({m['problemId'] for m in members}) != len(members)):
        raise ValueError('Require a complete unambiguous ordered contest lineup.')
    if not 1 <= len(document) <= 150:
        raise ValueError('Portrait source exceeds the 150-page staging budget.')
    if (document.get_toc() or document.embfile_count() or any(
            document.xref_get_key(document.pdf_catalog(), key)[0] != 'null'
            for key in ('AcroForm', 'Names', 'OpenAction', 'AA'))):
        raise ValueError('Native navigation, actions, forms or attachments need another profile.')
    size = document[0].rect
    for page in document:
        if (page.rect.width >= page.rect.height or page.rotation
                or page.cropbox_position != fitz.Point(0, 0)
                or any(abs(a-b) > .01 for a, b in zip(page.rect, size))
                or annotation_xrefs(page)
                or any(document.xref_get_key(page.xref, key)[0] != 'null'
                       for key in ('AA', 'Dur', 'Trans'))):
            raise ValueError('Require static unrotated portrait pages without native annotations.')
    inspected = [inspect(page) for page in document]
    common = set.intersection(*(p['rules'] for p in inspected))
    upper = [y for y in common if 0 < y < 90]
    lower = [y for y in common if size.height-90 < y < size.height]
    if len(upper) != 1 or len(lower) != 1:
        raise ValueError('Require one repeated upper margin rule and one lower margin rule.')
    top, bottom = upper[0]+2, lower[0]-2
    observed, headers = [], []
    for number, evidence in enumerate(inspected, 1):
        if any(box.y0 < cut < box.y1 for cut in (top, bottom) for box in evidence['ink']):
            raise ValueError('A publication boundary crosses native ink.')
        header = '\n'.join(line['text'] for line in evidence['lines'] if line['box'][3] <= top)
        footer = [line for line in evidence['lines'] if line['box'][1] >= bottom]
        if (len(footer) != 1 or normalized(footer[0]['text']) != f'Page {number} of {len(document)}'):
            raise ValueError('Native footer pagination does not match physical source pages.')
        headers.append(normalized(header))
        headings = []
        for line in evidence['lines']:
            match = HEADING.fullmatch(normalized(line['text']))
            if match and line['size'] >= 12:
                if not top <= line['box'][1] < bottom:
                    raise ValueError('A native task heading lies outside the body.')
                headings.append({**line, 'index': match[1], 'title': match[2]})
        evidence['headings'] = sorted(headings, key=lambda h: (h['box'][1], h['box'][0]))
        observed.extend(evidence['headings'])
    years = re.findall(r'(?:19|20)\d{2}', str(year))
    if (not headers[0] or len(set(headers)) != 1 or not years
            or not any(re.search(r'(?<!\d)'+y+r'(?!\d)', headers[0]) for y in years)):
        raise ValueError('Repeated publication context must agree and include the contest year.')
    if [h['index'] for h in observed] != [m['index'] for m in members]:
        raise ValueError('Native task headings differ from the complete ordered contest lineup.')
    for member, heading in zip(members, observed, strict=True):
        if normalized(heading['title']) not in titles[member['problemId']]:
            raise ValueError('A native task title differs from its source-bound identity.')
        if (abs(heading['box'][0]-observed[0]['box'][0]) > 1
                or abs(heading['size']-observed[0]['size']) > .5
                or heading['fonts'] != observed[0]['fonts']):
            raise ValueError('Native task heading geometry or typography changes.')
    by_index = {m['index']: m['problemId'] for m in members}
    body, intro, active, audits = defaultdict(list), [], None, []
    for number, (page, evidence) in enumerate(zip(document, inspected, strict=True), 1):
        segments, start = [], top
        for heading in evidence['headings']:
            y = heading['box'][1]
            previous = [box.y1 for box in evidence['ink'] if top <= box.y0 and box.y1 <= y]
            end = max(previous, default=top)
            if end >= y-.2:
                raise ValueError('There is no safe whitespace gap before a task heading.')
            cut = (end+y)/2
            if cut > start:
                segments.append((active, start, cut))
            start, active = cut, by_index[heading['index']]
        segments.append((active, start, bottom))
        segments = [(pid, y0, y1) for pid, y0, y1 in segments
                    if any(y0 <= box.y0 and box.y1 <= y1 for box in evidence['ink'])]
        cuts = {top, bottom, *[y for _, y0, y1 in segments for y in (y0, y1)]}
        if any(box.y0 < cut < box.y1 for cut in cuts for box in evidence['ink']):
            raise ValueError('A task boundary crosses native glyphs, vectors or images.')
        for pid, y0, y1 in segments:
            region = {'page': number, 'box': [0, y0, page.rect.width, y1]}
            if pid is None:
                intro.append({**region, 'context': True})
            else:
                body[pid].append(region)
        audits.append({'page': number, 'headings': evidence['headings'],
            'native_bitmap_placements': len(evidence['images']),
            'native_drawing_groups': len(evidence['drawings']),
            'no_cuts_cross_native_ink': True})
    if intro:
        if max(r['page'] for r in intro) > 3:
            raise ValueError('Shared introductory context exceeds the three-page budget.')
        text = document[intro[0]['page']-1].get_text(clip=fitz.Rect(intro[0]['box']))
        if not normalized(text).startswith('Problems summary'):
            raise ValueError('Unassigned introductory material needs explicit shared-summary identity.')
    if set(body) != {m['problemId'] for m in members}:
        raise ValueError('A native task body is absent.')
    regions = {}
    for pid, assigned in body.items():
        selected = [*intro, *assigned]
        for number in sorted({r['page'] for r in selected}):
            width = document[number-1].rect.width
            selected.extend([
                {'page': number, 'box': [0, 0, width, top], 'context': True},
                {'page': number, 'box': [0, bottom, width, size.height], 'context': True},
            ])
        selected.sort(key=lambda r: (r['page'], r['box'][1]))
        checked_regions(document, selected)
        regions[pid] = selected
    for number, evidence in enumerate(inspected, 1):
        selected = [fitz.Rect(r['box']) for ranges in regions.values()
                    for r in ranges if r['page'] == number]
        if any(not any((r+(-.001, -.001, .001, .001)).contains(box) for r in selected)
               for box in evidence['ink']):
            raise ValueError('A native glyph, vector path or image would be omitted.')
        audits[number-1].update(all_native_ink_covered=True,
                               shared_intro_regions=[r for r in intro if r['page'] == number])
    return regions, audits


def stage(corpus, output, contest_id, manifest_path=None, *, compare_reviewed=False):
    corpus, output = Path(corpus).resolve(), Path(output).resolve()
    if output.is_relative_to(corpus) or corpus.is_relative_to(output) or hand_checked(output):
        raise ValueError('Use isolated native staging outside the global corpus.')
    manifest_path = Path(manifest_path or corpus/'manifest.json')
    raw = manifest_path.read_bytes()
    if manifest_path.suffix == '.gz':
        raw = gzip.decompress(raw)
    manifest = json.loads(raw)
    snapshot, started = hashlib.sha256(raw).hexdigest(), time.monotonic()
    contest = manifest['contests'][contest_id]
    members = contest['problems']
    if any({m['contest_id'] for m in manifest['problems'][r['problemId']]['memberships']} != {contest_id}
           for r in members):
        raise ValueError('This profile requires complete single-contest ownership.')
    material = contest['materials']['editorial']
    if not material.get('pdf') or material['pdf']['kind'] != 'archived':
        raise ValueError('Require a retained original archived editorial booklet.')
    sources = [s for s in material['sources'] if s.get('archive_id')
               and s.get('source_sha256') == material['pdf']['sha256']]
    if len(sources) != 1:
        raise ValueError('Native source archive binding is ambiguous.')
    source = sources[0]
    archives = read_json(corpus/'inputs/archive-index.json')
    metadata = archives[source['archive_id']]
    original = Path(LOCAL_ROOT)/metadata['sha256']
    if sha(original) != source['source_sha256'] or original.stat().st_size != metadata['size']:
        raise ValueError('Native archive bytes changed.')
    env = environment()
    env['portrait_profile_sha256'] = sha(Path(__file__))
    env['alias_helper_sha256'] = sha(ROOT/'corpus/batches/problem_corpus_slides.py')
    env['shared_book_helper_sha256'] = sha(ROOT/'corpus/batches/problem_corpus_shared_book.py')
    with single_writer(output):
        titles, aliases = statement_aliases(corpus, manifest, contest_id)
        cache = Cache(output, env)
        def mapping(folder):
            with fitz.open(original) as document:
                regions, audits = propose(document, members, titles, contest.get('year'))
            save(folder/'regions.json', regions)
            save(folder/'source-page-coverage.json', audits)
            save(folder/'statement-native-title-aliases.json', aliases)
            return {'native_source_pages': len(audits)}
        mapped, mapped_result = cache.step('portrait-map', {'source': source, 'members': members,
            'titles': titles, 'aliases': aliases, 'year': contest.get('year')}, mapping)
        regions = read_json(mapped/'regions.json')
        headings = {h['index']: h['text'] for row in read_json(mapped/'source-page-coverage.json')
                    for h in row['headings']}
        raw_source = {'archiveId': source['archive_id'], 'url': source['url'], 'scope': 'contest',
                      'contest_id': contest_id, 'language': source.get('language')}
        store, records, proposals = PdfStore(output, Path(LOCAL_ROOT), archives), [], {}
        with fitz.open(original) as document:
            for member in members:
                pid = member['problemId']
                locator = {'regions': regions[pid], 'heading': headings[member['index']]}
                info = source_info(raw_source, archives, locator)
                old = manifest['problems'][pid]['materials']['editorial'].get('pdf')
                comparison = None
                if compare_reviewed:
                    prior = (old or {}).get('source') or {}
                    gold = (prior.get('locator') or {}).get('regions')
                    if (prior.get('source_sha256') != source['source_sha256'] or not gold
                            or glyph_selection(document, regions[pid]) != glyph_selection(document, gold)
                            or native_artwork_selection(document, regions[pid])
                            != native_artwork_selection(document, gold)):
                        raise ValueError('Completed native region ownership differs.')
                    comparison = {'native_glyph_identities_and_origins_equal': True,
                                  'native_bitmap_and_vector_ownership_equal': True,
                                  'identical_PDF_bytes_claimed': False}
                def excerpt(folder):
                    selected = store.selected_pdf(raw_source, locator)
                    write_file(folder/'editorial.pdf', selected.path.read_bytes())
                    write_file(folder/'problems/editorial.md', extract_text(selected).encode())
                    checks = []
                    with fitz.open(selected.path) as copied:
                        if len(copied) != len(regions[pid]):
                            raise ValueError('Native excerpt region count changed.')
                        for i, region in enumerate(regions[pid]):
                            if not (same_region(copied[i], document, region)
                                    and same_region_links(copied[i], document[region['page']-1],
                                                          region, source['url'])):
                                raise ValueError('Copied native region differs from the original.')
                            checks.append({'region': region, 'native_comparison_passed': True})
                    save(folder/'native-region-checks.json', checks)
                    return {'PDF_sha256': selected.digest, 'source': info,
                            'regions_checked': len(checks), 'markdown_status': 'partial',
                            'fresh_Markdown_reviewed': False}
                folder, record = cache.step('portrait-excerpt', {'source': info}, excerpt)
                records.append({**member, **record, 'artifact_root': str(folder.relative_to(output)),
                                'comparison_with_completed_regions': comparison})
                proposals[pid] = {'editorial': {'contest_id': contest_id, 'url': source['url'],
                    'source_sha256': source['source_sha256'], 'locator': locator}}
        save(output/'source-selection-proposals.json', proposals)
        report = {'status': 'native-editorial-PDFs-staged-Markdown-partial', 'profile': PROFILE,
            'contest_id': contest_id, 'contest_title': contest['title'], 'source': source,
            'source_manifest_sha256': snapshot, 'source_manifest_path': str(manifest_path),
            'native_source_pages': mapped_result['native_source_pages'],
            'problem_PDFs_staged': len(records),
            'PDFs_missing_globally_before_stage': sum(not manifest['problems'][r['problemId']]
                ['materials']['editorial'].get('pdf') for r in members),
            'regions_compared': sum(r['regions_checked'] for r in records), 'records': records,
            'completed_native_ownership_comparisons': len(records) if compare_reviewed else 0,
            'statement_aliases_source_bound_without_translation': True,
            'model_calls': 0, 'network_requests': 0, 'global_install_performed': False,
            'elapsed_seconds': time.monotonic()-started, 'stage_events': cache.events}
        save(output/'report.json', report)
        return report


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--corpus', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--manifest', type=Path)
    parser.add_argument('--contest', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compare-reviewed', action='store_true')
    args = parser.parse_args()
    result = stage(args.corpus, args.output, args.contest, args.manifest,
                   compare_reviewed=args.compare_reviewed)
    print({k: v for k, v in result.items() if k not in ('records', 'stage_events')}, flush=True)


if __name__ == '__main__':
    main()
