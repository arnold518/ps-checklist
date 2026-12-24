"""Preserve the complete native October 2008 USACO release, including figures."""

import copy
from functools import lru_cache
from io import BytesIO
import json
from pathlib import PurePosixPath
import posixpath
import re
from statistics import median
from urllib.parse import quote
from zipfile import ZipFile

from bs4 import BeautifulSoup, Comment, NavigableString
import fitz
from PIL import Image

from corpus.sources.classic_bzoj_corpus_statements import digest, input_path, signature
from corpus.sources.qoj_corpus_statements import ARCHIVE_FAMILY, literal_markdown, retrieved_url
from corpus.sources.tjsct_corpus_statements import bind_source, edition
from corpus.sources.usaco_additional_releases import RELEASES as ADDITIONAL_RELEASES


FORMAT = 'usaco-release-zip-v1'
ARCHIVE_URL = 'https://qoj.ac/files/Release1/08oct.zip'
ARCHIVE_SHA256 = 'ff4c3ac381a0b7300a68746f9ccb4504c710b3fdf8b30fef64917b5472c51248'
PACKET = '08oct/oct/task.htm'
CODES = {'bones', 'quad', 'water', 'pwalk', 'rotation', 'pwrfail'}
FIGURES = ['task.files/belts.jpg', 'task.files/belts2.jpg']
RELEASES = {
    ARCHIVE_URL: {'sha256': ARCHIVE_SHA256, 'entries': 17, 'root': '08oct/oct',
        'year': '2008', 'label': 'October', 'token': 'OCT08', 'native_header': 'none',
        'packets': {'gold': ('task.htm', 1, CODES, FIGURES)}},
    'https://qoj.ac/files/Release1/08nov.zip': {
        'sha256': '75a00567be04828f9e2ff34205465423b11a2259c645d62aa9d9a1d50f92601d',
        'entries': 66, 'root': '08nov/nov', 'year': '2008', 'label': 'November',
        'token': 'NOV08', 'native_header': 'cow1', 'statement_header_mode': 'analysis-only', 'packets': {
            'bronze': ('task/bronzeen.htm', 11, {'swtch', 'guard', 'auction'}, []),
            'silver': ('task/silveren.htm', 6, {'buyhay', 'guardian', 'mtime'}, []),
            'gold': ('task/golden.htm', 1, {'mixup2', 'cheer', 'lites', 'toy'}, [])}},
    'https://qoj.ac/files/Release1/08dec.zip': {
        'sha256': '8204291a485e354edb5285f7b1b4c6351db93393fe5a197b810b7add72ff1303',
        'entries': 59, 'root': '08dec/dec', 'year': '2008', 'label': 'December',
        'token': 'DEC08', 'native_header': 'cow1', 'statement_header_mode': 'analysis-only', 'packets': {
            'bronze': ('task/bronze.htm', 11, {'chkr', 'badgras', 'hayexp'}, []),
            'silver': ('task/silver.htm', 6, {'hay4sale', 'patheads', 'jigsaw'}, []),
            'gold': ('task/gold.htm', 1, {'treat', 'sec', 'winchk', 'fence'}, [])}},
    'https://qoj.ac/files/Release1/09jan.zip': {
        'sha256': '7058ccfea67afa53d25c340c347450d626a692eb349f4c2a49944a7b12859434',
        'entries': 51, 'root': '09jan/jan', 'year': '2009', 'label': 'January',
        'token': 'JAN09', 'native_header': 'cow1', 'statement_header_mode': 'analysis-only', 'packets': {
            'bronze': ('task/bronze.htm', 11, {'scrab', 'backbarn', 'mnoteb'}, []),
            'silver': ('task/silver.htm', 6, {'bestspot', 'flow', 'lphone'}, []),
            'gold': ('task/golden.htm', 1, {'damage', 'baric', 'travel'}, [])}},
}
RELEASES.update(ADDITIONAL_RELEASES)


def release(spec):
    archive = spec['archive']
    config = RELEASES.get(archive.get('url'))
    if not config or archive.get('sha256') != config['sha256'] or not archive.get('review_note'):
        raise ValueError('The native release requires its canonical public archive and source review.')
    return config


