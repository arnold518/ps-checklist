"""Preserve native binary-alpha figures and their complete original source files.

Chromium stores black RGB underneath fully transparent pixels. Replacing that
RGB with the source palette's hidden white changes PDF edge interpolation. Keep
the displayed XObject unchanged and embed the complete native source separately.
This preserves the PDF appearance AND every original byte, including hidden RGB.
Partial alpha requires a separate print profile and is deliberately rejected.
"""

from io import BytesIO
import hashlib

import fitz
from PIL import Image


PROFILE = 'binary-alpha-visible-RGB-plus-embedded-original-v1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def native_rgba(selected, asset):
    body = selected['asset_bytes'][asset['path']]
    if sha(body) != asset['sha256']:
        raise ValueError('The native figure bytes changed before alpha preservation.')
    with Image.open(BytesIO(body)) as image:
        if getattr(image, 'n_frames', 1) != 1:
            raise ValueError('An animated figure needs a separate preservation profile.')
        rgba = image.convert('RGBA')
        if ((rgba.width, rgba.height) != (asset['native_width'], asset['native_height'])
                or sha(rgba.tobytes()) != asset['native_RGBA_sha256']):
            raise ValueError('The native figure dimensions or RGBA samples changed.')
        if set(rgba.getchannel('A').tobytes()) != {0, 255}:
            raise ValueError('Partial alpha needs a separate native print preservation profile.')
        return rgba


def alpha_assets(selected):
    return [a for a in selected['assets'] if a.get('PDF_alpha_profile') == PROFILE]


def source_file_name(asset):
    return asset['sha256'] + '.' + asset['native_format'].lower()


def printed_rgb(rgba):
    data = bytearray(rgba.convert('RGB').tobytes())
    for index, alpha in enumerate(rgba.getchannel('A').tobytes()):
        if not alpha:
            data[3*index:3*index+3] = b'\x00\x00\x00'
    return bytes(data)


def comparison_selected(selected):
    """Expected PDF RGB is derived from native source, never from the PDF."""
    assets = []
    for asset in selected['assets']:
        if asset.get('PDF_alpha_profile') == PROFILE:
            asset = {**asset, 'native_RGB_sha256':sha(printed_rgb(native_rgba(selected, asset)))}
        assets.append(asset)
    return {**selected, 'assets':assets}


def verify_alpha(document, selected):
    expected = alpha_assets(selected)
    if not expected:
        return {}
    if len(document) != 1:
        raise ValueError('Native figure alpha requires one bounded statement page.')
    actual = document[0].get_image_info(xrefs=True)
    if len(actual) != len(selected['assets']):
        raise ValueError('A transparent figure placement was added or lost.')
    expected_files = {source_file_name(a) for a in expected}
    if set(document.embfile_names()) != expected_files:
        raise ValueError('The PDF lost an original native figure file or acquired an unreviewed attachment.')
    checked = 0
    for asset, item in zip(selected['assets'], actual, strict=True):
        if (asset['native_width'], asset['native_height']) != (item['width'], item['height']):
            raise ValueError('Native figure placement order or dimensions changed.')
        if asset.get('PDF_alpha_profile') != PROFILE:
            continue
        rgba = native_rgba(selected, asset)
        xref = item['xref']
        if not xref or document.xref_get_key(xref, 'SMask')[0] != 'xref':
            raise ValueError('A transparent figure lost its identifiable native alpha soft mask.')
        mask_xref = int(document.xref_get_key(xref, 'SMask')[1].split()[0])
        mask = fitz.Pixmap(document, mask_xref)
        if (mask.alpha or mask.n != 1 or not mask.colorspace or mask.colorspace.n != 1
                or (mask.width, mask.height) != rgba.size):
            raise ValueError('A transparent figure changed the native alpha dimensions or channels.')
        for object_xref in (xref, mask_xref):
            for key in ('Decode', 'Matte', 'Mask'):
                if document.xref_get_key(object_xref, key)[0] != 'null':
                    raise ValueError('A PDF image transformation needs a separate alpha review.')
        if (mask.samples != rgba.getchannel('A').tobytes()
                or sha(mask.samples) != asset['native_alpha_sha256']
                or list(rgba.getchannel('A').getextrema()) != asset['native_alpha_extrema']):
            raise ValueError('The PDF changed native alpha samples.')
        if document.embfile_get(source_file_name(asset)) != selected['asset_bytes'][asset['path']]:
            raise ValueError('The PDF changed the embedded original figure, including hidden RGB.')
        checked += 1
    return {'native_binary_alpha_figure_placements_checked':checked,
        'original_figure_files_embedded':len(expected_files),
        'complete_native_RGBA_preserved_in_original_source_files':True,
        'PDF_hidden_RGB_profile':'zero beneath alpha zero; original hidden RGB retained in embedded native files',
        'PDF_alpha_profile':PROFILE}


def preserve_alpha(pdf, selected):
    assets = alpha_assets(selected)
    if not assets:
        return pdf, {}
    with fitz.open(stream=pdf) as document:
        if len(document) != 1 or document.embfile_count():
            raise ValueError('Native alpha embedding requires one bounded page without existing attachments.')
        before = document[0].get_pixmap(alpha=False).samples
        before_geometry = document[0].get_image_info(xrefs=True)
        added = set()
        for asset in assets:
            native_rgba(selected, asset)
            name = source_file_name(asset)
            if name not in added:
                document.embfile_add(name, selected['asset_bytes'][asset['path']],
                    filename=asset.get('native_filename',name),
                    desc='Complete unchanged native image, including original palette, RGB and alpha.')
                added.add(name)
        result = document.tobytes(garbage=4, deflate=True)
    with fitz.open(stream=result) as document:
        after_geometry = document[0].get_image_info(xrefs=True)
        geometry = lambda items: [(i['width'],i['height'],i['bbox'],i['transform']) for i in items]
        if geometry(before_geometry) != geometry(after_geometry) or before != document[0].get_pixmap(alpha=False).samples:
            raise ValueError('Embedding original figure bytes changed the visible PDF page or geometry.')
        proof = verify_alpha(document, selected)
        proof.update({'alpha_embedding_full_page_pixels_unchanged':True,
            'alpha_embedding_figure_geometry_unchanged':True})
    return result, proof
