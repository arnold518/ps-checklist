"""Bind Coggle's original shared dictionary and independently replay native cases."""

import copy
from functools import lru_cache
from io import BytesIO
import re
from zipfile import ZipFile

from corpus.sources.classic_bzoj_corpus_statements import digest
from corpus.sources.native_scrabble_data import DICTIONARY_SHA, URL

PROFILE = 'usaco-feb09-coggle-dictionary-v1'
CARRIER = '09feb/feb/testdata/allfeb09.zip'
CARRIER_SHA = 'b03447efcdcfc44515c3db35d98342bcab7d5dc367d41dcb9689853fdb6101d4'


def matching_words(board, words):
    """Walk a dictionary trie with a distinct 25-bit set of used dice per path."""
    if len(board) != 25 or any(not re.fullmatch('[A-Z]', c) for c in board):
        raise ValueError('Coggle requires its native five-by-five uppercase letter board.')
    children = [{}]; terminal = [None]; remaining = [0]
    for word in words:
        node = 0; remaining[0] += 1
        for char in word:
            child = children[node].get(char)
            if child is None:
                child = len(children); children[node][char] = child
                children.append({}); terminal.append(None); remaining.append(0)
            node = child; remaining[node] += 1
        if terminal[node] is not None:
            raise ValueError('The native Coggle dictionary repeats a word.')
        terminal[node] = word
    neighbors = [[r * 5 + c for r in range(max(0, i // 5 - 1), min(5, i // 5 + 2))
                  for c in range(max(0, i % 5 - 1), min(5, i % 5 + 2)) if r * 5 + c != i]
                 for i in range(25)]
    found = set(); path = [0]

    def walk(position, node, used):
        child = children[node].get(board[position])
        if child is None or not remaining[child]:
            return
        path.append(child); used |= 1 << position
        word = terminal[child]
        if word is not None and word not in found:
            found.add(word)
            for ancestor in path:
                remaining[ancestor] -= 1
        if remaining[child]:
            for adjacent in neighbors[position]:
                if not used & (1 << adjacent):
                    walk(adjacent, child, used)
        path.pop()

    for position in range(25):
        walk(position, 0, 0)
    return sorted(found)


@lru_cache(maxsize=2)
def _verified_dictionary_source(carrier):
    if digest(carrier) != CARRIER_SHA:
        raise ValueError('The native Coggle data carrier changed.')
    with ZipFile(BytesIO(carrier)) as archive:
        entries = archive.infolist()
        if len(entries) != 209 or len({e.filename for e in entries}) != 209:
            raise ValueError('The native Coggle data member set changed.')
        body = archive.read('coggle.dict.txt'); words = body.decode('ascii').splitlines()
        if (digest(body) != DICTIONARY_SHA or len(words) != 24830 or len(set(words)) != 24830
                or words != sorted(words) or max(map(len, words)) != 20
                or any(not re.fullmatch('[A-Z]+', word) for word in words)):
            raise ValueError('The Coggle dictionary differs from its exact original word set/order/bytes.')
        case_names = {e.filename for e in entries if re.fullmatch(r'coggle\.\d+\.(?:in|out)', e.filename)}
        if case_names != {f'coggle.{i}.{suffix}' for i in range(1, 13) for suffix in ('in', 'out')}:
            raise ValueError('The original Coggle case lineup is incomplete.')
        cases = []
        for number in range(1, 13):
            source, answer = f'coggle.{number}.in', f'coggle.{number}.out'
            input_body, output_body = archive.read(source), archive.read(answer)
            board = input_body.decode('ascii').split()
            found = matching_words(board, words)
            if str(len(found)) != output_body.decode('ascii').strip():
                raise ValueError('The exact dictionary does not reproduce a native Coggle answer.')
            cases.append({'number':number, 'input_member':source, 'output_member':answer,
                'input_sha256':digest(input_body), 'output_sha256':digest(output_body),
                'input_crc32':f'{archive.getinfo(source).CRC:08x}',
                'output_crc32':f'{archive.getinfo(answer).CRC:08x}',
                'word_count':len(found), 'sorted_matching_words_sha256':digest('\n'.join(found)+'\n')})
        review = {'version':1, 'profile':PROFILE, 'carrier_member':CARRIER,
            'carrier_sha256':CARRIER_SHA, 'native_dictionary_member':'coggle.dict.txt',
            'native_runtime_filename':'dict.txt', 'dictionary_sha256':DICTIONARY_SHA,
            'dictionary_words':24830, 'native_cases_reproduced':12}
        return body, review, cases


def dictionary_source(carrier):
    body, review, cases = _verified_dictionary_source(carrier)
    return body, copy.deepcopy(review), copy.deepcopy(cases)


def required_data(files, review, *, statement, statement_text):
    carrier = files[CARRIER]; body, expected, cases = dictionary_source(carrier)
    if ({k:v for k,v in review.items() if k != 'review_note'} != expected or not review.get('review_note')):
        raise ValueError('Coggle requires its explicit native dictionary/carrier/case review.')
    words = ' '.join(statement_text.split())
    if ("Your program should read the dictionary from file dict.txt" not in words
            or 'fewer than 25,000 words' not in words or 'no longer than 20 characters' not in words
            or URL not in words):
        raise ValueError('The original Coggle dictionary requirement needs a source-version review.')
    path = '../attachments/' + DICTIONARY_SHA + '.txt'
    carrier_path = '../attachments/' + CARRIER_SHA + '.zip'
    record = {**review, 'kind':'required-data', 'path':path, 'sha256':DICTIONARY_SHA,
        'url':URL, 'native_link_placements':1 if statement else 0, 'carrier_path':carrier_path,
        'cases':cases, 'original_native_filename_aliases':['coggle.dict.txt','dict.txt'],
        'dictionary_order_bytes_and_native_case_answers_preserved':True,
        'same_dictionary_bytes_as_retained_native_JAN09_Scrabble':True}
    return [record], {path:body, carrier_path:carrier}
