"""Keep native publication coordinates and vector figure content available."""
import hashlib
from pathlib import Path
import re
from xml.etree import ElementTree

import fitz


def original_publication(output, source):
    record = source.get('publication_original')
    if record is None:
        return None
    relative = Path(record.get('path', ''))
    path = (output / relative).resolve()
    fingerprint = record.get('sha256', '')
    if (relative.is_absolute() or not path.is_relative_to((output / 'inputs').resolve())
            or not re.fullmatch('[0-9a-f]{64}', fingerprint)
            or fingerprint != source.get('source_sha256') or not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != fingerprint):
        raise ValueError('A figure needs its exact retained original publication inside corpus inputs.')
    return fingerprint, path


def vector_svg(document, number, box):
    """Preserve drawn shapes/opacity and font outlines on the original white paper."""
    from scripts.export_problem_corpus import insert_pdf_pages

    page = document[number - 1]
    if page.rotation or page.cropbox_position != fitz.Point(0, 0):
        raise ValueError('Native SVG figures require an unrotated source page with its original origin.')
    with fitz.open() as region:
        insert_pdf_pages(region, document, from_page=number - 1, to_page=number - 1)
        region[0].set_cropbox(box)
        native = region[0].get_svg_image(text_as_path=True)

    def quote_invalid_reference(match):
        reference = match.group()
        number = int(reference[3:-1], 16) if reference.startswith('&#x') else int(reference[2:-1])
        if (number in (9, 10, 13) or 0x20 <= number <= 0xD7FF
                or 0xE000 <= number <= 0xFFFD or 0x10000 <= number <= 0x10FFFF):
            return reference
        return '&amp;' + reference[1:]

    # Broken PDF Unicode maps can put XML-forbidden references in data-text.
    # Glyphs are drawn by their native outlines. Quote only this metadata,
    # retaining the reference's spelling and every serialized drawing mark.
    native = re.sub(r'\bdata-text="[^"]*"', lambda attribute: re.sub(
        r'&#(?:x[0-9a-fA-F]+|[0-9]+);', quote_invalid_reference, attribute.group()), native)
    root = ElementTree.fromstring(native)
    marker = re.search(r'<svg(?:\s|>)', native)
    if root.tag != '{http://www.w3.org/2000/svg}svg' or marker is None:
        raise ValueError('The native PDF renderer returned an unsupported SVG root.')
    end = native.index('>', marker.start()) + 1
    # Keep the native SVG serialization and its namespace state untouched.
    paper = '<rect x="0" y="0" width="100%" height="100%" fill="#ffffff"/>'
    return (native[:end] + paper + native[end:]).encode()