def packet_file(config, division):
    return config['root'] + '/' + config['packets'][division][0]


def analysis_file(config, division, code):
    return config['root'] + '/Analysis/' + (division + '/' if config['native_header'] == 'cow1' else '') + code + '.htm'


@lru_cache(maxsize=16)
def archive_contents(body):
    config = next((c for c in RELEASES.values() if c['sha256'] == digest(body)), None)
    if config is None:
        raise ValueError('The native release ZIP differs from the explicitly reviewed original archive.')
    with ZipFile(BytesIO(body)) as archive:
        infos = archive.infolist()
        if len(infos) != config['entries'] or len({i.filename for i in infos}) != len(infos):
            raise ValueError('The native ZIP member set is incomplete or duplicated.')
        files = {}
        for info in infos:
            path = PurePosixPath(info.filename)
            if path.is_absolute() or '..' in path.parts or '\\' in info.filename or info.flag_bits & 1:
                raise ValueError('The native archive has an unsafe or encrypted member.')
            if not info.is_dir():
                files[info.filename] = archive.read(info)
        return files


def retained(output, spec):
    archive = spec['archive']
    config = release(spec)
    retrieved_url(archive['url'], archive['retrieved_url'])
    archive_body = input_path(output, archive['path']).read_bytes()
    if digest(archive_body) != archive['sha256']:
        raise ValueError('The retained release bytes differ from the selected canonical ZIP.')
    files = archive_contents(archive_body)
    member = spec.get('file', '')
    allowed = {packet_file(config, d) for d in config['packets']} | {
        analysis_file(config, d, c) for d, data in config['packets'].items() for c in data[2]}
    if member not in files or member not in allowed:
        raise ValueError('The selected native archive member has a different source role or task code.')
    body = input_path(output, spec['source_path']).read_bytes()
    if body != files[member] or digest(body) != spec.get('source_sha256'):
        raise ValueError('The retained native HTML differs from its exact ZIP member bytes.')
    return files, body


