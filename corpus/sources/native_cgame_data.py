"""Preserve native output-only inputs without claiming a missing download is recovered."""
import copy
from functools import lru_cache
from io import BytesIO
import re
from zipfile import ZipFile

import fitz

from corpus.sources.classic_bzoj_corpus_statements import digest
from corpus.sources.native_scrabble_data import PDF_MARKER

PROFILE='usaco-feb08-cgame-native-carrier-v1'
CARRIER='feb08/testdata/08feb.zip'
CARRIER_SHA='4ac7172adb1b7e92d01872e4597cce04bead8299b1da0bcd191e0ab5d33073d6'
URL='http://ace.delos.com/cgame.zip'
UNRESOLVED_ISSUE=('The original linked cgame.zip has not been recovered. The exact native release '
    'carrier retains ten input cases; completeness against the originally linked download remains unverified.')


@lru_cache(maxsize=2)
def _verified_carrier(body):
    if digest(body)!=CARRIER_SHA:
        raise ValueError('The original FEB08 data carrier changed.')
    with ZipFile(BytesIO(body)) as archive:
        entries=archive.infolist()
        if len(entries)!=204 or len({e.filename for e in entries})!=204:
            raise ValueError('The original FEB08 native data lineup changed.')
        names={e.filename for e in entries if re.fullmatch(r'cgame\.\d+\.(?:in|out)',e.filename)}
        if names!={f'cgame.{i}.{suffix}' for i in range(1,11) for suffix in ('in','out')}:
            raise ValueError('The retained native output-only case set is incomplete.')
        cases=[]
        for i in range(1,11):
            name=f'cgame.{i}.in';source=archive.read(name);empty=archive.read(f'cgame.{i}.out')
            values=list(map(int,source.split()));case_id,n=values[:2]
            if case_id!=i or not 2<=n<=50000 or len(values)!=2*n or any(not 0<=v<=1000000 for v in values[2:]) or empty:
                raise ValueError('A native output-only input/header/bound or empty output placeholder differs.')
            cases.append({'number':i,'native_case_id':case_id,'cows':n,'input_member':name,
                'input_sha256':digest(source),'input_crc32':f'{archive.getinfo(name).CRC:08x}',
                'empty_output_placeholder_member':f'cgame.{i}.out','empty_output_placeholder_sha256':digest(empty)})
        review={'version':1,'profile':PROFILE,'carrier_member':CARRIER,'carrier_sha256':CARRIER_SHA,
            'available_native_case_ids':list(range(1,11)),'original_required_download_url':URL,
            'original_required_download_recovered':False,
            'native_statement_case_ID_upper_bound':25,'case_count_not_inferred_from_case_ID_bound':True}
        return review,cases


def carrier_source(body):
    review,cases=_verified_carrier(body)
    return copy.deepcopy(review),copy.deepcopy(cases)


def required_data(files,review,*,statement,statement_text):
    body=files[CARRIER];expected,cases=carrier_source(body)
    if {k:v for k,v in review.items() if k!='review_note'}!=expected or not review.get('review_note'):
        raise ValueError('Cow Game requires its explicit available-carrier versus missing-download review.')
    text=' '.join(statement_text.split())
    if 'This is an output-only problem.' not in text or 'CASE (1 <= CASE <= 25)' not in text or 'Input data are in a zip file.' not in text:
        raise ValueError('The native output-only mode, case-ID bounds or required-download protocol changed.')
    path='../attachments/'+CARRIER_SHA+'.zip'
    record={**review,'kind':'required-data','path':path,'sha256':CARRIER_SHA,
        'url':URL,'native_runtime_filename':'08feb.zip','native_original_download_filename':'cgame.zip',
        'native_link_placements':1 if statement else 0,'cases':cases,
        'available_carrier_is_a_separately_identified_source_version':True}
    return [record],{path:body}


def link_available_carrier(article,record):
    links=article.select('a[href]');matches=[a for a in links if a['href']==URL]
    if len(matches)!=1 or matches[0].get_text()!='zip file':
        raise ValueError('The original output-only download label/link needs explicit review.')
    matches[0]['href']=record['path'];matches[0]['download']='08feb.zip'


def embed_required_data(pdf,selected):
    records=[a for a in selected['binding'].get('attachments',[]) if a.get('profile')==PROFILE]
    if not records:return pdf,{}
    if len(records)!=1:raise ValueError('Ambiguous native output-only data carrier.')
    record=records[0];body=selected['attachment_bytes'][record['path']]
    if digest(body)!=CARRIER_SHA:raise ValueError('The output-only carrier bytes changed.')
    name='08feb.zip'
    with fitz.open(stream=pdf) as doc:
        before=[p.get_pixmap(alpha=False).samples for p in doc]
        if name in doc.embfile_names():
            if doc.embfile_get(name)!=body:raise ValueError('The PDF contains a different native input carrier.')
            result=pdf
        else:
            doc.embfile_add(name,body,filename=name,desc=PDF_MARKER+PROFILE+
                '; exact native release carrier, ten inputs; original cgame.zip download unrecovered')
            result=doc.tobytes(garbage=0,deflate=False,no_new_id=True)
    with fitz.open(stream=result) as doc:
        if [p.get_pixmap(alpha=False).samples for p in doc]!=before:
            raise ValueError('Embedding native output-only data changed original page pixels.')
    return result,{'available_native_output_only_carrier_embedded':True,
        'available_native_input_cases':10,'original_required_download_recovered':False,
        'embedding_leaves_page_pixels_unchanged':True}


def verify_required_data(document,selected):
    records=[a for a in selected['binding'].get('attachments',[]) if a.get('profile')==PROFILE]
    if not records:return {}
    if (len(records)!=1 or set(document.embfile_names())!={'08feb.zip'}
            or digest(document.embfile_get('08feb.zip'))!=CARRIER_SHA
            or not document.embfile_info('08feb.zip')['description'].startswith(PDF_MARKER+PROFILE)):
        raise ValueError('The PDF lost or changed the available native output-only input carrier.')
    return {'available_native_output_only_input_cases_byte_checked':10,
        'available_native_carrier_sha256':CARRIER_SHA,'original_required_download_recovered':False}
