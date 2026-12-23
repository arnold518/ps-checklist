"""Check reviewed native heading anchors independently of PDF page equivalence."""
import hashlib
import json
import math
import re

import fitz

METHOD = 'native-heading-anchors-v1'
HEX = re.compile(r'[0-9a-f]{64}')


def validate_order_review(review, contest, path):
    """Recheck a complete coverage review's physical page ranges and headings."""
    order = review['order_review']
    ids = {member['problemId'] for member in contest['problems']}
    if (set(review['covered_problem_ids']) != ids or review.get('additional_problem_ids')
            or not isinstance(order, dict)
            or set(order) != {'method', 'packet_pages', 'members', 'review_notes'}
            or order['method'] != METHOD or type(order['packet_pages']) is not int
            or order['packet_pages'] < 1 or not isinstance(order['members'], list)
            or len(order['members']) != len(ids)
            or not isinstance(order['review_notes'], str) or not order['review_notes'].strip()):
        raise ValueError('Native heading order requires a complete, exactly scoped coverage review.')
    seen, last = set(), 0
    try:
        document = fitz.open(path)
    except (RuntimeError, ValueError) as error:
        raise ValueError('Native heading order requires a readable PDF.') from error
    with document:
        if not document.is_pdf or document.needs_pass or len(document) != order['packet_pages']:
            raise ValueError('Native heading order PDF type or page count changed.')
        for member in order['members']:
            if (not isinstance(member, dict)
                    or set(member) != {'problem_id', 'pdf_sha256', 'source', 'pages', 'heading'}):
                raise ValueError('Invalid native heading order member.')
            pid, pages, heading = member['problem_id'], member['pages'], member['heading']
            source = member['source']
            if (not isinstance(pid, str) or pid not in ids or pid in seen
                    or not isinstance(member['pdf_sha256'], str) or not HEX.fullmatch(member['pdf_sha256'])
                    or not isinstance(source, dict) or not isinstance(source.get('url'), str)
                    or not source['url'].startswith(('https://', 'http://'))
                    or not isinstance(source.get('source_sha256'), str)
                    or not HEX.fullmatch(source['source_sha256'])
                    or not isinstance(pages, list) or len(pages) != 2
                    or any(type(p) is not int for p in pages)
                    or pages[0] != last + 1 or not pages[0] <= pages[1] <= len(document)
                    or not isinstance(heading, dict) or set(heading) != {'page', 'box', 'text'}
                    or type(heading['page']) is not int or heading['page'] != pages[0]
                    or not isinstance(heading['text'], str) or not heading['text'].strip()):
                raise ValueError('Native heading order has invalid membership, provenance or page ranges.')
            box = heading['box']
            if (not isinstance(box, list) or len(box) != 4
                    or any(type(x) not in (int, float) or not math.isfinite(x) for x in box)
                    or box[0] >= box[2] or box[1] >= box[3]):
                raise ValueError('Native heading order has an invalid anchor rectangle.')
            page, bounds = document[pages[0] - 1], fitz.Rect(box)
            if page.rotation or not page.rect.contains(bounds):
                raise ValueError('Native heading order requires unrotated, in-page anchors.')
            if page.get_text('text', clip=bounds) != heading['text']:
                raise ValueError('Native heading order anchor text changed.')
            # A clipped letter can look like a valid shorter heading. Require
            # every intersecting visible native glyph to be retained in full.
            expanded = bounds + (-.02, -.02, .02, .02)
            visible = 0
            for block in page.get_text('rawdict')['blocks']:
                for line in block.get('lines', []):
                    for span in line['spans']:
                        for char in span['chars']:
                            glyph = fitz.Rect(char['bbox'])
                            if not char['c'].isspace() and bounds.intersects(glyph):
                                if not expanded.contains(glyph):
                                    raise ValueError('Native heading order anchor clips a source glyph.')
                                visible += 1
            if not visible:
                raise ValueError('Native heading order anchor has no complete visible source glyphs.')
            seen.add(pid)
            last = pages[1]
        if seen != ids or last != len(document):
            raise ValueError('Native heading order must partition every source page exactly once.')


def packet_order(review, members, problems, role, digest):
    """Use already checked native anchors only with unchanged member bindings."""
    raw = {key: value for key, value in review.items() if key != 'review_id'}
    identity = hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    order = review.get('order_review') or {}
    ids = [member['problemId'] for member in members]
    native = order.get('members', [])
    ranges = {member['problem_id']: member for member in native}
    if (review.get('review_id') != identity or review.get('role') != role
            or review.get('source_sha256') != digest or order.get('method') != METHOD
            or set(ids) != set(ranges) or len(native) != len(ids)
            or set(review['covered_problem_ids']) != set(ids) or review.get('additional_problem_ids')):
        raise ValueError('Native heading order differs from the selected source or complete contest.')
    for pid in ids:
        pdf = problems[pid]['materials'][role]['pdf']
        member = ranges[pid]
        if not pdf or (pdf['sha256'], pdf.get('source')) != (member['pdf_sha256'], member['source']):
            raise ValueError('Native heading order member PDF or source binding changed.')
    positions = [{'problem_id': pid, 'source_start': [ranges[pid]['heading']['page'],
                  ranges[pid]['heading']['box'][1]]} for pid in ids]
    return {'status': 'verified' if ids == list(ranges) else 'different', 'source_sha256': digest,
            'method': METHOD, 'members': positions, 'review_id': review['review_id']}
