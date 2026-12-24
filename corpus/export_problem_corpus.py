"""Export the published ICPC and Olympiad corpus into a local workspace."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import zlib
from uuid import UUID
from urllib.parse import quote, urljoin, urlsplit
from zipfile import ZipFile

import fitz
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from storage.app import StorageApp, read_environment  # noqa: E402
from storage.archive import LOCAL_ROOT, MAX_FILE  # noqa: E402
from corpus.sources.codeforces_corpus_editorials import validate_review as validate_cf_editorial  # noqa: E402
from corpus.sources.usaco_corpus_sources import validate_binding as validate_usaco_binding  # noqa: E402
from corpus.sources.tjsct_corpus_statements import validate_review as validate_tjsct_statement  # noqa: E402
from corpus.sources.bzoj_corpus_statements import validate_review as validate_bzoj_statement  # noqa: E402
from corpus.sources.classic_bzoj_corpus_statements import validate_review as validate_classic_bzoj_statement  # noqa: E402
from corpus.sources.qoj_corpus_statements import validate_review as validate_qoj_statement  # noqa: E402
from corpus.sources.published_corpus_pdfs import (  # noqa: E402
    DEFAULT_BINDINGS as DEFAULT_PUBLISHED_PDFS, bindings as published_pdf_bindings,
    validate_review as validate_published_pdf,
    materialize_pdf as materialize_published_pdf,
)
from corpus.sources.repository_corpus_editorials import (  # noqa: E402
    DEFAULT_BINDINGS as DEFAULT_REPOSITORY_EDITORIALS, validate_review as validate_repository_editorial,
)
from corpus.sources.editorial_corpus_versions import (  # noqa: E402
    DEFAULT_BINDINGS as DEFAULT_EDITORIAL_VERSIONS, bindings as editorial_version_bindings,
    reconcile as reconcile_editorial_versions, matches_previous as matches_previous_editorial,
)
from corpus.problem_corpus_content import NO_STATEMENT, content_issues  # noqa: E402
from corpus.packet_corpus_equivalence import (  # noqa: E402
    DEFAULT_REVIEWS as DEFAULT_PACKET_REVIEWS, load_reviews as load_packet_reviews,
    packet_order as equivalent_packet_order, validate_binding as validate_packet_binding,
    check_navigation_locator, selected_page_navigation, page_navigation, LINK_APPEARANCE, PRESENTATION_NAVIGATION,
)

from corpus.sources.native_corpus_order import (  # noqa: E402
    validate_order_review, packet_order as native_packet_order,
)
from corpus.sources.native_corpus_resources import (  # noqa: E402
    DEFAULT_REQUIREMENTS as DEFAULT_NATIVE_RESOURCES, load_requirements as load_native_resource_requirements,
    validate as validate_native_resources,
)

FAMILIES = ('ICPC', 'Olympiad')
ROLES = ('statement', 'editorial')
DEFAULT_OUTPUT = ROOT / 'storage/output/problem-corpus'
DEFAULT_SELECTIONS = ROOT / 'raw/audit/problem-corpus-sources.json'
DEFAULT_COVERAGE_REVIEWS = ROOT / 'raw/audit/problem-corpus-coverage.json'
DEFAULT_TRANSCRIPTIONS = ROOT / 'raw/audit/problem-corpus-transcriptions'
CONVERTED = 'tex_pdf'           # Markdown made by corpus/convert_corpus_pdfs.py without a reviewer
ASSET_PATH = re.compile(r'\.\./assets/[0-9a-f]{64}\.[a-zA-Z0-9]+')
PACKET_COPY_VERSION = 3
NAVIGATION_COPY_VERSION = 1
VISUAL_SCAN_VERSION = 2


def straight_alpha_png(pixels, mask):
    """Encode native RGB/gray samples with a separate, unassociated alpha mask."""
    color_channels = pixels.n - bool(pixels.alpha)
    if (mask.alpha or color_channels not in (1, 3) or mask.n != 1
            or (pixels.width, pixels.height) != (mask.width, mask.height)):
        raise ValueError('Straight-alpha figures need matching native RGB/gray pixels and a gray mask.')
    source, alpha = pixels.samples, mask.samples
    # MuPDF can return decoded matte-backed colors with an opaque alpha channel.
    # Those color samples are already unassociated. Discard only that redundant
    # channel; a nonopaque channel would require a different composition policy.
    if pixels.alpha and any(source[y * pixels.stride + pixels.n - 1:
                                   y * pixels.stride + pixels.width * pixels.n:pixels.n]
                            != b'\xff' * pixels.width for y in range(pixels.height)):
        raise ValueError('Straight-alpha figures cannot replace a nonopaque native alpha channel.')
    rows = []
    channels = color_channels + 1
    for y in range(pixels.height):
        row = bytearray(pixels.width * channels)
        for channel in range(color_channels):
            row[channel::channels] = source[y * pixels.stride + channel:
                y * pixels.stride + pixels.width * pixels.n:pixels.n]
        row[color_channels::channels] = alpha[y * mask.stride:y * mask.stride + mask.width]
        rows.append(b'\0' + row)

    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))

    header = struct.pack('>IIBBBBB', pixels.width, pixels.height, 8, 6 if color_channels == 3 else 4, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(b''.join(rows))) + chunk(b'IEND', b''))


def document_has_type3(document):
    return any(font[2] == 'Type3' for page in document for font in page.get_fonts(full=True))


@lru_cache(maxsize=None)
def needs_copy_refresh(path):
    # These paths identify immutable archive objects or derived objects by hash.
    with fitz.open(path) as document:
        return document_has_type3(document) or any(
            document.xref_get_key(document.page_xref(index), 'Group')[0] != 'null'
            for index in range(len(document)))


def copy_page_group(destination, target_xref, source, number, *, as_form=False):
    # insert_pdf and show_pdf_page omit the page transparency group. Its blend
    # color space affects diagram colors, and may contain indirect ICC objects.
    backend = fitz.mupdf
    source_pdf = fitz._as_pdf_document(source)
    original = backend.pdf_lookup_page_obj(source_pdf, number)
    group = backend.pdf_dict_gets(original, 'Group')
    if not group.m_internal:
        return
    destination_pdf = fitz._as_pdf_document(destination)
    copied = backend.pdf_graft_object(destination_pdf, group)
    if as_form:
        # A page group is always isolated. A Form group defaults to nonisolated.
        backend.pdf_dict_put_bool(copied, fitz.PDF_NAME('I'), 1)
    target = backend.pdf_new_indirect(destination_pdf, target_xref, 0)
    backend.pdf_dict_puts(target, 'Group', copied)


def insert_pdf_pages(destination, source, *, from_page=0, to_page=None, links=True):
    if to_page is None:
        to_page = len(source) - 1
    offset = len(destination)
    destination.insert_pdf(source, from_page=from_page, to_page=to_page, links=links)
    for index, number in enumerate(range(from_page, to_page + 1)):
        copy_page_group(destination, destination.page_xref(offset + index), source, number)


def copied_pdf_bytes(document):
    # Renumbering xrefs can lose Type3 glyphs in older source PDFs, despite
    # unchanged extracted text. Retain those xrefs while removing unused objects.
    garbage = 1 if document_has_type3(document) else 4
    return document.tobytes(garbage=garbage, deflate=True, no_new_id=True)


def insert_navigation(document, navigation, *, offset=0):
    for index, links in enumerate(navigation):
        page = document[offset + index]
        for link in links:
            target = link['target']
            copied = {'from': fitz.Rect(link['box'])}
            if target['type'] == 'uri':
                copied.update(kind=fitz.LINK_URI, uri=target['uri'])
            else:
                copied.update(kind=fitz.LINK_GOTO, page=target['page'] + offset,
                              to=fitz.Point(target['point']), zoom=target['zoom'])
            page.insert_link(copied)
        page = document.reload_page(page)
        created = page.get_links()
        if len(created) != len(links):
            raise ValueError('Copied PDF navigation has an unexpected annotation count.')
        for link, copied in zip(links, created, strict=True):
            # insert_link adds /BS /W 0. It must not override a native /Border.
            for key in LINK_APPEARANCE:
                document.xref_set_key(copied['xref'], key, link['appearance'].get(key, 'null'))


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=4) + '\n'


def write_file(path, content, *, keep=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            if keep:
                try:
                    os.link(temporary, path)
                except FileExistsError:
                    return
            else:
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def catalog_records(payload, contest_ids):
    if 'data' in payload:
        if payload.get('ok') is not True:
            raise ValueError('The catalog response reports an error.')
        payload = payload['data']
    contests = {}
    memberships = defaultdict(list)
    for contest in payload['contests']:
        if (contest.get('category') or [None])[0] not in FAMILIES:
            continue
        contest_id = str(UUID(contest['id']))
        if contest_ids and contest_id not in contest_ids:
            continue
        if contest_id in contests or not contest.get('problems'):
            raise ValueError(f'Invalid or empty contest lineup {contest_id}.')
        contests[contest_id] = contest
        for item in contest['problems']:
            problem_id = str(UUID(item['problemId']))
            memberships[problem_id].append({
                'contest_id': contest_id, 'index': item.get('index'),
                'group_id': item.get('groupId'),
            })
    if not contests or contest_ids - contests.keys():
        raise ValueError('The requested contests must exist under ICPC or Olympiad.')
    problems = {item['id']: item for item in payload['problems'] if item['id'] in memberships}
    if problems.keys() != memberships.keys():
        raise ValueError('A contest membership is missing its catalog problem.')
    return contests, problems, memberships


def material_sources(contests):
    problems = defaultdict(list)
    shared = defaultdict(list)
    for contest_id, contest in contests.items():
        members = {item['problemId'] for item in contest['problems']}
        for material in contest.get('problemMaterials') or []:
            if material['role'] in ROLES:
                if material['problemId'] not in members:
                    raise ValueError(f'Material refers outside contest {contest_id}.')
                problems[material['problemId'], material['role']].append({
                    **material, 'contest_id': contest_id, 'scope': 'problem',
                })
        for group in (contest, *(contest.get('groups') or [])):
            group_id = None if group is contest else group['id']
            for material in group.get('materials') or []:
                if material['role'] in ROLES:
                    shared[contest_id, group_id, material['role']].append({
                        **material, 'contest_id': contest_id,
                        'scope': 'contest' if group_id is None else 'group',
                    })
    return problems, shared


def load_coverage_reviews(path, contests, source_groups, archives, output, archive):
    if not path.is_file():
        return {}
    document = read_json(path)
    if document.get('schema_version') != 1 or not isinstance(document.get('sources'), list):
        raise ValueError('Invalid source coverage review document.')
    result = {}
    for review in document['sources']:
        cid, role, url = review['contest_id'], review['role'], review['url']
        if cid not in contests:
            continue
        key = cid, role, url
        members = {item['problemId'] for item in contests[cid]['problems']}
        covered = review['covered_problem_ids']
        additional = review.get('additional_problem_ids', [])
        fingerprint = review['source_sha256']
        if (role not in ROLES or key in result or not isinstance(covered, list)
                or not covered or len(covered) != len(set(covered)) or not set(covered) <= members
                or not isinstance(additional, list) or any(not isinstance(pid, str) for pid in additional)
                or len(additional) != len(set(additional)) or set(additional) & members
                or not re.fullmatch('[0-9a-f]{64}', fingerprint) or not review.get('finding', '').strip()):
            raise ValueError(f'Invalid source coverage review for {cid} {role}.')
        if any(str(UUID(pid)) != pid for pid in additional):
            raise ValueError(f'Invalid additional problem UUID in coverage review for {cid} {role}.')
        matches = [source for group in source_groups for items in group.values() for source in items
                   if (source['contest_id'], source['role'], source['url']) == key]
        if len(matches) != 1:
            raise ValueError(f'A coverage review must resolve uniquely in its contest: {url}.')
        metadata = archives.get(matches[0].get('archiveId'))
        if metadata:
            if metadata['sha256'] != fingerprint:
                raise ValueError(f'The reviewed coverage archive changed for {url}.')
            evidence = archive / fingerprint
        else:
            relative = Path(review.get('evidence_path', ''))
            evidence = (output / relative).resolve()
            if relative.is_absolute() or not evidence.is_relative_to((output / 'inputs').resolve()):
                raise ValueError(f'Coverage evidence must be saved under corpus inputs: {url}.')
        if not evidence.is_file() or hashlib.sha256(evidence.read_bytes()).hexdigest() != fingerprint:
            raise ValueError(f'The reviewed coverage evidence changed or is unavailable: {url}.')
        if 'order_review' in review:
            validate_order_review(review, contests[cid], evidence)
        if any(other['contest_id'] == cid and other['role'] == role
               and other['source_sha256'] == fingerprint
               and (set(other['covered_problem_ids']) != set(covered)
                    or set(other.get('additional_problem_ids', [])) != set(additional)) for other in result.values()):
            raise ValueError('Identical source bytes have conflicting coverage reviews.')
        if any(other['contest_id'] == cid and other['role'] == role
               and other['source_sha256'] == fingerprint
               and other.get('order_review') != review.get('order_review') for other in result.values()):
            raise ValueError('Identical source bytes have conflicting native heading order reviews.')
        review_id = hashlib.sha256(json.dumps(review, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        result[key] = {**review, 'review_id': review_id}
    return result


def coverage_review(source, role, reviews, archives):
    exact = reviews.get((source['contest_id'], role, source['url']))
    if exact:
        return exact
    fingerprint = archives.get(source.get('archiveId'), {}).get('sha256')
    aliases = [review for (cid, source_role, _), review in reviews.items()
               if (cid, source_role) == (source['contest_id'], role)
               and fingerprint and review['source_sha256'] == fingerprint]
    if len({(tuple(sorted(review['covered_problem_ids'])), tuple(sorted(review.get('additional_problem_ids', []))))
            for review in aliases}) > 1:
        raise ValueError('Identical source bytes have conflicting coverage reviews.')
    return next(iter(aliases), None)


def scoped_problem_sources(problem_id, role, direct, shared, reviews, archives):
    excluded = []
    eligible = []
    for sources in (direct, shared):
        selected = []
        for source in sources:
            review = coverage_review(source, role, reviews, archives)
            if review and problem_id not in review['covered_problem_ids']:
                excluded.append({'source': source_info(source, archives), 'review_id': review['review_id'],
                                 'source_sha256': review['source_sha256'], 'finding': review['finding'],
                                 'covered_problem_ids': review['covered_problem_ids']})
            else:
                selected.append(source)
        eligible.append(selected)
    return *eligible, excluded


def original_packet_coverage(members, role, source, order, reviews, archives):
    result = {'source_sha256': order['source_sha256']}
    if review := coverage_review(source, role, reviews, archives):
        covered = set(review['covered_problem_ids'])
        excluded = [item['problemId'] for item in members if item['problemId'] not in covered]
        return {**result, 'status': 'partial' if excluded else 'verified', 'review_id': review['review_id'],
                'covered_problem_ids': review['covered_problem_ids'], 'excluded_problem_ids': excluded,
                **({'additional_problem_ids': review['additional_problem_ids']}
                   if review.get('additional_problem_ids') else {})}
    return {**result, 'status': 'verified' if order['status'] in ('verified', 'different') else 'unverified'}


def fetch_archive_index(app, source_groups):
    archive_ids = sorted({
        str(UUID(material['archiveId'])) for group in source_groups
        for materials in group.values() for material in materials if material.get('archiveId')
    })
    result = {}
    for start in range(0, len(archive_ids), 100):
        chunk = ','.join(archive_ids[start:start + 100])
        rows = app.request(f'/rest/v1/objects?select=id,payload&id=in.({chunk})', schema='archive')
        result.update((item['id'], item['payload']) for item in rows)
    return result


@dataclass(frozen=True)
class Pdf:
    digest: str
    path: Path
    kind: str


class PdfStore:
    def __init__(self, output, archive_root, archive_index):
        self.output = output
        self.archive_root = archive_root
        self.archive_index = archive_index
        self.verified = set()
        self.pdf_checked = set()
        self.pdf_visuals = {}

    def archive(self, material):
        metadata = self.archive_index.get(material.get('archiveId'))
        if not metadata:
            return None
        digest = metadata['sha256']
        if digest != metadata['key'] or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('Invalid content-addressed archive metadata.')
        return metadata, self.archive_root / digest

    def verified_archive(self, material):
        result = self.archive(material)
        if not result:
            return None
        metadata, path = result
        if not path.is_file():
            return None
        if path not in self.verified:
            data = path.read_bytes()
            if len(data) != metadata['size'] or hashlib.sha256(data).hexdigest() != metadata['sha256']:
                raise ValueError(f'Archive bytes differ from metadata for {material["archiveId"]}.')
            self.verified.add(path)
        return path

    def archive_pdf(self, material):
        result = self.archive(material)
        if not result or result[0]['contentType'] != 'application/pdf':
            return None
        path = self.verified_archive(material)
        if not path:
            return None
        if path not in self.pdf_checked:
            with fitz.open(path) as document:
                if not document.is_pdf or not document.page_count or document.needs_pass:
                    raise ValueError(f'Invalid or encrypted PDF {material["archiveId"]}.')
            self.pdf_checked.add(path)
        return Pdf(path.name, path, 'archived')

    def object(self, body, kind):
        digest = hashlib.sha256(body).hexdigest()
        path = self.output / 'objects' / (digest + '.pdf')
        if not path.exists():
            write_file(path, body, keep=True)
        return Pdf(digest, path, kind)

    def rendered_document(self, source, locator):
        render = locator.get('document_render')
        if not isinstance(render, dict):
            raise ValueError('A document render needs a pinned conversion review.')
        archived = self.archive(source)
        if (not archived or not self.verified_archive(source)
                or archived[0]['contentType'] not in (
                    'application/msword',
                    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    'application/vnd.oasis.opendocument.text')
                or render.get('source_sha256') != archived[0]['sha256']):
            raise ValueError('A document render must identify its original archived document.')
        relative = render.get('path')
        fingerprint = render.get('sha256')
        if (not isinstance(relative, str) or Path(relative).is_absolute()
                or not isinstance(fingerprint, str) or not re.fullmatch('[0-9a-f]{64}', fingerprint)):
            raise ValueError('A document render needs a relative path and PDF fingerprint.')
        path = (self.output / relative).resolve()
        if not path.is_relative_to((self.output / 'inputs').resolve()):
            raise ValueError('A document render must remain inside the saved corpus inputs.')
        converter = render.get('converter', {})
        notes = render.get('review_notes')
        if (not isinstance(converter, dict)
                or any(not isinstance(converter.get(key), str) or not converter[key].strip()
                       for key in ('name', 'version', 'filter'))
                or not isinstance(notes, list) or not notes
                or any(not isinstance(note, str) or not note.strip() for note in notes)):
            raise ValueError('A document render needs converter provenance and review notes.')
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != fingerprint:
            raise ValueError('The reviewed document rendering has changed or is unavailable.')
        with fitz.open(path) as document:
            if not document.is_pdf or not len(document) or document.needs_pass:
                raise ValueError('The reviewed document rendering is not a usable PDF.')
        return Pdf(fingerprint, path, 'rendered_document')

    def selected_pdf(self, source, locator, *, original=None, write=True):
        def result(body, kind):
            if write:
                return self.object(body, kind)
            digest = hashlib.sha256(body).hexdigest()
            return Pdf(digest, self.output / 'objects' / (digest + '.pdf'), kind)

        if 'navigation' in locator:
            check_navigation_locator(locator)
        if locator.get('document_render') and locator.get('archive_member'):
            raise ValueError('A document render cannot also select a ZIP member.')
        if locator.get('archive_member'):
            if original is not None:
                raise ValueError('A retained PDF cannot also select an archive member.')
            if any(locator.get(key) for key in ('pages', 'context_pages', 'regions')):
                raise ValueError('Archive members select whole files, not page or region ranges.')
            path = self.verified_archive(source)
            if not path:
                raise ValueError(f'The selected archive for {source["url"]} is unavailable.')
            with ZipFile(path) as archive:
                member = archive.getinfo(locator['archive_member'])
                if member.is_dir() or member.file_size > MAX_FILE:
                    raise ValueError(f'Invalid PDF member {member.filename}.')
                body = archive.read(member)
            with fitz.open(stream=body) as document:
                if not document.is_pdf or not document.page_count or document.needs_pass:
                    raise ValueError(f'The selected ZIP member {member.filename} is not a usable PDF.')
            return result(body, 'archive_member')
        if original is not None and locator.get('document_render'):
            raise ValueError('A retained PDF cannot also select a document render.')
        pdf = original or (self.rendered_document(source, locator) if locator.get('document_render')
               else self.archive_pdf(source))
        if not pdf:
            return None
        if locator.get('regions'):
            if locator.get('pages') or locator.get('context_pages'):
                raise ValueError('Region selections cannot also specify page ranges.')
            with fitz.open(pdf.path) as full, fitz.open() as excerpt:
                regions = checked_regions(full, locator['regions'])
                for number, box in regions:
                    original = full[number - 1]
                    if any(box.intersects(annotation.rect) for annotation in original.annots() or []):
                        raise ValueError('A selected PDF region has annotations requiring review.')
                    if any(box.intersects(widget.rect) for widget in original.widgets() or []):
                        raise ValueError('A selected PDF region has form fields requiring review.')
                    page = excerpt.new_page(width=box.width, height=box.height)
                    source_form = page.show_pdf_page(page.rect, full, number - 1, clip=box)
                    copy_page_group(excerpt, source_form, full, number - 1, as_form=True)
                    # MuPDF's float matrix can shift clipped source marks by a
                    # few ten-thousandths of a point. Align using the Form's
                    # serialized PDF coordinates, retaining an exact unit scale.
                    forms = [xref for xref, _, parent, _ in page.get_xobjects() if parent == 0]
                    if len(forms) != 1:
                        raise ValueError('The clipped PDF page does not have one source Form.')
                    coordinates = re.findall(r'-?(?:\d+\.?\d*|\.\d+)', excerpt.xref_get_key(forms[0], 'BBox')[1])
                    left, bottom = map(Decimal, coordinates[:2])
                    excerpt.xref_set_key(forms[0], 'Matrix', f'[1 0 0 1 {-left} {-bottom}]')
                for index, (number, box) in enumerate(regions):
                    for link in full[number - 1].get_links():
                        visible = fitz.Rect(link['from']) & box
                        if visible.is_empty:
                            continue
                        target = {'kind': fitz.LINK_URI, 'from': fitz.Rect(
                            visible.x0 - box.x0, visible.y0 - box.y0,
                            visible.x1 - box.x0, visible.y1 - box.y0)}
                        if link['kind'] == fitz.LINK_URI:
                            target['uri'] = link['uri']
                        elif link['kind'] == fitz.LINK_GOTO and link.get('page', -1) >= 0:
                            target['uri'] = source['url'].split('#', 1)[0] + '#page=' + str(link['page'] + 1)
                        elif link['kind'] == fitz.LINK_NAMED and link.get('nameddest'):
                            target['uri'] = source['url'].split('#', 1)[0] + '#nameddest=' + quote(link['nameddest'], safe='')
                        else:
                            raise ValueError('A selected PDF region has an unsupported link requiring review.')
                        excerpt[index].insert_link(target)
                return result(copied_pdf_bytes(excerpt), 'excerpt')
        if not locator.get('pages'):
            return pdf
        with fitz.open(pdf.path) as full, fitz.open() as excerpt:
            navigation = selected_page_navigation(full, locator)[1] if 'navigation' in locator else None
            previous = 0
            for first, last in [*locator.get('context_pages', []), locator['pages']]:
                if not previous < first <= last <= full.page_count:
                    raise ValueError(f'Invalid or overlapping page range {first}–{last} for {source["url"]}.')
                insert_pdf_pages(excerpt, full, from_page=first - 1, to_page=last - 1,
                                 links=navigation is None)
                previous = last
            if navigation is not None:
                # Named destination trees are document-local and insert_pdf
                # drops them. Recreate resolved destinations after all pages
                # exist, including targets in a separate context range.
                if locator['navigation'] == PRESENTATION_NAVIGATION:
                    from corpus.presentation_corpus_navigation import insert_navigation as insert_presentation_navigation, copy_presentation_state
                    insert_presentation_navigation(excerpt, navigation)
                    physical, _ = selected_page_navigation(full, locator)
                    for index, number in enumerate(physical):
                        copy_presentation_state(excerpt, full[number], index)
                else:
                    insert_navigation(excerpt, navigation)
            return result(copied_pdf_bytes(excerpt), 'excerpt')

    def combine(self, entries, *, navigation_members=()):
        with fitz.open() as result:
            for index, pdf in enumerate(entries):
                with fitz.open(pdf.path) as document:
                    offset = len(result)
                    preserve = index in navigation_members
                    insert_pdf_pages(result, document, links=not preserve)
                    from corpus.sources.native_scrabble_data import copy_required_data
                    copy_required_data(result, document)
                    if preserve:
                        policy = navigation_members.get(index) if isinstance(navigation_members, dict) else None
                        navigation = [page_navigation(page, appearance=True, policy=policy) for page in document]
                        if policy == PRESENTATION_NAVIGATION:
                            from corpus.presentation_corpus_navigation import insert_navigation as insert_presentation_navigation, copy_presentation_state
                            insert_presentation_navigation(result, navigation, offset=offset)
                            for number, page in enumerate(document):
                                copy_presentation_state(result, page, offset + number)
                        else:
                            insert_navigation(result, navigation, offset=offset)
            return self.object(copied_pdf_bytes(result), 'compiled')

    def slot(self, scope, identifier, role, pdf):
        path = self.output / 'pdf' / scope / identifier / f'{role}.pdf'
        path.parent.mkdir(parents=True, exist_ok=True)
        target = os.path.relpath(pdf.path, path.parent)
        if not path.is_symlink() and path.exists():
            raise ValueError(f'PDF slot contains a regular file {path}.')
        if not path.is_symlink() or os.readlink(path) != target:
            with tempfile.TemporaryDirectory(dir=path.parent) as directory:
                pending = Path(directory) / 'link.pdf'
                pending.symlink_to(target)
                os.replace(pending, path)
        result = {'kind': pdf.kind, 'sha256': pdf.digest, 'path': str(path.relative_to(self.output))}
        if pdf.kind == 'compiled':
            result['copy_version'] = PACKET_COPY_VERSION
        return result

    def clear_slot(self, scope, identifier, role, expected):
        path = self.output / 'pdf' / scope / identifier / f'{role}.pdf'
        if not path.is_symlink() and not path.exists():
            return
        if not path.is_symlink() or path.resolve() != expected.path.resolve():
            raise ValueError(f'Refusing to retract an unexpected PDF slot: {path}.')
        path.unlink()

    def visual_pages(self, pdf, locator):
        if pdf.digest not in self.pdf_visuals:
            pages = []
            with fitz.open(pdf.path) as document:
                for page in document:
                    graphics = page.get_bboxlog()
                    raster = [[round(point, 2) for point in (fitz.Rect(bbox) & page.rect)]
                              for kind, bbox in graphics if kind in ('fill-image', 'fill-imgmask')
                              and fitz.Rect(bbox).intersects(page.rect)]
                    vector = sum(kind in ('fill-path', 'stroke-path', 'fill-shade')
                                 and fitz.Rect(bbox).intersects(page.rect) for kind, bbox in graphics)
                    if raster or vector:
                        pages.append({'page': page.number + 1, 'raster_boxes': raster, 'vector_marks': vector})
            self.pdf_visuals[pdf.digest] = pages
        result = []
        for page in self.pdf_visuals[pdf.digest]:
            record = {**page, 'source_page': physical_page(locator, page['page'])}
            if locator.get('regions'):
                box = locator['regions'][page['page'] - 1]['box']
                record['source_box'] = box
                record['source_raster_boxes'] = [[x0 + box[0], y0 + box[1], x1 + box[0], y1 + box[1]]
                                                for x0, y0, x1, y1 in page['raster_boxes']]
            result.append(record)
        return result

    def figure(self, pdf, source, locator, selection, *, write=True, assets=None):
        source_page = physical_page(locator, selection['page'])
        material = {'archiveId': source.get('archive_id')}
        original = self.archive_pdf(material)
        if source.get('publication_original') is not None:
            from corpus.sources.native_pdf_figures import original_publication
            fingerprint, path = original_publication(self.output, source)
            if original and original.digest != fingerprint:
                raise ValueError('Archived and published figure originals disagree.')
            original = Pdf(fingerprint, path, 'published_pdf')
        number = source_page if original else selection['page']
        box = fitz.Rect(selection['box'])
        if locator.get('regions') and not fitz.Rect(locator['regions'][selection['page'] - 1]['box']).contains(box):
            raise ValueError('A selected figure extends outside its problem region.')
        xref = selection.get('xref')
        image_copy_version = selection.get('image_copy_version')
        vector_copy_version = selection.get('vector_copy_version')
        if image_copy_version is not None and (type(image_copy_version) is not int or image_copy_version != 2):
            raise ValueError('Unsupported embedded-image copy version.')
        if image_copy_version is not None and xref is None:
            raise ValueError('An embedded-image copy version requires a native image xref.')
        if vector_copy_version is not None and (type(vector_copy_version) is not int
                or vector_copy_version != 1 or xref is not None or image_copy_version is not None):
            raise ValueError('Native vector copying requires version1 and a page-region figure without an image xref.')
        with fitz.open((original or pdf).path) as document:
            if not 1 <= number <= document.page_count:
                raise ValueError(f'Figure page {number} is outside {source["url"]}.')
            page = document[number - 1]
            # Embedded images may cross a page edge. Keep the native image
            # instead of capturing overlaid page controls in a screenshot.
            # Exact native bounds/xrefs are matched below; hidden images and
            # out-of-page screenshots remain unsupported.
            if (box.is_empty or not all(math.isfinite(value) for value in box)
                    or (not page.rect.contains(box)
                        and (xref is None or not page.rect.intersects(box)))):
                raise ValueError(f'Figure bounds are outside page {number} in {source["url"]}.')
            if xref is None:
                if vector_copy_version is not None:
                    from corpus.sources.native_pdf_figures import vector_svg
                    image, extension = vector_svg(document, number, box), 'svg'
                else:
                    image = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=box).tobytes('png')
                    extension = 'png'
            else:
                matches = [item for item in page.get_image_info(xrefs=True)
                           if item['xref'] == xref and all(abs(a - b) < 0.1 for a, b in zip(item['bbox'], box))]
                if len(matches) != 1:
                    raise ValueError(f'Embedded image {xref} does not match the reviewed bounds.')
                embedded = document.extract_image(xref)
                image, extension = embedded['image'], embedded['ext']
                if embedded.get('smask'):
                    # A PDF can store alpha in a separate soft-mask object.
                    # Keep that alpha at the original image resolution.
                    pixels = fitz.Pixmap(document, xref)
                    mask = fitz.Pixmap(document, embedded['smask'])
                    image = (straight_alpha_png(pixels, mask) if image_copy_version == 2
                             else fitz.Pixmap(pixels, mask).tobytes('png'))
                    extension = 'png'
                if not re.fullmatch('[a-z0-9]+', extension):
                    raise ValueError(f'Unexpected embedded image format {extension}.')
        digest = hashlib.sha256(image).hexdigest()
        name = f'{digest}.{extension}'
        destination = (assets or self.output / 'assets') / name
        if write and not destination.exists():
            write_file(destination, image, keep=True)
        return {
            'kind': 'pdf_figure', 'path': f'../assets/{name}', 'sha256': digest,
            'source_url': source['url'], 'source_sha256': source['source_sha256'],
            'locator': {'page': source_page,
                        'box': selection['box'], 'archive_member': locator.get('archive_member'),
                        'xref': xref},
            'alt': selection['alt'],
            **({'image_copy_version': image_copy_version} if image_copy_version is not None else {}),
            **({'vector_copy_version': vector_copy_version} if vector_copy_version is not None else {}),
        }


def checked_regions(document, regions):
    result = []
    ordering = []
    for region in regions:
        number, points = region['page'], region['box']
        column = region.get('column', 1)
        if type(column) is not int or column < 0 or (column == 0 and not region.get('context')):
            raise ValueError('A PDF column must be positive; column zero is reserved for preceding context.')
        if (type(number) is not int or not 1 <= number <= document.page_count
                or not isinstance(points, list) or len(points) != 4
                or any(not isinstance(point, (int, float)) or not math.isfinite(point) for point in points)):
            raise ValueError('A PDF region needs a physical page and four finite bounds.')
        box = fitz.Rect(points)
        page = document[number - 1]
        if (page.rotation or box.is_empty or box.width < 1 or box.height < 1
                or not page.rect.contains(box)):
            raise ValueError('A PDF region is outside its unrotated source page.')
        if result:
            previous, prior_box = result[-1]
            prior_column, prior_context = ordering[-1]
            if (number < previous or (number == previous and (
                    column < prior_column
                    or ((column == prior_column or region.get('context') or prior_context)
                        and box.y0 < prior_box.y1)))):
                raise ValueError('PDF regions must retain source order without overlap.')
        for (previous, prior_box), (prior_column, prior_context) in zip(result, ordering):
            if number != previous:
                continue
            if (box.intersects(prior_box)
                    or (column != prior_column and not region.get('context') and not prior_context
                        and box.x0 < prior_box.x1)):
                raise ValueError('PDF regions must retain source order without overlap.')
        result.append((number, box))
        ordering.append((column, bool(region.get('context'))))
    if not result:
        raise ValueError('A PDF region selection cannot be empty.')
    return result


def physical_page(locator, number):
    if number < 1:
        raise ValueError('Physical page lookup must be positive.')
    if locator.get('regions'):
        if number > len(locator['regions']):
            raise ValueError('Page lies outside the selected source regions.')
        return locator['regions'][number - 1]['page']
    if not locator.get('pages'):
        return number
    for first, last in [*locator.get('context_pages', []), locator['pages']]:
        if number <= last - first + 1:
            return first + number - 1
        number -= last - first + 1
    raise ValueError('Page lies outside the selected source ranges.')


def source_info(source, archives, locator=None):
    return {
        'url': source['url'], 'language': source.get('language'),
        'material_id': source.get('id'),
        'archive_id': source.get('archiveId'),
        'source_sha256': archives.get(source.get('archiveId'), {}).get('sha256'),
        'method': None, 'scope': source['scope'], 'contest_id': source['contest_id'],
        'locator': locator or None,
    }


def resolve_source(direct, shared, selection, store):
    if selection:
        sources = [source for source in [*direct, *shared]
                   if (source['url'], source['contest_id']) == (selection['url'], selection['contest_id'])]
        if len(sources) != 1:
            raise ValueError(f'A reviewed source must still resolve uniquely in its contest: {selection["url"]}.')
        source = sources[0]
        if selection.get('language') is not None:
            if not isinstance(selection['language'], str) or not re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*', selection['language']):
                raise ValueError('A reviewed source language must be a language tag.')
            source = {**source, 'language': selection['language']}
        current = store.archive(source)
        if not current or current[0]['sha256'] != selection['source_sha256']:
            raise ValueError(f'The reviewed archive bytes changed for {source["url"]}.')
        locator = selection.get('locator', {})
        if source['scope'] != 'problem' and not (locator.get('pages') or locator.get('regions') or locator.get('archive_member')):
            raise ValueError('A shared PDF selection needs physical pages, regions, or a ZIP member.')
        pdf = store.selected_pdf(source, locator)
        if not pdf:
            raise ValueError(f'The reviewed PDF is unavailable: {source["url"]}.')
        return source, locator, pdf
    for source in direct:
        pdf = store.archive_pdf(source)
        if pdf:
            return source, {}, pdf
    return (direct or [None])[0], {}, None


def extract_text(pdf):
    with fitz.open(pdf.path) as document:
        parts = [page.get_text(sort=True).rstrip() for page in document]
    text = '\n\n'.join(parts).strip('\n')
    if not text.strip():
        return ''
    fence = '`' * max(3, 1 + max((len(run) for run in re.findall(r'`+', text)), default=0))
    return f'{fence}text\n{text}\n{fence}\n'


def reviewed_html(output, problem, memberships, role, direct, shared, store, *, contests=None, problems=None):
    prefix = output / 'inputs/html' / problem['id'] / role
    receipt = prefix.with_suffix('.json')
    if not receipt.is_file():
        return None
    review = read_json(receipt)
    if review['contest_id'] not in {member['contest_id'] for member in memberships}:
        return None
    matches = [source for source in [*direct, *shared] if
               (source['url'], source['contest_id']) == (review['url'], review['contest_id'])]
    if not matches and review.get('judge') == 'cf' and review.get('judge_binding'):
        matches = [{'url': review['url'], 'contest_id': review['contest_id'], 'scope': 'problem'}]
    if review.get('organizer') == 'usaco' or review.get('organizer_binding'):
        bound = validate_usaco_binding(output, review, problem, role, contests or {}, problems or {})
        if not matches:
            matches = [bound]
    if len(matches) != 1:
        raise ValueError(f'HTML review no longer identifies one catalog source: {receipt}.')
    objects = {}
    for extension in ('html', 'md', 'pdf'):
        body = prefix.with_suffix(f'.{extension}').read_bytes()
        if hashlib.sha256(body).hexdigest() != review[f'{extension}_sha256']:
            raise ValueError(f'Reviewed {extension} bytes changed for {receipt}.')
        objects[extension] = body
    if review.get('judge') == 'cf':
        if role != 'editorial':
            raise ValueError('The Codeforces article adapter only reviews editorials.')
        validate_cf_editorial(output, prefix, review, problem)
    elif matches[0]['scope'] != 'problem':
        raise ValueError('A shared HTML source needs a checked per-problem binding.')
    detail = source_info(matches[0], {}, review['locator'])
    detail.update(language=review['language'], source_sha256=review['html_sha256'], method='html')
    if role == 'editorial':
        detail['editorial_kind'] = review.get('kind') if review.get('judge') == 'cf' else 'official'
    if review.get('source_parts'):
        detail['source_parts'] = review['source_parts']
    if review.get('judge_binding'):
        detail['judge_url'] = review['judge_url']
        detail['judge_binding'] = review['judge_binding']
    if review.get('media'):
        detail['media'] = review['media']
    if review.get('organizer_binding'):
        detail['organizer_binding'] = review['organizer_binding']
    return detail, objects['md'].decode('utf-8'), store.object(objects['pdf'], 'rendered_html'), review['assets'], review.get('issues', [])


def reviewed_judge_original(output, review, html_body):
    """Verify a linked, locally retained PDF behind a judge booklet excerpt."""
    from bs4 import BeautifulSoup

    original = review.get('original_pdf')
    if original is None:
        return None
    if review.get('method') != 'pdf' or not isinstance(original, dict):
        raise ValueError('A judge booklet excerpt needs an original PDF review.')
    relative = original.get('path')
    fingerprint = original.get('sha256')
    if (not isinstance(relative, str) or Path(relative).is_absolute()
            or not isinstance(fingerprint, str) or not re.fullmatch('[0-9a-f]{64}', fingerprint)):
        raise ValueError('A judge booklet original needs a relative path and fingerprint.')
    path = (output / relative).resolve()
    if not path.is_relative_to((output / 'inputs').resolve()):
        raise ValueError('A judge booklet original must remain inside saved inputs.')
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != fingerprint:
        raise ValueError('The retained judge booklet original changed or is unavailable.')
    if hashlib.sha256(html_body).hexdigest() != review['html_sha256']:
        raise ValueError('The judge booklet source page changed.')
    link = original.get('source_link', {})
    soup = BeautifulSoup(html_body, 'lxml')
    matches = [a for a in soup.select(link.get('selector', 'a[href]'))
               if a.name == 'a' and a.get('href')
               and urljoin(review['judge_url'], a['href']) == link.get('url')
               and hashlib.sha256(str(a).encode()).hexdigest() == link.get('element_sha256')]
    linked = urlsplit(link.get('url', ''))
    downloaded = urlsplit(review['url'])
    if (len(matches) != 1 or downloaded.scheme != 'https'
            or linked.scheme not in ('http', 'https')
            or linked._replace(scheme='https') != downloaded):
        raise ValueError('The original PDF is not the fingerprinted judge-page link.')
    locator = review.get('locator', {})
    if not locator.get('pages') or locator.get('regions'):
        raise ValueError('A judge booklet excerpt needs whole-page task ranges.')
    with fitz.open(path) as document:
        if not document.is_pdf or not len(document) or document.needs_pass:
            raise ValueError('The retained judge booklet original is not a usable PDF.')
        previous = 0
        for first, last in [*locator.get('context_pages', []), locator['pages']]:
            if not (type(first) is int and type(last) is int and previous < first <= last <= len(document)):
                raise ValueError('A judge booklet page range is invalid or overlaps.')
            previous = last
    return Pdf(fingerprint, path, 'judge_pdf')


def reviewed_judge_statement(output, problem, memberships, store, *, contests=None, problems=None):
    prefix = output / 'inputs/judge-statements' / problem['id'] / 'statement'
    receipt = prefix.with_suffix('.json')
    if not receipt.is_file():
        return None
    review = read_json(receipt)
    if review['contest_id'] not in {member['contest_id'] for member in memberships}:
        return None
    if review['judge_url'] != problem['link'].get(review.get('judge', 'ojuz')):
        raise ValueError(f'Judge source no longer identifies the catalog problem: {receipt}.')
    method = review['method']
    if method not in ('html', 'markdown', 'pdf'):
        raise ValueError(f'Unsupported judge statement method in {receipt}.')
    parts = {}
    for extension in ('html', 'pdf', *(['md'] if method != 'pdf' else [])):
        parts[extension] = prefix.with_suffix(f'.{extension}').read_bytes()
        if hashlib.sha256(parts[extension]).hexdigest() != review[f'{extension}_sha256']:
            raise ValueError(f'Reviewed judge {extension} bytes changed for {receipt}.')
    if review.get('source_family') == 'usaco-tjsct':
        validate_tjsct_statement(output, prefix, review, problem, contests or {}, problems or {})
    elif review.get('source_family') == 'usaco-bzoj':
        validate_bzoj_statement(output, prefix, review, problem, contests or {}, problems or {})
    elif review.get('source_family') == 'usaco-classic-bzoj':
        validate_classic_bzoj_statement(output, prefix, review, problem, contests or {}, problems or {})
    elif review.get('source_family') in ('qoj-native-html', 'qoj-bound-archive-html'):
        validate_qoj_statement(output, prefix, review, problem, contests or {}, problems or {})
    with fitz.open(stream=parts['pdf']) as pdf:
        if not pdf.is_pdf or not pdf.page_count or pdf.needs_pass:
            raise ValueError(f'Invalid reviewed judge PDF for {receipt}.')
    source = {'scope': 'problem', 'contest_id': review['contest_id'], 'url': review['url']}
    detail = source_info(source, {}, review['locator'])
    detail.update(language=review['language'], judge_url=review['judge_url'],
                  source_page_sha256=review['html_sha256'],
                  source_sha256=review['pdf_sha256'] if method == 'pdf' else review['html_sha256'],
                  method=method if method != 'pdf' else None)
    kind = 'rendered_html' if method != 'pdf' else 'judge_pdf'
    if review.get('source_family') in ('usaco-tjsct', 'usaco-bzoj', 'usaco-classic-bzoj', 'qoj-native-html', 'qoj-bound-archive-html'):
        detail.update(source_family=review['source_family'], source_binding=review['source_binding'])
    original = reviewed_judge_original(output, review, parts['html'])
    if original:
        # Retain the source packet separately from its derived task excerpt.
        store.object(original.path.read_bytes(), 'judge_pdf')
        detail.update(source_sha256=original.digest, original_pdf=review['original_pdf'])
        kind = 'excerpt'
    return detail, parts.get('md', b'').decode('utf-8'), store.object(parts['pdf'], kind), review['assets'], review.get('issues', [])


def reviewed_repository_editorial(output, problem, memberships, store, registry, *, contests=None, problems=None):
    checked = validate_repository_editorial(output, problem, memberships, registry, contests=contests, problems=problems)
    if checked is None:
        return None
    assets = checked['review']['assets']
    verify_assets(output, assets)
    return (checked['source'], checked['markdown'], store.object(checked['pdf'], 'rendered_source'),
            assets, checked['review']['issues'])


def verify_assets(output, assets):
    for asset in assets:
        path = (output / 'problems' / asset['path']).resolve()
        if not path.is_relative_to((output / 'assets').resolve()):
            raise ValueError(f'Asset must be inside the corpus assets directory: {asset["path"]}.')
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != asset['sha256']:
            raise ValueError(f'Asset bytes differ from their recorded hash: {asset["path"]}.')


def reviewed_transcription(root, store, problem_id, role, pdf, source, *, install_assets=False,
                           resource_requirement=None):
    relative = Path('problems') / (problem_id + '.' + role)
    markdown_path = root / (str(relative) + '.md')
    review_path = root / (str(relative) + '.json')
    if not markdown_path.exists() and not review_path.exists():
        return None
    if not markdown_path.is_file() or not review_path.is_file():
        raise ValueError(f'A transcription needs both Markdown and its review: {relative}.')
    review_bytes = review_path.read_bytes()
    review = json.loads(review_bytes)
    body_bytes = markdown_path.read_bytes()
    body = body_bytes.decode('utf-8')
    original = review.get('source', {})
    if (review.get('schema_version') != 1 or review.get('problem_id') != problem_id
            or review.get('role') != role or not pdf or not source
            or pdf.kind not in ('archived', 'excerpt', 'archive_member', 'judge_pdf', 'published_pdf')
            or review.get('pdf_sha256') != pdf.digest
            or any(original.get(key) != source.get(key)
                   for key in ('url', 'contest_id', 'source_sha256', 'locator'))):
        raise ValueError(f'Transcription PDF provenance differs from the selected source: {relative}.')
    if hashlib.sha256(body_bytes).hexdigest() != review.get('markdown_sha256') or not body.strip():
        raise ValueError(f'Transcription Markdown differs from its review: {relative}.')
    with fitz.open(pdf.path) as document:
        count = document.page_count
    status = review.get('status')
    issues = review.get('issues', [])
    if status == 'ready' and (found := content_issues(role, body)):
        raise ValueError(f'Ready transcription is incomplete: {relative}. {" ".join(found)}')
    converter = review.get('converter')
    if converter is not None and (role not in ROLES or 'reviewed_pdf_pages' in review
            or not isinstance(converter, dict) or set(converter) != {'name', 'version'}):
        raise ValueError(f'An automatic conversion must name its converter and claim no review: {relative}.')
    pages = review.get('converted_pdf_pages' if converter else 'reviewed_pdf_pages', [])
    if (status not in ('partial', 'ready') or not isinstance(issues, list)
            or not isinstance(pages, list) or not pages or pages != sorted(set(pages))
            or any(not isinstance(page, int) or not 1 <= page <= count for page in pages)
            or (status == 'ready' and (issues or pages != list(range(1, count + 1))))
            or not isinstance(review.get('language'), str)
            or not re.fullmatch(r'[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*', review['language'])
            or review.get('task_mode') not in (None, 'batch', 'interactive', 'output-only', 'communication')
            or review.get('kind') not in (None, 'official', 'community')
            or not review.get('review_notes', '').strip()):
        raise ValueError(f'Transcription review does not cover the required pages or fields: {relative}.')
    assets = review.get('assets', [])
    if (Counter(ASSET_PATH.findall(body)) != Counter(asset['path'] for asset in assets)
            or re.search(r'!\[[^\]]*\]\(https?://|<img\b[^>]*src=["\x27]https?://', body)):
        raise ValueError(f'Transcription image placements differ from its review: {relative}.')
    locator = source.get('locator') or {}
    for asset in assets:
        if not ASSET_PATH.fullmatch(asset['path']):
            raise ValueError('A transcription image must use a local content-addressed asset path.')
        raw = (markdown_path.parent / asset['path']).resolve()
        if not raw.is_relative_to((root / 'assets').resolve()) or not raw.is_file():
            raise ValueError(f'Transcription image is unavailable: {asset["path"]}.')
        content = raw.read_bytes()
        if hashlib.sha256(content).hexdigest() != asset['sha256']:
            raise ValueError(f'Transcription image bytes differ from its review: {asset["path"]}.')
        location = asset['locator']
        positions = [page for page in pages if physical_page(locator, page) == location['page']
                     and (not locator.get('regions') or fitz.Rect(locator['regions'][page - 1]['box'])
                          .contains(fitz.Rect(location['box'])))]
        if len(positions) != 1:
            raise ValueError(f'Transcription image does not identify one reviewed PDF page: {relative}.')
        expected = store.figure(pdf, source, locator, {'page': positions[0], 'box': location['box'],
            'xref': location.get('xref'), 'alt': asset['alt'],
            'image_copy_version': asset.get('image_copy_version'),
            'vector_copy_version': asset.get('vector_copy_version')}, write=False)
        if expected != asset:
            raise ValueError(f'Transcription image differs from its PDF location: {relative}.')
        destination = store.output / 'assets' / raw.name
        if install_assets and not destination.exists():
            write_file(destination, content, keep=True)
    verify_assets(store.output, assets)
    resources = review.get('resources', [])
    if 'resources' in review or resource_requirement is not None:
        validate_native_resources(store.output, resources, body, pdf_sha256=pdf.digest,
            requirement=resource_requirement if status == 'ready' else None, install=install_assets)
    evidence = {**source, 'method': CONVERTED if converter else 'manual', 'language': review['language'],
                'locator': source.get('locator') or {'pages': [1, count]},
                'transcription_review': {'path': str(relative) + '.json',
                    'sha256': hashlib.sha256(review_bytes).hexdigest(),
                    'markdown_sha256': review['markdown_sha256'], 'pdf_sha256': pdf.digest}}
    return {'source': evidence, 'body': body, 'assets': assets, 'status': status,
            'issues': issues, 'task_mode': review.get('task_mode'), 'kind': review.get('kind'),
            **({'resources': resources} if resources else {})}


def section_transcription(root, store, problem_id, role, pdf, source, *, install_assets=False,
                          resource_requirement=None):
    """Prefer a reviewed transcription; otherwise use an automatic conversion of the same PDF."""
    result = reviewed_transcription(root, store, problem_id, role, pdf, source, install_assets=install_assets,
                                    resource_requirement=resource_requirement)
    if result or resource_requirement is not None:
        return result
    return reviewed_transcription(store.output / 'conversions', store, problem_id, role, pdf, source,
                                  install_assets=install_assets)


def split_problem(text, problem_id):
    prefix, frontmatter, body = text.split('---\n', 2)
    metadata = json.loads(frontmatter)
    if prefix or metadata['problem_id'] != problem_id or not body:
        raise ValueError(f'Invalid frontmatter for problem {problem_id}.')
    title, statement_heading, statement = body.partition('\n## Statement\n')
    statement, editorial_heading, editorial = statement.rpartition('\n## Editorial\n')
    if not statement_heading or not editorial_heading:
        raise ValueError(f'Missing corpus sections for problem {problem_id}.')
    return metadata, title, {'statement': statement, 'editorial': editorial}


def empty_section(metadata, contents, role):
    return metadata[role]['status'] in ('pending', 'missing') and not contents[role].strip()


def body_sha256(body):
    return hashlib.sha256(body.strip('\n').encode('utf-8')).hexdigest()


def make_problem(output, problem, memberships, sections, bodies, reviewed, replacements, *, task_mode=None,
                 reconciliations=None):
    path = output / 'problems' / (problem['id'] + '.md')
    metadata = {
        'schema_version': 1, 'problem_id': problem['id'], 'title': problem['title'],
        'task_mode': task_mode, 'judge_links': {key: value for key, value in problem['link'].items() if value},
        'judge_parts': {'boj': problem['bojParts']} if problem.get('bojParts') else {},
        'contest_memberships': memberships,
        **sections,
    }
    if not path.exists():
        title = ' '.join(problem['title'].splitlines())
        content = f'---\n{json_text(metadata)}---\n\n# {title}\n'
        for role in ROLES:
            body = bodies[role]
            content += f'\n## {role.title()}\n'
            if body:
                content += f'\n{body}'
        write_file(path, content.encode('utf-8'), keep=True)
    original = path.read_text(encoding='utf-8')
    existing, title, current = split_problem(original, problem['id'])
    for role in ROLES:
        if any(key in existing[role] for key in ('retained_versions', 'version_reconciliation')) and role not in (reconciliations or {}):
            raise ValueError(f'Retained editorial versions need their explicit reconciliation: {problem["id"]}.')
    mode_changed = task_mode is not None and existing.get('task_mode') is None
    if task_mode is not None and existing.get('task_mode') not in (None, task_mode):
        raise ValueError(f'The reviewed task mode conflicts with the saved metadata: {path}.')
    if mode_changed:
        existing['task_mode'] = task_mode
    for role in ROLES:
        if (existing[role].get('excluded_sources', []) != sections[role].get('excluded_sources', [])
                or (empty_section(existing, current, role)
                    and existing[role]['status'] != sections[role]['status'])):
            reviewed.add(role)
    if reviewed or mode_changed:
        changed = mode_changed
        for role in reviewed:
            same_native_source = (
                    len(existing[role]['sources']) == len(sections[role]['sources']) == 1
                    and existing[role]['sources'][0]['source_sha256'] == sections[role]['sources'][0]['source_sha256']
                    and existing[role]['sources'][0]['url'] == sections[role]['sources'][0]['url']
                    and ((existing[role]['sources'][0]['method'] in ('pdf_text', 'markdown', 'html')
                          and sections[role]['sources'][0]['method'] in ('markdown', 'html'))
                         or (existing[role]['sources'][0]['method'] in ('pdf_text', 'markdown', 'html', 'manual', CONVERTED)
                             and sections[role]['sources'][0]['method'] in ('manual', CONVERTED)
                             and sections[role]['sources'][0].get('transcription_review'))))
            unchanged_native = same_native_source and (
                current[role].strip('\n') == bodies[role].strip('\n')
                or existing[role].get('generated_sha256') == body_sha256(current[role])
            )
            # A judge page without its statement text gives way to a reviewed
            # transcription of the task PDF, unless somebody edited the section.
            incomplete_page = (
                role == 'statement' and any(source.get('transcription_review') for source in sections[role]['sources'])
                and existing[role].get('generated_sha256') == body_sha256(current[role])
                and NO_STATEMENT in content_issues(role, current[role]))
            reconciled_previous = matches_previous_editorial(
                existing[role], current[role], (reconciliations or {}).get(role))
            if empty_section(existing, current, role) or reconciled_previous or (
                role in replacements and existing[role]['status'] == 'partial'
                and current[role] == replacements[role]
            ) or unchanged_native or incomplete_page:
                sections[role]['generated_sha256'] = body_sha256(bodies[role])
                changed = changed or (current[role].strip('\n') != bodies[role].strip('\n')
                                      or existing[role] != sections[role])
                current[role] = f'\n{bodies[role]}'
                existing[role] = sections[role]
            elif existing[role].get('excluded_sources', []) != sections[role].get('excluded_sources', []):
                # Keep manually edited content and its images, but withdraw a
                # ready claim when its own source is known to cover another task.
                excluded = sections[role].get('excluded_sources', [])
                issue = 'A saved source is known to cover another problem; review this content.'
                if excluded:
                    existing[role]['excluded_sources'] = excluded
                else:
                    existing[role].pop('excluded_sources', None)
                    if issue in existing[role].get('issues', []):
                        existing[role]['issues'] = [item for item in existing[role]['issues'] if item != issue]
                        existing[role]['issues'].append('Source coverage changed; review the preserved content.')
                if any((saved['url'], saved.get('contest_id')) ==
                       (item['source']['url'], item['source']['contest_id'])
                       for saved in existing[role]['sources'] for item in excluded):
                    existing[role]['status'] = 'partial'
                    if issue not in existing[role].get('issues', []):
                        existing[role]['issues'] = [*existing[role].get('issues', []), issue]
                changed = True
        if changed:
            if path.read_text(encoding='utf-8') != original:
                raise ValueError(f'The Markdown file changed during export: {path}.')
            text = f'---\n{json_text(existing)}---\n{title}\n## Statement\n'
            text += f'{current["statement"]}\n## Editorial\n{current["editorial"]}'
            write_file(path, text.encode('utf-8'))
    for role in ROLES:
        section = existing[role]
        assets = section.get('assets', [])
        verify_assets(output, assets)
        if section['status'] == 'ready':
            references = set(ASSET_PATH.findall(current[role]))
            if references != {asset['path'] for asset in assets} or not current[role].strip():
                raise ValueError(f'Ready {role} has missing content or asset provenance in {path}.')
    return {role: existing[role] for role in ROLES}


def unchanged_excerpt_draft(output, old_pdf, new_pdf, section, content):
    if not old_pdf or not new_pdf or old_pdf['kind'] != 'excerpt' or section['status'] != 'partial':
        return False
    digest = old_pdf['sha256']
    if digest == new_pdf.digest or not re.fullmatch('[0-9a-f]{64}', digest):
        return False
    path = output / 'objects' / (digest + '.pdf')
    old = Pdf(digest, path, 'excerpt')
    return (path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest
            and content.strip('\n') == extract_text(old).strip('\n'))


def unchanged_pdf_text(output, archive, old_pdf, section, content):
    if not old_pdf or section['status'] != 'partial' or not re.fullmatch('[0-9a-f]{64}', old_pdf['sha256']):
        return False
    digest = old_pdf['sha256']
    path = archive / digest if old_pdf['kind'] == 'archived' else output / 'objects' / (digest + '.pdf')
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        return False
    expected = extract_text(Pdf(digest, path, old_pdf['kind']))
    expected += ''.join(f'\n![{asset["alt"]}]({asset["path"]})\n' for asset in section.get('assets', []))
    return content.strip('\n') == expected.strip('\n')


def existing_packet(output, previous, contest_id, members, role, individual, *, navigation_members=()):
    previous_contest = previous.get('contests', {}).get(contest_id)
    if not previous_contest or previous_contest['problems'] != members:
        return None
    pdf = previous_contest['materials'][role]['pdf']
    if not pdf or pdf['kind'] != 'compiled':
        return None
    if navigation_members and pdf.get('navigation_copy_version') != NAVIGATION_COPY_VERSION:
        return None
    for member, current in zip(members, individual, strict=True):
        saved = previous['problems'][member['problemId']]['materials'][role]['pdf']
        if not saved or saved['sha256'] != current.digest:
            return None
    if pdf.get('copy_version', 1) < PACKET_COPY_VERSION and any(needs_copy_refresh(item.path) for item in individual):
        return None
    digest = pdf['sha256']
    if not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError(f'Invalid saved packet digest for contest {contest_id}.')
    path = output / 'objects' / (digest + '.pdf')
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        return None
    return Pdf(digest, path, 'compiled')


def original_packet_order(members, problems, role, digest, *, equivalence=None, source_review=None):
    native = (native_packet_order(source_review, members, problems, role, digest)
              if source_review and source_review.get('order_review') else None)
    if equivalence is not None:
        result = equivalent_packet_order(equivalence, members, problems, role, digest)
        if native and result['status'] != native['status']:
            raise ValueError('Independent PDF order reviews disagree.')
        return result
    if native:
        return native
    column_order = False
    for member in members:
        part = problems[member['problemId']]['materials'][role]['pdf']
        locator = ((part or {}).get('source') or {}).get('locator') or {}
        if any('column' in region for region in locator.get('regions', [])):
            column_order = True
            break
    starts = []
    for member in members:
        part = problems[member['problemId']]['materials'][role]['pdf']
        if not part or not part.get('source') or part['source'].get('source_sha256') != digest:
            return {'status': 'unverified', 'source_sha256': digest,
                    'reason': 'Complete member locators in this original PDF are unavailable.'}
        locator = part['source'].get('locator') or {}
        if locator.get('regions'):
            region = next((item for item in locator['regions'] if not item.get('context')), None)
            if region is None:
                return {'status': 'unverified', 'source_sha256': digest,
                        'reason': 'A member has no identified problem region.'}
            position = ([region['page'], region.get('column', 1), region['box'][1]]
                        if column_order else [region['page'], region['box'][1]])
        elif locator.get('pages'):
            position = [locator['pages'][0], 1, 0] if column_order else [locator['pages'][0], 0]
        else:
            return {'status': 'unverified', 'source_sha256': digest,
                    'reason': 'A member has no identified starting page or region.'}
        starts.append({'problem_id': member['problemId'], 'source_start': position})
    positions = [item['source_start'] for item in starts]
    status = 'different' if positions != sorted(positions) else 'verified'
    if status == 'verified' and len({tuple(item) for item in positions}) != len(positions):
        status = 'unverified'
    return {'status': status, 'source_sha256': digest, 'members': starts,
            **({'position_fields': ['page', 'column', 'y']} if column_order else {})}


def export(args, payload, configs):
    contest_ids = {str(UUID(contest_id)) for contest_id in args.contest}
    contests, problems, memberships = catalog_records(payload, contest_ids)
    native_requirements = load_native_resource_requirements(
        getattr(args, 'native_resources', DEFAULT_NATIVE_RESOURCES), problems)
    direct, shared = material_sources(contests)
    archives = read_json(args.archive_index) if args.archive_index else fetch_archive_index(
        StorageApp(configs), (direct, shared),
    )
    selections = read_json(args.selections) if args.selections.is_file() else {}
    published_registry = published_pdf_bindings(getattr(args, 'published_pdfs', DEFAULT_PUBLISHED_PDFS))
    version_registry = editorial_version_bindings(getattr(args, 'editorial_versions', DEFAULT_EDITORIAL_VERSIONS))
    store = PdfStore(args.output, args.archive, archives)
    coverage = load_coverage_reviews(getattr(args, 'coverage_reviews', DEFAULT_COVERAGE_REVIEWS),
                                    contests, (direct, shared), archives, args.output, args.archive)
    packet_reviews = load_packet_reviews(getattr(args, 'packet_reviews', DEFAULT_PACKET_REVIEWS),
                                        contests, shared, archives)
    used_packet_reviews = set()
    manifest_path = args.output / 'manifest.json'
    previous = read_json(manifest_path) if manifest_path.is_file() else {}
    for problem in previous.get('problems', {}).values():
        for material in problem['materials'].values():
            pdf = material['pdf']
            if (pdf and 'visual_pages' in pdf
                    and previous.get('visual_scan_version') == VISUAL_SCAN_VERSION):
                store.pdf_visuals[pdf['sha256']] = [
                    {key: value for key, value in page.items()
                     if key not in ('source_page', 'source_box', 'source_raster_boxes')}
                    for page in pdf['visual_pages']
                ]
    manifest = {'schema_version': 1, 'visual_scan_version': VISUAL_SCAN_VERSION,
                'source_coverage_reviews': list(coverage.values()),
                'problems': {}, 'contests': {}}
    if packet_reviews:
        manifest['packet_equivalence_reviews'] = list(packet_reviews.values())
    counts = Counter()
    task_pdfs = {}
    for problem_id, problem in problems.items():
        membership = memberships[problem_id]
        sections = {}
        bodies = {}
        reviewed = set()
        replacements = {}
        transcriptions = {}
        published_sources = {}
        reconciliations = {}
        task_mode = None
        entry = {'memberships': membership, 'title': problem['title'], 'materials': {}}
        path = args.output / 'problems' / (problem_id + '.md')
        for role in ROLES:
            direct_sources = direct[problem_id, role]
            shared_sources = []
            for member in membership:
                cid, gid = member['contest_id'], member['group_id']
                shared_sources.extend(shared[cid, None, role])
                if gid is not None:
                    shared_sources.extend(shared[cid, gid, role])
            direct_sources, shared_sources, excluded = scoped_problem_sources(
                problem_id, role, direct_sources, shared_sources, coverage, archives)
            if excluded:
                reviewed.add(role)
            selected = selections.get(problem_id, {}).get(role)
            if selected and contest_ids and selected['contest_id'] not in contest_ids:
                selected = None
            source, locator, pdf = resolve_source(direct_sources, shared_sources, selected, store)
            evidence = source_info(source, archives, locator) if source else None
            pdf_evidence = evidence.copy() if pdf and evidence else None
            pdf_locator = locator
            judge = None
            if role == 'statement':
                judge = reviewed_judge_statement(args.output, problem, membership, store,
                                                 contests=contests, problems=problems)
                if selected and judge and not judge[1]:
                    judge = None
                if judge:
                    evidence, _, native_pdf, _, _ = judge
                    native_mode = evidence.get('source_binding', {}).get('task_mode')
                    if native_mode is not None:
                        if native_mode not in ('batch', 'interactive', 'output-only', 'communication') or task_mode not in (None, native_mode):
                            raise ValueError(f'Native sources disagree about the task mode for {problem_id}.')
                        task_mode = native_mode
                    pdf = pdf or native_pdf
                    if pdf_evidence is None:
                        pdf_evidence = evidence.copy()
                        pdf_locator = evidence.get('locator') or {}
            html = reviewed_html(args.output, problem, membership, role, direct_sources, shared_sources, store,
                                 contests=contests, problems=problems)
            if html:
                evidence, _, native_pdf, _, _ = html
                pdf = pdf or native_pdf
                if pdf_evidence is None:
                    pdf_evidence = evidence.copy()
                    pdf_locator = {}
            repository = (reviewed_repository_editorial(args.output, problem, membership, store,
                          getattr(args, 'repository_editorials', DEFAULT_REPOSITORY_EDITORIALS), contests=contests, problems=problems)
                          if role == 'editorial' else None)
            if repository:
                if html:
                    raise ValueError(f'Two native editorial reviews need source reconciliation for {problem_id}.')
                evidence, _, native_pdf, _, _ = repository
                pdf = pdf or native_pdf
                if pdf_evidence is None:
                    pdf_evidence = evidence.copy()
                    pdf_locator = {}
            published = validate_published_pdf(args.output, problem, membership, role, contests, published_registry)
            version_binding = version_registry.get(problem_id) if role == 'editorial' else None
            if published:
                if (selected or judge or html or (repository and not version_binding)
                        or (pdf and not repository and pdf.digest != published['source']['source_sha256'])
                        or (repository and pdf != repository[2])):
                    raise ValueError(f'Published PDF source requires explicit reconciliation for {problem_id} {role}.')
                evidence = published['source'].copy()
                pdf = materialize_published_pdf(store, published)
                pdf_evidence = evidence.copy()
                pdf_locator = evidence['locator']
                published_sources[role] = published['source']
            transcription = section_transcription(getattr(args, 'transcriptions', DEFAULT_TRANSCRIPTIONS),
                store, problem_id, role, pdf, pdf_evidence, install_assets=True,
                resource_requirement=native_requirements.get((problem_id, role)))
            if transcription:
                transcriptions[role] = transcription
                if transcription['task_mode'] is not None:
                    if task_mode not in (None, transcription['task_mode']):
                        raise ValueError(f'Transcriptions disagree about the task mode for {problem_id}.')
                    task_mode = transcription['task_mode']
            if version_binding:
                legacy = ({'source': repository[0], 'markdown': repository[1],
                           'pdf': repository[2].path.read_bytes(), 'assets': repository[3], 'issues': repository[4]}
                          if repository else None)
                reconciliations[role] = reconcile_editorial_versions(args.output, problem, membership,
                    version_binding, published, legacy, transcription, pdf.digest if pdf else None, store, write=True)
            can_draft = not path.exists()
            if not can_draft and (pdf or selected or judge or html or repository) and args.extract:
                saved, _, contents = split_problem(path.read_text(encoding='utf-8'), problem_id)
                can_draft = empty_section(saved, contents, role)
                old = previous.get('problems', {}).get(problem_id, {}).get('materials', {}).get(role, {})
                if not can_draft and unchanged_excerpt_draft(args.output, old.get('pdf'), pdf, saved[role], contents[role]):
                    can_draft = True
                    replacements[role] = contents[role]
                if (not can_draft and ((judge and judge[1]) or html or repository or published or transcription
                                      or (selected and selected.get('figures')))
                        and unchanged_pdf_text(args.output, args.archive, old.get('pdf'), saved[role], contents[role])):
                    can_draft = True
                    replacements[role] = contents[role]
                if can_draft:
                    reviewed.add(role)
            body = extract_text(pdf) if pdf and args.extract and can_draft else ''
            assets = []
            candidate = bool(direct_sources or shared_sources or judge or html or repository or published)
            status = 'partial' if body else 'pending' if candidate else 'missing'
            issues = ['Compare extracted text, figures, math, and samples with the source.'] if body else []
            if pdf and args.extract and not body and can_draft:
                issues.append('The selected PDF requires OCR or manual transcription.')
            if body and not ((judge and judge[1]) or html or repository):
                evidence['method'] = 'pdf_text'
            if html:
                evidence, body, rendered, assets, issues = html
                issues = issues or content_issues(role, body)
                pdf = pdf or rendered
                status = 'partial' if issues else 'ready'
                reviewed.add(role)
            if judge and judge[1]:
                evidence, body, native_pdf, assets, issues = judge
                issues = issues or content_issues(role, body)
                pdf = pdf or native_pdf
                status = 'partial' if issues else 'ready'
                reviewed.add(role)
            if repository:
                evidence, body, rendered, assets, issues = repository
                issues = issues or content_issues(role, body)
                pdf = pdf or rendered
                status = 'partial' if issues else 'ready'
                reviewed.add(role)
            figures = []
            if pdf and selected and selected.get('figures'):
                figures = [store.figure(pdf, pdf_evidence or evidence, pdf_locator, figure)
                           for figure in selected['figures']]
                verify_assets(args.output, figures)
                if body and not ((judge and judge[1]) or html):
                    assets = figures
                    body += ''.join(f'\n![{figure["alt"]}]({figure["path"]})\n' for figure in figures)
            if transcription:
                evidence, body, assets = transcription['source'], transcription['body'], transcription['assets']
                status, issues = transcription['status'], transcription['issues']
                figures = assets
                reviewed.add(role)
            sections[role] = {
                'status': status, 'language': evidence['language'] if evidence else None,
                'representation': 'transcription' if body else None,
                'sources': [evidence] if evidence else [], 'assets': assets, 'issues': issues,
            }
            if excluded:
                sections[role]['excluded_sources'] = excluded
            if role == 'editorial':
                kind = (transcription['kind'] if transcription else evidence.get('editorial_kind')
                        if html or repository else published['kind'] if published else selected.get('kind') if selected else None)
                if kind not in (None, 'official', 'community'):
                    raise ValueError('Editorial publication kind must be official, community, or unknown.')
                sections[role]['kind'] = kind
            if transcription and transcription.get('resources'):
                sections[role]['resources'] = transcription['resources']
            if reconciliation := reconciliations.get(role):
                sections[role].update({key: reconciliation[key] for key in ('retained_versions', 'version_reconciliation')})
            bodies[role] = body
            material = {
                'preferred_source': ({**evidence, 'method': None}
                                     if evidence and evidence.get('method') == 'pdf_text' else evidence),
                'direct_sources': [source_info(item, archives) for item in direct_sources],
                'shared_candidates': [source_info(item, archives) for item in shared_sources],
                'excluded_sources': excluded,
                'pdf': None,
            }
            if pdf:
                task_pdfs[problem_id, role] = pdf
                material['pdf'] = store.slot('problems', problem_id, role, pdf)
                material['pdf']['source'] = pdf_evidence or evidence
                if pdf.kind not in ('rendered_html', 'rendered_source') and (args.scan_visuals or pdf.digest in store.pdf_visuals):
                    material['pdf']['visual_pages'] = store.visual_pages(pdf, pdf_locator)
                if figures:
                    material['source_figures'] = figures
                counts[f'problem_{role}_pdf'] += 1
            elif excluded:
                old_pdf = previous.get('problems', {}).get(problem_id, {}).get('materials', {}).get(role, {}).get('pdf')
                old_source = (old_pdf or {}).get('source', {})
                if old_pdf and any((old_source.get('url'), old_source.get('contest_id')) ==
                                   (item['source']['url'], item['source']['contest_id']) for item in excluded):
                    old_path = (args.archive / old_pdf['sha256'] if old_pdf['kind'] == 'archived'
                                else args.output / 'objects' / (old_pdf['sha256'] + '.pdf'))
                    store.clear_slot('problems', problem_id, role, Pdf(old_pdf['sha256'], old_path, old_pdf['kind']))
            entry['materials'][role] = material
        saved = make_problem(args.output, problem, membership, sections, bodies, reviewed, replacements,
                             task_mode=task_mode, reconciliations=reconciliations)
        for role, expected in published_sources.items():
            if (len(saved[role]['sources']) != 1
                    or any(saved[role]['sources'][0].get(key) != value for key, value in expected.items() if key != 'method')
                    or (saved[role]['status'] == 'ready' and role not in transcriptions)):
                raise ValueError(f'Preserved Markdown edits need reconciliation with the published PDF: {problem_id} {role}.')
        if transcriptions:
            _, _, current_bodies = split_problem(path.read_text(encoding='utf-8'), problem_id)
            for role, transcription in transcriptions.items():
                if (saved[role]['sources'] != [transcription['source']]
                        or saved[role]['assets'] != transcription['assets']
                        or saved[role]['status'] != transcription['status']
                        or current_bodies[role].strip('\n') != transcription['body'].strip('\n')):
                    raise ValueError(f'Preserved Markdown edits need reconciliation with the transcription: {problem_id} {role}.')
        for role, section in saved.items():
            record = entry['materials'][role]
            record['markdown_status'] = section['status']
            record['markdown_sources'] = section['sources']
            record['assets'] = section.get('assets', [])
            for key in ('retained_versions', 'version_reconciliation'):
                if key in section:
                    if role not in reconciliations or section[key] != reconciliations[role][key]:
                        raise ValueError(f'Editorial version reconciliation is unavailable or changed for {problem_id}.')
                    record[key] = section[key]
            if section.get('resources'):
                record['resources'] = section['resources']
            if any(source.get('transcription_review') for source in section['sources']) and role not in transcriptions:
                raise ValueError(f'The transcription review files are unavailable for {problem_id} {role}.')
            eligible = [record['preferred_source'], *record['direct_sources'], *record['shared_candidates']]
            if section['status'] == 'ready' and not any(
                expected['url'] == current['url'] and expected['source_sha256'] == current['source_sha256']
                for expected in section['sources'] for current in eligible if current
            ):
                record['markdown_status'] = 'partial'
                record['review_issue'] = 'The saved source fingerprint is absent from the current inventory.'
            counts[f'markdown_{role}_{record["markdown_status"]}'] += 1
        manifest['problems'][problem_id] = entry

    for contest_id, contest in contests.items():
        members = contest['problems']
        entry = {'title': contest['title'], 'category': contest['category'], 'year': contest['year'],
                 'label': contest.get('contestLabel'), 'problems': members, 'materials': {}}
        for role in ROLES:
            candidates = shared[contest_id, None, role]
            original, original_source = None, None
            for item in candidates:
                if found := store.archive_pdf(item):
                    review = coverage_review(item, role, coverage, archives)
                    partial = review and any(member['problemId'] not in review['covered_problem_ids'] for member in members)
                    needs_scope = partial or bool(review and review.get('additional_problem_ids'))
                    if original is None or not needs_scope:
                        original, original_source = found, item
                    if not needs_scope:
                        break
            individual = [task_pdfs.get((member['problemId'], role)) for member in members]
            navigation_members = {}
            for index, member in enumerate(members):
                source = ((manifest['problems'][member['problemId']]['materials'][role]['pdf'] or {}).get('source') or {})
                if policy := (source.get('locator') or {}).get('navigation'):
                    navigation_members[index] = policy
            equivalence = packet_reviews.get((contest_id, role, original.digest)) if original else None
            if equivalence:
                validate_packet_binding(equivalence, members, manifest['problems'], role,
                    original.digest, original.path,
                    {member['problemId']: task_pdfs[member['problemId'], role].path
                     for member in members if (member['problemId'], role) in task_pdfs})
                used_packet_reviews.add((contest_id, role, original.digest))
            original_order = original_packet_order(members, manifest['problems'], role, original.digest,
                                                   equivalence=equivalence,
                                                   source_review=coverage_review(original_source, role, coverage, archives)) if original else None
            original_coverage = original_packet_coverage(members, role, original_source, original_order,
                                                        coverage, archives) if original else None
            partial = original_coverage is not None and original_coverage['status'] == 'partial'
            broader = bool(original_coverage and original_coverage.get('additional_problem_ids'))
            pdf = None if partial or broader else original
            reorder = original_order is not None and original_order['status'] == 'different'
            if args.assemble and all(individual) and (not pdf or reorder):
                pdf = existing_packet(args.output, previous, contest_id, members, role, individual,
                                      navigation_members=navigation_members)
                pdf = pdf or store.combine(individual, navigation_members=navigation_members)
            material = {
                'sources': [source_info(item, archives) for item in candidates],
                'individual_pdf_count': sum(bool(item) for item in individual),
                'order_status': ('verified' if pdf.kind == 'compiled' else original_order['status']) if pdf else 'missing',
                'coverage_status': ('verified' if pdf.kind == 'compiled' else original_coverage['status']) if pdf else 'missing',
                'source_coverage_reviews': sorted({review['review_id'] for item in candidates
                    if (review := coverage_review(item, role, coverage, archives))}),
                'pdf': store.slot('contests', contest_id, role, pdf) if pdf else None,
            }
            if pdf and pdf.kind == 'compiled' and navigation_members:
                material['pdf']['navigation_copy_version'] = NAVIGATION_COPY_VERSION
            if original_order is not None:
                material['original_order'] = original_order
                material['original_coverage'] = original_coverage
            if original and (partial or broader or (reorder and pdf and pdf.kind == 'compiled')):
                material['original_pdf'] = {
                    **store.slot('originals/contests', contest_id, role, original),
                    'source': source_info(original_source, archives),
                }
            if partial or broader:
                material['coverage_issue'] = ('The original PDF covers only part of this contest.' if partial
                                              else 'The original PDF includes tasks from other contests.')
                if not pdf:
                    store.clear_slot('contests', contest_id, role, original)
            if pdf and pdf.kind == 'compiled' and (partial or broader or reorder):
                material['assembly_reason'] = ('The original PDF covers only part of this contest.' if partial
                                               else 'The original PDF includes tasks from other contests.' if broader
                                               else 'The original PDF uses a different problem order.')
            entry['materials'][role] = material
            if pdf:
                counts[f'contest_{role}_pdf'] += 1
        manifest['contests'][contest_id] = entry
    if used_packet_reviews != set(packet_reviews):
        raise ValueError('A packet equivalence review no longer identifies the selected original.')
    manifest['counts'] = dict(sorted(counts.items()))
    write_file(manifest_path, json_text(manifest).encode('utf-8'))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--catalog', type=Path, help='Saved public catalog JSON. Defaults to the deployed API.')
    parser.add_argument('--archive-index', type=Path, help='Saved public archive metadata by archive UUID.')
    parser.add_argument('--archive', type=Path, default=LOCAL_ROOT, help='Local directory of content-addressed archive objects.')
    parser.add_argument('--selections', type=Path, default=DEFAULT_SELECTIONS, help='Reviewed task locators in shared PDFs and ZIPs.')
    parser.add_argument('--coverage-reviews', type=Path, default=DEFAULT_COVERAGE_REVIEWS,
                        help='Pinned reviews identifying which problems a source covers.')
    parser.add_argument('--packet-reviews', type=Path, default=DEFAULT_PACKET_REVIEWS,
                        help='Checked equivalence of complete problem PDFs and original packet pages.')
    parser.add_argument('--transcriptions', type=Path, default=DEFAULT_TRANSCRIPTIONS,
                        help='Reviewed Markdown transcriptions of published PDF statements and editorials.')
    parser.add_argument('--native-resources', type=Path, default=DEFAULT_NATIVE_RESOURCES,
                        help='Required native attachments bound to their exact problem PDFs.')
    parser.add_argument('--repository-editorials', type=Path, default=DEFAULT_REPOSITORY_EDITORIALS,
                        help='Reviewed task and revision bindings for repository editorials.')
    parser.add_argument('--published-pdfs', type=Path, default=DEFAULT_PUBLISHED_PDFS,
                        help='Pinned publication and catalog bindings for recovered native PDFs.')
    parser.add_argument('--editorial-versions', type=Path, default=DEFAULT_EDITORIAL_VERSIONS,
                        help='Explicit source reconciliation retaining native editorial versions and their issues.')
    parser.add_argument('--contest', action='append', default=[], help='Limit the export to a contest UUID. Repeatable.')
    parser.add_argument('--extract', action='store_true', help='Create partial text drafts for PDFs on first export.')
    parser.add_argument('--assemble', action='store_true', help='Compile contest PDFs from complete sets of task PDFs.')
    parser.add_argument('--scan-visuals', action='store_true', help='Locate raster images and vector marks in task PDFs.')
    args = parser.parse_args()
    args.output = args.output.resolve()
    config = read_environment(ROOT / '.env.deployment')
    if args.catalog:
        payload = read_json(args.catalog)
    else:
        endpoint = config['DEPLOYMENT_API_URL'].rstrip('/') + '/catalog'
        response = requests.get(endpoint, timeout=30)
        response.raise_for_status()
        payload = response.json()
    manifest = export(args, payload, config)
    print(f'{len(manifest["problems"]):,} problems and {len(manifest["contests"]):,} contests in {args.output}')
    print(json_text(manifest['counts']).rstrip())


if __name__ == '__main__':
    main()