def publication(output, spec, contest, problems, files):
    config = release(spec)
    year, label, division = edition(contest)
    if ((year, label) != (config['year'], config['label']) or division not in config['packets']
            or not spec.get('review_note')):
        raise ValueError('The original release belongs to a different year, month or division.')
    _, first, expected_codes, expected_figures = config['packets'][division]
    context = spec['identity_context']
    binding, _ = bind_source(output, contest, problems, context['index'], context['parent'], context['source'])
    if binding != context:
        raise ValueError('The independent reviewed contest index/source/aliases no longer match.')
    soup = BeautifulSoup(files[packet_file(config, division)], 'html5lib')
    clean = copy.deepcopy(soup)
    for n in clean.select('script,style,pre'):
        n.decompose()
    extended = config.get('statement_packet_profile') == 'reviewed-legacy-wrappers-v1'
    header_suffix = (config['statement_header_suffix'] if extended else
        'ANALYSIS MODE' if config.get('statement_header_mode') == 'analysis-only' else division.upper() + ' Division')
    blocks = soup.select('pre')
    if ('Contest: ' + config['token'] + ' ' + header_suffix not in clean.get_text(' ', strip=True)
            or not soup.title or soup.title.get_text(' ', strip=True) != 'USACO Problems'):
        raise ValueError('The native publication header, calendar or packet container differs.')
    if extended:
        payloads = [p for p in blocks if re.search(r'(?m)^Problem \d+:', p.get_text())]
        if (len(payloads) != 1 or len(blocks) != 1 + config['outside_empty_PRE_blocks'][division]
                or any(p is not payloads[0] and (p.get_text() != '' or p.attrs) for p in blocks)):
            raise ValueError('The native task PRE or explicitly retained empty outside PRE differs.')
        pre = payloads[0]
        markup = [{'tag': n.name, 'attributes': dict(n.attrs)} for n in pre.find_all()]
        if markup != config['packet_literal_markup'][division]:
            raise ValueError('The native statement links, BR/CENTER wrappers or figure markup changed.')
    else:
        if len(blocks) != 1:
            raise ValueError('The native publication packet container differs.')
        pre = blocks[0]
        if any(not isinstance(n, NavigableString) and n.name != 'img' for n in pre.contents):
            raise ValueError('The native statement packet needs a reviewed literal text/image profile.')
    if [i.get('src') for i in pre.select('img')] != expected_figures:
        raise ValueError('The native packet must retain its complete original figure sequence.')
    text = pre.get_text()
    anchors = list(re.finditer(r'(?m)^Problem (\d+):[ \t]+([^\n]+)', text))
    prefix = text[:anchors[0].start()] if anchors else ''
    count = len(expected_codes)
    word = {3: 'Three', 4: 'Four', 6: 'Six'}[count]
    if ([int(a[1]) for a in anchors] != list(range(first, first + count))
            or f'{word} problems numbered {first} through {first + count - 1}' not in prefix
            or division.upper() + ' PROBLEMS' not in prefix
            or (extended and digest(prefix) != config['native_prefix_sha256'][division])
            or (not extended and division == 'gold' and count > 3 and
                'Your score is the sum of your three\nhighest-scoring submissions.' not in prefix)
            or (config['token'] == 'NOV08' and 'ANNOUNCEMENT:' not in prefix)):
        raise ValueError('The complete original lineup or contest scoring instructions are missing.')
    members, codes = [], set()
    for i, anchor in enumerate(anchors):
        end = anchors[i + 1].start() if i + 1 < len(anchors) else len(text)
        unit = text[anchor.start():end]
        names = re.findall(r'(?m)^PROBLEM NAME:[ \t]+([a-z0-9]+)[ \t]*$', unit)
        matches = [m for m in context['members'] if m['heading'] == anchor[0]
            and m['problem_number'] == int(anchor[1]) and m['problem_name'] in names]
        if len(names) != 1 or len(matches) != 1 or names[0] in codes:
            raise ValueError('The original task code, printed heading or catalog identity differs.')
        if any(label not in unit for label in ('INPUT FORMAT:', 'OUTPUT FORMAT:', 'SAMPLE INPUT', 'SAMPLE OUTPUT')):
            raise ValueError('A complete native input/output/sample section is missing.')
        codes.add(names[0])
        members.append({'problem_id': matches[0]['problem_id'], 'catalog_index': matches[0]['index'],
            'native_number': int(anchor[1]), 'native_heading': anchor[0], 'native_task_code': names[0],
            'text_start': anchor.start(), 'text_end': end, 'native_unit_text_sha256': digest(unit)})
    if codes != expected_codes or {m['problem_id'] for m in members} != {m['problemId'] for m in contest['problems']}:
        raise ValueError('The original packet does not cover the exact complete catalog task set.')
    return soup, pre, prefix, members


def literal_range(pre, start, end):
    nodes, offset = [], 0

    def take(node):
        nonlocal offset
        if isinstance(node, Comment):
            return copy.deepcopy(node) if start <= offset < end else None
        if isinstance(node, NavigableString):
            text = str(node)
            left, right = max(start, offset), min(end, offset + len(text))
            before = offset
            offset += len(text)
            if left < right:
                return NavigableString(text[left - before:right - before])
            return None
        if not node.contents:
            if node.name == 'img' and offset == start:
                raise ValueError('An original figure exactly at a task boundary needs explicit placement review.')
            return copy.deepcopy(node) if start <= offset < end else None
        selected = copy.copy(node)
        selected.clear()
        for child in node.contents:
            kept = take(child)
            if kept is not None:
                selected.append(kept)
        return selected if selected.contents else None

    for node in pre.contents:
        kept = take(node)
        if kept is not None:
            nodes.append(kept)
    if offset != len(pre.get_text()):
        raise ValueError('The native literal range changed source text offsets.')
    return nodes


