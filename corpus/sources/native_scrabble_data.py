"""Bind native USACO dictionary data and keep the exact required file in PDFs."""

from collections import Counter
import copy
from functools import lru_cache
from io import BytesIO
import re
from zipfile import ZipFile

from bs4 import BeautifulSoup, NavigableString
import fitz

from corpus.sources.classic_bzoj_corpus_statements import digest

PROFILE = 'usaco-jan09-scrabble-dictionary-v1'
DICTIONARY_PROFILES = {PROFILE, 'usaco-feb09-coggle-dictionary-v1'}
URL = 'http://ace.delos.com/usaco/dict.txt'
CARRIER = '09jan/jan/testdata/alljan09.zip'
CARRIER_SHA = '26c8b01ae47452524396fcbd99f69af07f6029b6292c4aace6d70ed3f5b2ac24'
DICTIONARY_SHA = 'a1f8496ad2858854486000cbe12b2a6697d54cf7d4d29b81c54779650f04e4a9'
PDF_MARKER = 'source-required-data-v1:'


@lru_cache(maxsize=2)
def _verified_dictionary_source(carrier):
    if digest(carrier) != CARRIER_SHA:
        raise ValueError('The native Scrabble carrier differs from its complete pinned source ZIP.')
    with ZipFile(BytesIO(carrier)) as archive:
        entries = archive.infolist()
        if len(entries) != 187 or len({i.filename for i in entries}) != 187:
            raise ValueError('The native Scrabble carrier member set changed.')
        body = archive.read('scrab.dict.txt')
        words = body.decode('ascii').splitlines()
        if (digest(body) != DICTIONARY_SHA or len(words) != 24830 or len(set(words)) != 24830
                or words != sorted(words) or max(map(len, words)) != 20
                or any(not re.fullmatch('[A-Z]+', word) for word in words)):
            raise ValueError('The required Scrabble dictionary bytes, order or native word set changed.')
        values = {c: score for score, letters in [(1, 'AEILNORSTU'), (2, 'DG'), (3, 'BCMP'),
                  (4, 'FHVWY'), (5, 'K'), (8, 'JX'), (10, 'QZ')] for c in letters}
        counts = [(word, Counter(word)) for word in words]
        cases = []
        for number in range(1, 11):
            name = f'scrab.{number}.in'
            input_body = archive.read(name)
            output_name = f'scrab.{number}.out'
            output_body = archive.read(output_name)
            tokens = input_body.decode('ascii').split()
            letters = ''.join(tokens[1:]); available = Counter(letters)
            if len(letters) != int(tokens[0]) or not 3 <= len(letters) <= 20 or available['#'] > 2:
                raise ValueError('The native dictionary carrier has an inconsistent Scrabble case.')
            best, best_score = None, -1
            for word, count in counts:
                if sum(max(0, amount - available[c]) for c, amount in count.items()) > available['#']:
                    continue
                score = sum(values[c] * min(amount, available[c]) for c, amount in count.items())
                if score > best_score:
                    best, best_score = word, score
            if best != output_body.decode('ascii').strip():
                raise ValueError('The exact dictionary does not reproduce all native case answers and alphabetical ties.')
            cases.append({'number': number, 'input_member': name, 'output_member': output_name,
                'input_sha256': digest(input_body), 'output_sha256': digest(output_body),
                'input_crc32': f'{archive.getinfo(name).CRC:08x}',
                'output_crc32': f'{archive.getinfo(output_name).CRC:08x}',
                'blank_tiles': available['#'], 'native_answer': best, 'score': best_score})
        review = {'version': 1, 'profile': PROFILE, 'carrier_member': CARRIER,
            'carrier_sha256': CARRIER_SHA, 'native_dictionary_member': 'scrab.dict.txt',
            'native_runtime_filename': 'dict.txt', 'dictionary_sha256': DICTIONARY_SHA,
            'dictionary_words': 24830, 'native_cases_reproduced': 10}
        return body, review, cases


def dictionary_source(carrier):
    body, review, cases = _verified_dictionary_source(carrier)
    return body, copy.deepcopy(review), copy.deepcopy(cases)


def required_data(files, review, *, statement, statement_text):
    carrier = files[CARRIER]
    body, expected, cases = dictionary_source(carrier)
    if ({k: v for k, v in review.items() if k != 'review_note'} != expected or not review.get('review_note')):
        raise ValueError('Scrabble requires its explicitly reviewed exact native dictionary/carrier binding.')
    native_text = ' '.join(statement_text.split())
    if 'Only three of the test data inputs will contain one or more blanks.' not in native_text:
        raise ValueError('The published Scrabble blank-case claim needs an explicit source-version review.')
    blank_cases = [case['number'] for case in cases if case['blank_tiles']]
    if len(blank_cases) != 3:
        raise ValueError('The retained Scrabble carrier differs from its native published blank-case count.')
    path = '../attachments/' + DICTIONARY_SHA + '.txt'
    carrier_path = '../attachments/' + CARRIER_SHA + '.zip'
    attachment = {**review, 'kind': 'required-data', 'path': path, 'sha256': DICTIONARY_SHA,
        'url': URL, 'native_link_placements': 1 if statement else 0,
        'carrier_path': carrier_path, 'cases': cases,
        'original_native_filename_aliases': ['scrab.dict.txt', 'dict.txt'],
        'dictionary_order_bytes_and_native_case_answers_preserved': True,
        'native_statement_blank_case_claim': 3, 'native_carrier_blank_cases': blank_cases,
        'source_version_note': 'The original statement specifies three blank-containing tests; retained native cases 8, 9 and 10 agree. Statement and data bytes are preserved as published.'}
    return [attachment], {path: body, carrier_path: carrier}


