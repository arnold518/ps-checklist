"""Retain the complete Pearl Bracelet output-only input archive hierarchy."""

import hashlib
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import ZipFile


PROFILE = 'pearl-bracelet-inputs-v1'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pearl_inputs(body, spec, article):
    if spec.get('profile') != PROFILE or not spec.get('review_note'):
        raise ValueError('The output-only inputs need their explicit complete archive review.')
    tables = [table for table in article.select('table')
        if [th.get_text(' ', strip=True) for th in table.select('thead th')] == ['Case', '$M$', 'BEST']]
    if len(tables) != 1:
        raise ValueError('The output-only inputs lack the native historical scoring table.')
    rows = [[int(td.get_text()) for td in tr.select('td')] for tr in tables[0].select('tbody tr')]
    if (len(rows) != 15 or any(len(row) != 3 for row in rows)
            or [row[0] for row in rows] != list(range(1, 16))
            or any(not 2 <= row[1] <= 100 or row[2] <= 0 for row in rows)):
        raise ValueError('The output-only scoring table has missing or invalid case IDs, moduli or BEST values.')
    members, contents = [], {}

    def retain(archive, item, *, parent):
        if item.flag_bits & 1 or item.file_size > 20 * 1024 * 1024:
            raise ValueError('An encrypted or oversized output-only archive member needs separate review.')
        data = archive.read(item)  # The native ZIP CRC is checked by ZipFile.
        extension = PurePosixPath(item.filename).suffix
        path = '../attachments/' + sha(data) + extension
        members.append({'native_filename':item.filename, 'path':path, 'sha256':sha(data),
            'bytes':len(data), 'archive_member_CRC32':item.CRC, 'parent_archive_sha256':parent})
        contents[path] = data
        return data

    with ZipFile(BytesIO(body)) as outer:
        if sorted(outer.namelist()) != sorted([f'{i}.in' for i in range(1, 16)]
                + ['perlbrac_inputs.zip', 'README.txt']):
            raise ValueError('The public output-only archive has missing, duplicate or unreviewed members.')
        outer_data = {item.filename:retain(outer,item,parent=sha(body)) for item in outer.infolist()}
    nested_body = outer_data['perlbrac_inputs.zip']
    with ZipFile(BytesIO(nested_body)) as inner:
        if sorted(inner.namelist()) != sorted(f'perlbrac.{i}.in' for i in range(1, 16)):
            raise ValueError('The original named input archive has missing, duplicate or unreviewed cases.')
        inner_data = {item.filename:retain(inner,item,parent=sha(nested_body)) for item in inner.infolist()}
    mappings = []
    for case, modulus, best in rows:
        original, judge = f'perlbrac.{case}.in', f'{case}.in'
        expected = f'{case} {modulus}\n'.encode('ascii')
        if inner_data[original] != outer_data[judge] or outer_data[judge] != expected:
            raise ValueError('Native and current judge input bytes differ from their exact scoring-table case.')
        mappings.append({'case':case, 'M':modulus, 'historical_BEST':best,
            'native_filename':original, 'judge_filename':judge, 'answer_filename':f'{case}.ans',
            'sha256':sha(expected), 'bytes':len(expected)})
    readme = outer_data['README.txt'].decode('utf-8')
    for phrase in ('HOL09', '1.ans through 15.ans', '#FILE perlbrac CASE_NUMBER',
                   'floor(10 * sqrt(N / BEST))', 'capped at 10'):
        if phrase not in readme:
            raise ValueError('The public archive README lacks its native case mapping or scoring context.')
    path = '../attachments/' + sha(body) + '.zip'
    contents[path] = body
    return {'url':spec['url'], 'retrieved_url':spec['retrieved_url'], 'source_path':spec['source_path'],
        'path':path, 'sha256':sha(body), 'bytes':len(body), 'profile':PROFILE,
        'review_note':spec['review_note'], 'members':members, 'case_mapping':mappings,
        'original_nested_archive_sha256':sha(nested_body), 'native_README_text':readme,
        'native_archive_entries':32, 'input_cases':15,
        'all_original_and_judge_named_input_bytes_match':True,
        'README_release_and_printed_problem_credit_are_separate_native_contexts':True}, contents
