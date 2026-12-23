"""Explicit exporter/checker runtime for retained-source named Beamer excerpts.

The frozen drivers and their earlier navigation policies are unchanged. Only
this opt-in runtime accepts the successor policy, and its checker requires the
exact original to remain available beside the derived corpus objects.
"""
from contextlib import contextmanager
import copy
import hashlib
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import fitz

from scripts import export_problem_corpus as exporter
from scripts import check_problem_corpus as checker
from scripts import packet_corpus_equivalence as packets
from scripts import problem_corpus_widget_slides as linked
from scripts import problem_corpus_linked_runtime as legacy

OLD_STORE = legacy.PdfStore
OLD_LOCATOR = legacy.check_navigation_locator
OLD_SELECTED = legacy.selected_page_navigation
OLD_PAGE = legacy.page_navigation
OLD_CHECK = legacy.check_selected_navigation


def check_navigation_locator(locator):
    if locator.get('navigation') != linked.POLICY:
        return OLD_LOCATOR(locator)
    if (not locator.get('pages') or locator.get('regions') or locator.get('archive_member')
            or locator.get('document_render')
            or not re.fullmatch('[0-9a-f]{64}', str(locator.get('navigation_original_sha256', '')))):
        raise ValueError('Linked native navigation requires original whole PDF pages and its hash.')


def original_digest(document, locator):
    check_navigation_locator(locator)
    digest = locator['navigation_original_sha256']
    if not document.name or hashlib.sha256(Path(document.name).read_bytes()).hexdigest() != digest:
        raise ValueError('Linked navigation original differs from its pinned source.')
    return digest


def selected_page_navigation(document, locator):
    if locator.get('navigation') != linked.POLICY:
        return OLD_SELECTED(document, locator)
    digest = original_digest(document, locator)
    physical = linked.physical_pages(document, locator)
    navigation, _ = linked.mapped_navigation(document, physical, digest)
    return physical, navigation


def page_navigation(page, *, offset=0, appearance=False, policy=None):
    if policy != linked.POLICY:
        return OLD_PAGE(page, offset=offset, appearance=appearance, policy=policy)
    result = copy.deepcopy(linked.page_navigation(page, appearance=appearance))
    for link in result:
        if link['target']['type'] == 'internal':
            link['target']['page'] += offset
    return result


def check_selected_navigation(excerpt, original, locator):
    if locator.get('navigation') != linked.POLICY:
        return OLD_CHECK(excerpt, original, locator)
    digest = original_digest(original, locator)
    linked.verify_excerpt(original, excerpt, locator, digest)
    return sum(len(linked.page_navigation(page)) for page in excerpt)


class PdfStore(OLD_STORE):
    def combine(self, entries, *, navigation_members=()):
        policies = set(dict(navigation_members).values())
        if linked.POLICY not in policies:
            return super().combine(entries, navigation_members=navigation_members)
        # NWERC's publisher order intentionally differs from catalog order.
        # Keep its existing exact contest PDF, including general statistics,
        # instead of replacing that slot with a reordered compilation.
        from scripts.nwerc2024_corpus_editorials import ORIGINAL_SHA256
        if policies != {linked.POLICY} or len(entries) != 13 or len(dict(navigation_members)) != 13:
            raise ValueError('Native widget contest retention needs the complete NWERC lineup.')
        for entry in entries:
            with fitz.open(entry.path) as document:
                if linked.marked_original(document) != ORIGINAL_SHA256:
                    raise ValueError('A native contest member belongs to another original.')
        original = self.output / 'objects' / (ORIGINAL_SHA256 + '.pdf')
        if not original.is_file() or hashlib.sha256(original.read_bytes()).hexdigest() != ORIGINAL_SHA256:
            raise ValueError('The retained original contest PDF is missing or changed.')
        return exporter.Pdf(ORIGINAL_SHA256, original, 'archived')

    def selected_pdf(self, source, locator, *, original=None, write=True):
        if locator.get('navigation') != linked.POLICY:
            return super().selected_pdf(source, locator, original=original, write=write)
        check_navigation_locator(locator)
        pdf = original or self.archive_pdf(source)
        if pdf is None:
            return None
        data = pdf.path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != pdf.digest or digest != locator['navigation_original_sha256']:
            raise ValueError('Linked excerpt does not bind its original archive PDF.')
        retained = self.output / 'objects' / (digest + '.pdf')
        if write:
            self.object(data, 'archived')
        if not retained.is_file() or hashlib.sha256(retained.read_bytes()).hexdigest() != digest:
            raise ValueError('Linked excerpt requires its intact original corpus object.')
        with fitz.open(pdf.path) as document:
            body, _ = linked.create_excerpt(document, locator, digest)
        if write:
            return self.object(body, 'excerpt')
        derived = hashlib.sha256(body).hexdigest()
        return exporter.Pdf(derived, self.output / 'objects' / (derived + '.pdf'), 'excerpt')


@contextmanager
def enabled():
    replacements = {
        'PdfStore': PdfStore,
        'check_navigation_locator': check_navigation_locator,
        'selected_page_navigation': selected_page_navigation,
        'page_navigation': page_navigation,
        'check_selected_navigation': check_selected_navigation,
    }
    prior = []
    try:
        for module in (exporter, checker, packets):
            for name, value in replacements.items():
                if hasattr(module, name):
                    prior.append((module, name, getattr(module, name)))
                    setattr(module, name, value)
        yield
    finally:
        for module, name, value in reversed(prior):
            setattr(module, name, value)


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('export', 'check'):
        raise SystemExit('Usage: problem_corpus_widget_runtime.py {export|check} [driver options]')
    operation = sys.argv.pop(1)
    with enabled():
        (exporter.main if operation == 'export' else checker.main)()


if __name__ == '__main__':
    main()