def content(output, spec, problem, contest, problems, *, editorial=False):
    config = release(spec)
    year, label, division = edition(contest)
    files, body = retained(output, spec)
    soup, pre, prefix, lineup = publication(output, spec, contest, problems, files)
    matches = [m for m in lineup if m['problem_id'] == problem['id']]
    if len(matches) != 1 or spec.get('problem_id') != problem['id'] or spec.get('contest_id') != contest['id']:
        raise ValueError('The original source is assigned to a different problem or contest UUID.')
    member = matches[0]
    if editorial:
        from corpus.sources.archived_usaco_editorials import native_article
        if spec['file'] != analysis_file(config, division, member['native_task_code']):
            raise ValueError('The original analysis filename names a different native task.')
        if member['native_task_code'] in config.get('held_editorials', []):
            raise ValueError('This damaged native analysis requires a complete independently bound alternative source.')
        literal_profile = None
        if config['native_header'] == 'cow1':
            from corpus.sources.native_corpus_literals import profile
            literal_profile = profile(member['native_task_code'], config.get('literal_profile_namespace'))
        article, context = native_article(body, year, label, member['native_task_code'],
            header_profile=config['native_header'], literal_profile=literal_profile)
        for image in context['excluded_native_header_images']:
            native = posixpath.normpath(posixpath.join(posixpath.dirname(spec['file']), image['attributes']['src']))
            if native not in files:
                raise ValueError('The original release lost a reviewed native header image.')
            image.update(native_image_bytes_retained=True, native_archive_member=native,
                         native_image_sha256=digest(files[native]))
            image['context'] = 'Original header before the analysis; exact member bytes retained in the complete native ZIP.'
        mode = 'body h2 through body end; complete original analysis, prose and code'
    else:
        literal_profile = None
        if spec['file'] != packet_file(config, division):
            raise ValueError('The original statement requires the complete native task packet.')
        article = soup.new_tag('article', attrs={'class': 'usaco-release-statement'})
        selected_pre = soup.new_tag('pre', attrs=dict(pre.attrs))
        for node in literal_range(pre, 0, len(prefix)) + literal_range(pre, member['text_start'], member['text_end']):
            selected_pre.append(node)
        article.append(selected_pre)
        # The two literal source ranges meet as adjacent text nodes. HTML
        # reparsing coalesces them; normalize that DOM boundary without changing
        # a source character, tab or newline before recording its signature.
        article.smooth()
        context = {'native_document_title': soup.title.get_text(' ', strip=True),
            'native_range_DOM_sha256': digest(json.dumps(signature(article), ensure_ascii=False)),
            'native_contest_prefix_text_sha256': digest(prefix),
            'native_contest_scoring_instructions_preserved': True,
            'preformatted_text_sha256': [digest(selected_pre.get_text())],
            'native_figure_tags': [str(i) for i in selected_pre.select('img')],
            'native_publication_body_attributes': soup.body.attrs,
            'header_context_retained_in_complete_archive': True}
        expected_images = config.get('problem_figures', {}).get(member['native_task_code'], [])
        if ((config.get('statement_packet_profile') and [i['src'] for i in selected_pre.select('img')] != expected_images)
                or (not config.get('statement_packet_profile') and
                    bool(selected_pre.select('img')) != (member['native_task_code'] == 'rotation'))):
            raise ValueError('The original diagrams were assigned to the wrong problem.')
        mode = 'native pre; full contest prefix and exact problem-number-to-next-problem range'
    review = spec['archive_review']
    if (review.get('version') != 1 or review.get('source_sha256') != digest(body)
            or review.get('context') != context or not review.get('review_note')):
        raise ValueError('The complete native text, scoring, author, code or figure placement differs from its source review.')
    attachments, attachment_bytes = [], {}
    code = member['native_task_code']
    statement_text = pre.get_text()[member['text_start']:member['text_end']]
    if code in ('scrab', 'coggle'):
        from corpus.sources.native_scrabble_data import link_dictionary
        if code == 'scrab':
            from corpus.sources.native_scrabble_data import required_data
        else:
            from corpus.sources.native_coggle_data import required_data
        attachments, attachment_bytes = required_data(files, review.get('required_data_review', {}),
            statement=not editorial, statement_text=statement_text)
        if not editorial:
            link_dictionary(article, attachments[0])
    elif code == 'cgame':
        from corpus.sources.native_cgame_data import required_data, link_available_carrier, UNRESOLVED_ISSUE
        attachments, attachment_bytes = required_data(files, review.get('required_data_review', {}),
            statement=not editorial, statement_text=statement_text)
        if not editorial:
            if UNRESOLVED_ISSUE not in spec.get('issues', []):
                raise ValueError('The unrecovered original output-only download must remain a statement completeness issue.')
            link_available_carrier(article, attachments[0])
    elif re.search(r'\bdict\.txt\b', article.get_text()):
        raise ValueError('A required native dictionary needs an explicit dependent-file profile.')
    assets, asset_bytes = [], {}
    for ordinal, image in enumerate(article.select('img'), 1):
        path = posixpath.normpath(posixpath.join(posixpath.dirname(spec['file']), image['src']))
        data = files[path]
        with Image.open(BytesIO(data)) as native:
            allowed_modes = ('RGB', 'L') if config.get('statement_packet_profile') else ('RGB',)
            if (native.format != 'JPEG' or native.mode not in allowed_modes or native.info.get('icc_profile')
                    or native.getexif().get(274, 1) != 1 or getattr(native, 'n_frames', 1) != 1):
                raise ValueError('An original figure needs a reviewed native color/alpha/orientation profile.')
            asset = {'kind': 'image', 'path': '../assets/' + digest(data) + '.jpg', 'sha256': digest(data),
                'source_url': spec['archive']['url'] + '#' + path, 'retrieved_url': spec['archive']['retrieved_url'] + '#' + path,
                'locator': {'archive_member': path, 'ordinal': ordinal, 'literal_src': image['src']},
                'alt': image.get('alt', ''), 'native_format': native.format,
                'native_width': native.width, 'native_height': native.height,
                'native_RGB_sha256': digest(native.tobytes()), 'native_RGBA_sha256': digest(native.convert('RGBA').tobytes())}
            if config.get('statement_packet_profile'):
                asset['native_color_mode'] = native.mode
                asset['native_RGB_sha256'] = digest(native.convert('RGB').tobytes())
        image['src'] = asset['path']
        assets.append(asset)
        asset_bytes[asset['path']] = data
    markdown = literal_markdown([article])
    parsed = BeautifulSoup(markdown, 'html5lib').select_one('.qoj-native-source')
    binding = {'version': 2, 'archive_format': FORMAT, 'archive': spec['archive'], 'file': spec['file'],
        'identity_context': spec['identity_context'], 'archive_review': review, 'review_note': spec['review_note'],
        'source_path': spec['source_path'], 'source_sha256': digest(body),
        'source_url': spec['archive']['url'] + '#' + quote(spec['file'], safe='/'),
        'catalog_problem_id': problem['id'], 'contest_id': contest['id'], 'native_problem_id': member['native_task_code'],
        'native_complete_lineup': lineup, 'canonical_judge_url': problem['link'].get('qoj'),
        'native_DOM_sha256': digest(json.dumps([signature(article)], ensure_ascii=False)),
        'native_formulas': [], 'images': assets, 'attachments': attachments,
        'task_mode': config.get('task_modes', {}).get(code, 'batch'),
        'source_status': 'archived-original-text', 'native_source_context': context,
        'native_source_hosting_not_inferred_from_archive_host': True}
    locator = {'archive_member': spec['file'], 'native_problem_number': member['native_number'],
        'native_task_code': member['native_task_code'], 'selector': mode}
    lowered_html = markdown
    if attachments and not editorial:
        lowered = BeautifulSoup(markdown, 'html5lib').select_one('.qoj-native-source')
        for link in lowered.select('a[href]'):
            if link['href'] == attachments[0]['path']:
                link['href'] = attachments[0]['url']
        lowered_html = literal_markdown(lowered.find_all(recursive=False))
    native_parts = [BeautifulSoup(lowered_html, 'html5lib').select_one('.qoj-native-source')]
    selection = {'body': body, 'markdown': markdown, 'lowered_html': lowered_html, 'native_parts': native_parts,
        'parts': [article], 'visible_text': parsed.get_text(), 'binding': binding, 'locator': locator,
        'assets': assets, 'asset_bytes': asset_bytes, 'attachment_bytes': attachment_bytes, 'source_family': ARCHIVE_FAMILY}
    if literal_profile is not None:
        from corpus.sources.native_corpus_literals import visible_text
        selection['native_literal_profile'] = literal_profile
        selection['visible_text'] = visible_text(parsed)
        if literal_profile['inline_subscripts']:
            geometry_spec = review.get('literal_geometry_review', {})
            geometry_body = input_path(output, geometry_spec['path']).read_bytes()
            geometry = json.loads(geometry_body)
            from corpus.sources.qoj_corpus_statements import CSS
            if (digest(geometry_body) != geometry_spec.get('sha256') or not geometry_spec.get('review_note')
                    or geometry.get('native_source_sha256') != digest(body)
                    or geometry.get('native_Markdown_sha256') != digest(markdown)
                    or geometry.get('source_CSS_sha256') != digest(CSS)
                    or not geometry.get('source_only_measurement_no_PDF_coordinates_used')
                    or not geometry.get('before_and_after_baselines_equal')):
                raise ValueError('The inline subscript differs from its independent native source/CSS geometry review.')
            selection['native_subscript_geometry'] = geometry
    return selection