def link_dictionary(article, attachment):
    matches = [n for n in article.descendants if isinstance(n, NavigableString) and URL in str(n)]
    if len(matches) != 1 or str(matches[0]).count(URL) != 1:
        raise ValueError('The original native dictionary URL is missing or ambiguous.')
    node = matches[0];before, _, after = str(node).partition(URL)
    if node.parent.name == 'a':
        anchor = node.parent
        if anchor.attrs != {'href': URL} or len(anchor.contents) != 1 or anchor.get_text() != URL:
            raise ValueError('The original native dictionary anchor needs its exact link-attribute review.')
        # Preserve the native anchor presentation; avoid nested anchors and
        # retain the original blue/underlined link where the source had one.
        anchor['href'] = attachment['path']; anchor['download'] = 'dict.txt'
        return
    soup = BeautifulSoup('', 'html5lib')
    anchor = soup.new_tag('a', href=attachment['path'], download='dict.txt',
                          style='color:inherit;text-decoration:none')
    anchor.string = URL
    left = NavigableString(before);node.replace_with(left)
    left.insert_after(anchor);anchor.insert_after(NavigableString(after))


def embed_required_data(pdf, selected):
    attachments = selected['binding'].get('attachments', [])
    required = [a for a in attachments if a.get('profile') in DICTIONARY_PROFILES]
    if not required:
        return pdf, {}
    if len(required) != 1:
        raise ValueError('The native required-dictionary binding is ambiguous.')
    record = required[0];body = selected['attachment_bytes'][record['path']]
    with fitz.open(stream=pdf) as document:
        if len(document) != 1:
            raise ValueError('Native required-data embedding expects one uninterrupted problem page.')
        before = document[0].get_pixmap(alpha=False).samples
        changed = False
        if 'dict.txt' in document.embfile_names():
            if document.embfile_get('dict.txt') != body:
                raise ValueError('A PDF contains a different required dictionary.')
        else:
            document.embfile_add('dict.txt', body, filename='dict.txt',
                desc=PDF_MARKER + record['profile'] + '; original member ' +
                    record['native_dictionary_member'] + ', runtime dict.txt')
            changed = True
        if record['native_link_placements']:
            links = [l for l in document[0].get_links() if l.get('uri') == URL]
            if not links:
                boxes = document[0].search_for(URL)
                if len(boxes) != 1:
                    raise ValueError('The required-file link cannot identify its original printed URL.')
                document[0].insert_link({'kind': fitz.LINK_URI, 'from': boxes[0], 'uri': URL})
                changed = True
            elif len(links) != 1:
                raise ValueError('The native dictionary link is duplicated.')
        result = document.tobytes(garbage=0, deflate=False, no_new_id=True) if changed else pdf
    with fitz.open(stream=result) as document:
        if document[0].get_pixmap(alpha=False).samples != before:
            raise ValueError('Embedding the dictionary or linking its printed URL changed page pixels.')
    return result, {'required_dictionary_embedded': True,
        'required_dictionary_bytes': len(body), 'embedding_and_linking_leave_page_pixels_unchanged': True}


def verify_required_data(document, selected):
    required = [a for a in selected['binding'].get('attachments', []) if a.get('profile') in DICTIONARY_PROFILES]
    if not required:
        return {}
    if (len(required) != 1 or set(document.embfile_names()) != {'dict.txt'}
            or digest(document.embfile_get('dict.txt')) != DICTIONARY_SHA
            or not (document.embfile_info('dict.txt').get('description') or '').startswith(PDF_MARKER + required[0]['profile'])):
        raise ValueError('The native PDF lost or changed its required dictionary attachment.')
    return {'native_required_dictionary_file_byte_checked': True,
        'native_required_dictionary_words': 24830,
        'native_dictionary_cases_reproduced': required[0]['native_cases_reproduced']}


def copy_required_data(target, source):
    """Keep required source data in assembled contest PDFs, without launch actions."""
    for name in source.embfile_names():
        info = source.embfile_info(name)
        if not (info.get('description') or '').startswith(PDF_MARKER):
            continue
        data = source.embfile_get(name)
        if name in target.embfile_names():
            if target.embfile_get(name) != data:
                raise ValueError('Conflicting required source filenames need an explicit contest naming review.')
            continue
        xref = target.embfile_add(name, data, filename=info['filename'],
            ufilename=info['ufilename'], desc=info['description'])
        # PyMuPDF otherwise stamps every copy with the current clock, making
        # independently assembled identical contest packets differ in bytes.
        for field, key in (('creationDate', 'CreationDate'), ('modDate', 'ModDate')):
            value = info.get(field)
            target.xref_set_key(xref, 'Params/' + key, fitz.get_pdf_str(value) if value else 'null')
