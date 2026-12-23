"""Explicit source ownership and native TeX dialect for NWERC 2024 editorials."""
import re
import unicodedata

from scripts.problem_corpus_widget_slides import inspect_source

CONTEST = 'c905d42f-70f1-5cbc-ba2e-4a5cecc82aa1'
ORIGINAL_SHA256 = '38aa4b32b21636bab6e064b2e89af76a5f0b9f5a0621c2c11d5e47072e03b99f'
ARCHIVE_SHA256 = 'bff8ab65857deb7896c09149d7dc022105baec6219205d9f1c2883e01dc1ad37'
RUNS = [('A', 4, 4), ('J', 5, 7), ('E', 8, 8), ('L', 9, 10),
        ('D', 11, 12), ('F', 13, 13), ('K', 14, 15), ('H', 16, 18),
        ('C', 19, 21), ('M', 22, 23), ('B', 24, 27), ('I', 28, 30), ('G', 31, 32)]
CONTEXT = {1: 'NWERC 2024', 2: 'The NWERC 2024 Jury',
           3: 'Big thanks to our proofreaders and test solvers',
           33: 'Language stats', 34: 'Random facts'}


def identity(title):
    # The publisher YAML uses a straight apostrophe for I; printed title is kept.
    return ' '.join(unicodedata.normalize('NFKC', title).replace('’', "'").split())


def propose_native(document, members, titles, year, *, continuation_aliases=None):
    if str(year) != '2024' or len(document) != 34 or continuation_aliases:
        raise ValueError('This reviewed native profile covers NWERC 2024 only.')
    by_index = {row['index']: row['problemId'] for row in members}
    if len(members) != 13 or set(by_index) != set('ABCDEFGHIJKLM'):
        raise ValueError('The complete publisher problem lineup is required.')
    inspect_source(document)
    for number, heading in CONTEXT.items():
        if document[number-1].get_text().splitlines()[0] != heading:
            raise ValueError('A shared credit or general statistics page changed.')
    mapping = {}; audit = []
    for index, first, last in RUNS:
        pid = by_index[index]
        expected_titles = {identity(title) for title in titles[pid]}
        native_title = None
        for number in range(first, last+1):
            lines = document[number-1].get_text().splitlines()
            match = re.fullmatch(index + r': (.+)', lines[0])
            if not match or identity(match[1]) not in expected_titles or not lines[1].startswith('Problem author: '):
                raise ValueError('A native task title, publisher label or author heading changed.')
            if native_title is not None and native_title != match[1]:
                raise ValueError('A native frame changed owners within its contiguous run.')
            native_title = match[1]
            audit.append({'page': number, 'problem_id': pid, 'index': index, 'title': native_title,
                          'author_heading': lines[1]})
        mapping[pid] = {'pages': [first, last], 'context_pages': [[1, 3]]}
    if sorted(row['page'] for row in audit) != list(range(4, 33)):
        raise ValueError('Native editorial body coverage is incomplete or duplicated.')
    return mapping, audit