def statement(output, spec, problem, contest, contests, problems):
    return content(output, spec, problem, contest, problems)


def editorial(output, spec, problem, memberships, contests, problems):
    if (spec.get('binding_format') != FORMAT or spec.get('kind') is not None
            or spec.get('role') != 'editorial' or spec.get('language') != 'en'
            or spec.get('judge_url') != problem['link'].get('qoj')
            or spec.get('contest_id') not in {m['contest_id'] for m in memberships}):
        raise ValueError('The native analysis requires its exact role, language, catalog task and unknown publication classification.')
    selected = content(output, spec, problem, contests[spec['contest_id']], problems, editorial=True)
    selected['source'] = {'url': selected['binding']['source_url'], 'language': 'en', 'material_id': None,
        'archive_id': None, 'source_sha256': digest(selected['body']), 'method': 'html', 'scope': 'problem',
        'contest_id': spec['contest_id'], 'locator': selected['locator'], 'editorial_kind': None,
        'judge_url': spec['judge_url'], 'source_family': 'archived-usaco-html',
        'publication_binding': selected['binding'], 'source_context': selected['binding']['native_source_context'],
        'native_author_credit': selected['binding']['native_source_context']['native_headings'][1],
        'original_publisher_hosting_and_official_classification_not_established_by_mirror': True}
    return selected


