"""Dispatch explicit native required-file profiles while retaining legacy behavior."""
from corpus.sources import native_cgame_data,native_scrabble_data


def _handler(selected):
    records=selected['binding'].get('attachments',[])
    known=native_scrabble_data.DICTIONARY_PROFILES|{native_cgame_data.PROFILE}
    if any(a.get('kind')=='required-data' and str(a.get('profile','')).startswith('usaco-')
           and a['profile'] not in known for a in records):
        raise ValueError('An unreviewed native required-data profile cannot be silently omitted.')
    dictionary=any(a.get('profile') in native_scrabble_data.DICTIONARY_PROFILES for a in records)
    carrier=any(a.get('profile')==native_cgame_data.PROFILE for a in records)
    if dictionary and carrier:
        raise ValueError('Mixed native required-file families need an explicit joint source review.')
    return native_cgame_data if carrier else native_scrabble_data


def embed_required_data(pdf,selected):
    return _handler(selected).embed_required_data(pdf,selected)


def verify_required_data(document,selected):
    return _handler(selected).verify_required_data(document,selected)