def verify_native_jpegs(document, selected):
    """Prove native JPEG DCT bytes and compare pixels with the native PDF decoder."""
    assets = selected['assets']
    if not assets:
        return selected, {'original_JPEG_DCT_streams_byte_checked': 0}
    if len(document) != 1:
        raise ValueError('The original JPEG profile requires one uninterrupted source page.')
    images = document[0].get_image_info(xrefs=True)
    if len(images) != len(assets):
        raise ValueError('An original JPEG placement was added or lost.')
    comparison = []
    grayscale = 0
    for asset, item in zip(assets, images, strict=True):
        body = selected['asset_bytes'][asset['path']]
        xref = item['xref']
        if (asset['native_format'] != 'JPEG' or digest(body) != asset['sha256'] or not xref
                or document.xref_get_key(xref, 'Filter') != ('name', '/DCTDecode')
                or document.xref_stream_raw(xref) != body):
            raise ValueError('The PDF changed or recompressed an original native JPEG DCT stream.')
        if any(document.xref_get_key(xref, key)[0] != 'null' for key in ('SMask', 'Mask', 'Decode', 'Matte')):
            raise ValueError('The original JPEG acquired an unreviewed pixel transformation.')
        # Decode the retained native file independently. This is not a pixel
        # fingerprint learned from the generated PDF, and tolerates no errors.
        native, actual = fitz.Pixmap(body), fitz.Pixmap(document, xref)
        components = {'RGB': 3, 'L': 1}.get(asset.get('native_color_mode', 'RGB'))
        if (not components or native.alpha or actual.alpha or native.n != components or actual.n != components
                or (native.width, native.height) != (asset['native_width'], asset['native_height'])
                or (actual.width, actual.height) != (native.width, native.height)
                or native.samples != actual.samples):
            raise ValueError('The PDF changed the decoded original native JPEG pixels.')
        if components == 1:
            if document.xref_get_key(xref, 'ColorSpace') != ('name', '/DeviceGray'):
                raise ValueError('The original grayscale JPEG acquired an unreviewed color space.')
            grayscale += 1
            source_rgb = fitz.Pixmap(fitz.csRGB, native)
        else:
            source_rgb = native
        comparison.append({**asset, 'native_RGB_sha256': digest(source_rgb.samples)})
    proof = {
        'original_JPEG_DCT_streams_byte_checked': len(assets),
        'native_JPEG_same_decoder_RGB_pixels_exact': True,
        'Pillow_native_RGB_fingerprints_preserved_separately': True,
    }
    if grayscale:
        proof.update(original_grayscale_JPEG_placements_checked=grayscale,
            native_grayscale_samples_and_DeviceGray_preserved=True)
    return {**selected, 'assets': comparison}, proof


def verify_statement_grid(document, selected):
    """Check native literal columns/blank lines and image interruptions in the PDF."""
    from corpus.sources.classic_bzoj_corpus_statements import visible

    pre = BeautifulSoup(selected['markdown'], 'html5lib').pre
    text = pre.get_text()
    image_rows = []
    if pre.select('br,center'):
        # BR is an explicit source line break even though textContent omits it.
        # CENTER only wraps native figures here; its extra block height is
        # checked as an image interruption, never an excuse for lost text rows.
        chunks = []
        for node in pre.descendants:
            if isinstance(node, Comment):
                continue
            if isinstance(node, NavigableString):
                chunks.append(str(node))
            elif node.name == 'br':
                chunks.append('\n')
            elif node.name == 'img':
                image_rows.append(''.join(chunks).count('\n'))
        text = ''.join(chunks)
    else:
        before = ''
        for node in pre.descendants:
            if isinstance(node, NavigableString):
                before += str(node)
            elif node.name == 'img':
                image_rows.append(before.count('\n'))
    expected = [(row, col, c) for row, line in enumerate(text.expandtabs(8).splitlines())
                for col, c in enumerate(line) if not c.isspace()]
    actual = []
    for block in document[0].get_text('rawdict')['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                for char in span['chars']:
                    actual.extend((c, char['origin'], span['size']) for c in visible(char['c']))
    if ''.join(c for _, _, c in expected) != ''.join(c for c, _, _ in actual):
        raise ValueError('The original literal statement PDF changed its source characters.')
    points = [(r, c, xy[0], xy[1], size) for (r, c, _), (_, xy, size) in zip(expected, actual, strict=True)]
    widths = [(b[2] - a[2]) / (b[1] - a[1]) for a, b in zip(points, points[1:])
              if a[0] == b[0] and b[1] > a[1]]
    width = median(widths)
    left = median(x - col * width for _, col, x, _, _ in points)
    by_row = {}
    for row, _, _, y, _ in points:
        by_row.setdefault(row, []).append(y)
    if any(abs(size - 10) > .03 or abs(x - left - col * width) > .08
           or abs(y - median(by_row[row])) > .08 for row, col, x, y, size in points):
        raise ValueError('The original statement PDF changed source columns, spaces or font grid.')
    rows = sorted((r, median(ys)) for r, ys in by_row.items())
    for a, b in zip(rows, rows[1:]):
        image_gap = any(a[0] < row < b[0] for row in image_rows)
        delta = b[1] - a[1]
        if not image_gap and (round(delta / 13.5) != b[0] - a[0]
                or abs(delta - 13.5 * (b[0] - a[0])) > .7501):
            raise ValueError('The original statement PDF lost a native row or blank line.')
    images = document[0].get_image_info(xrefs=True)
    if len(images) != len(image_rows):
        raise ValueError('The original statement lost a native image line interruption.')
    for row, image in zip(image_rows, images, strict=True):
        previous = max(y for r, y in rows if r < row)
        following = min(y for r, y in rows if r > row)
        box = fitz.Rect(image['bbox'])
        if box.y0 < previous - .1 or box.y1 > following + .1:
            raise ValueError('The original statement figure moved outside its native prose interval.')
    return {'native_literal_statement_grid_characters_checked': len(expected),
        'native_literal_statement_source_rows_checked': len(rows),
        'native_figure_prose_intervals_checked': len(images),
        'native_statement_source_columns_rows_and_nonimage_blank_lines_exact': True}
