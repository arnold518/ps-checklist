"""Bind archived original-site analyses and explicit literal-HTML source variants."""
import copy
import json
import re
from urllib.parse import urlsplit,urlunsplit

from bs4 import BeautifulSoup

from corpus.sources.archived_usaco_editorials import native_article,validate_content_review
from corpus.sources.classic_bzoj_corpus_statements import digest,input_path,signature
from corpus.sources.native_corpus_literals import visible_text
from corpus.sources.qoj_corpus_statements import literal_markdown
from corpus.sources.tjsct_corpus_statements import edition
from corpus.sources.usaco_snapshot_profiles import PROFILES

FORMAT='usaco-original-snapshot-html-v1'
FAMILY='archived-usaco-html'
HEADER_SHA='31145a11eb339912ef66530c7f0174c073270ef70f234f4c67ca6fd6b811f302'
HEADER_URL='http://ace.delos.com/usaco/cow1.jpg'
HEADER_SNAPSHOT='https://web.archive.org/web/20110709011708id_/'+HEADER_URL

def original_url(value):
    """Accept the archived original host's explicit default HTTP port alias."""
    parsed=urlsplit(value)
    if (parsed.scheme!='http' or parsed.hostname!='ace.delos.com' or parsed.port not in (None,80)
            or parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise ValueError('The original analysis host or source URL differs.')
    return urlunsplit(('http','ace.delos.com',parsed.path,'',''))

def replay_identity(value,expected,timestamp,*,raw):
    parsed=urlsplit(value)
    match=re.fullmatch(r'/web/(\d{14})(id_)?/(http://.+)',parsed.path)
    if (parsed.scheme not in ('http','https') or parsed.netloc!='web.archive.org'
            or parsed.query or parsed.fragment or not match or match[1]!=timestamp
            or bool(match[2])!=raw or original_url(match[3])!=expected):
        raise ValueError('The original-site replay timestamp, raw capture or target differs.')

def retained_bytes(output,record):
    body=input_path(output,record['path']).read_bytes()
    if digest(body)!=record['sha256']:
        raise ValueError('A retained original snapshot, source response or image changed.')
    return body

def literal_variant(body,profile,review):
    if (digest(body)!=profile['source_sha256'] or review.get('version')!=1
            or review.get('edits')!=profile['edits'] or not review.get('review_note')
            or review.get('source_sha256')!=profile['source_sha256']
            or review.get('variant_sha256')!=profile['variant_sha256']):
        raise ValueError('The explicitly reviewed original/literal-HTML source version differs.')
    converted=body
    for edit in profile['edits']:
        before,after=edit['before'].encode(),edit['after'].encode()
        offset=edit['original_byte_offset']
        if (not edit.get('reason') or not edit.get('only_existing_less_than_characters_escaped')
                or body[offset:offset+len(before)]!=before or converted.count(before)!=1
                or before!=after.replace(b'&lt;',b'<')):
            raise ValueError('A source edit adds or changes original prose, code, math or whitespace.')
        converted=converted.replace(before,after)
    if digest(converted)!=profile['variant_sha256']:
        raise ValueError('The explicit literal-HTML source variant changed.')
    reversed_body=converted
    for edit in reversed(profile['edits']):
        before,after=edit['before'].encode(),edit['after'].encode()
        if reversed_body.count(after)!=1:
            raise ValueError('The original source cannot be recovered unambiguously.')
        reversed_body=reversed_body.replace(after,before)
    if reversed_body!=body:
        raise ValueError('The literal-HTML variant no longer reverses to exact original bytes.')
    return converted

def selected(output,source,problem,memberships,contests,problems):
    from corpus.sources.usaco_release_zip import retained,publication,release,analysis_file

    profile=copy.deepcopy(PROFILES.get(problem['id']))
    if (not profile or source.get('binding_format')!=FORMAT or source.get('problem_id')!=problem['id']
            or source.get('kind') is not None or source.get('role')!='editorial'
            or source.get('language')!='en' or source.get('judge_url')!=problem['link'].get('qoj')
            or source.get('contest_id') not in {m['contest_id'] for m in memberships}
            or not source.get('review_note')):
        raise ValueError('The original snapshot needs its exact task, edition, role and reviewed source version.')
    contest=contests[source['contest_id']];year,label,division=edition(contest)
    native=source['native_publication'];config=release(native)
    files,_=retained(output,native)
    _,_,_,lineup=publication(output,native,contest,problems,files)
    members=[m for m in lineup if m['problem_id']==problem['id'] and m['native_task_code']==profile['code']]
    if len(members)!=1 or (year,label)!=(profile['year'],profile['label']):
        raise ValueError('The complete native lineup does not bind this exact original analysis.')
    saved=source['native_saved_analysis'];member=analysis_file(config,division,profile['code'])
    if (saved['file']!=member or files[member]!=retained_bytes(output,saved)
            or digest(files[member])!=profile['native_saved_source_sha256']):
        raise ValueError('The retained damaged native source differs from its original complete ZIP.')
    saved_url=re.search(rb'saved from url=\(\d+\)([^\s>]+)',files[member])
    if not saved_url or original_url(saved_url[1].decode('ascii'))!=profile['original_url']:
        raise ValueError('The native saved original URL does not identify the recovered capture.')
    snapshot=source['snapshot'];body=retained_bytes(output,snapshot)
    if (source.get('source_path')!=snapshot['path'] or source.get('source_sha256')!=profile['source_sha256']
            or digest(body)!=profile['source_sha256'] or snapshot.get('original_url')!=profile['original_url']
            or snapshot.get('timestamp')!=profile['timestamp'] or snapshot.get('url')!=profile['snapshot_url']):
        raise ValueError('The retained primary source is a different page or capture.')
    replay_identity(snapshot['url'],profile['original_url'],profile['timestamp'],raw=True)
    availability=json.loads(retained_bytes(output,snapshot['availability']))
    closest=availability.get('archived_snapshots',{}).get('closest',{})
    if (original_url(availability.get('url',''))!=profile['original_url'] or not closest.get('available')
            or closest.get('status')!='200' or closest.get('timestamp')!=profile['timestamp']):
        raise ValueError('The retained archive availability response does not identify this capture.')
    replay_identity(closest.get('url',''),profile['original_url'],profile['timestamp'],raw=False)
    metadata=json.loads(retained_bytes(output,snapshot['response_metadata']))
    response=metadata.get('snapshot_response',{})
    if (metadata.get('problem_id')!=problem['id'] or metadata.get('native_code')!=profile['code']
            or metadata.get('original_source_url')!=profile['original_url'] or response.get('status')!=200
            or response.get('requested_url')!=snapshot['url'] or response.get('final_url')!=snapshot['url']
            or response.get('sha256')!=digest(body) or response.get('bytes')!=len(body)
            or metadata.get('closest_snapshot')!=closest):
        raise ValueError('The retained capture response and native-source identity evidence differ.')
    variant=literal_variant(body,profile,source['literal_markup_review'])
    if variant!=retained_bytes(output,source['retained_literal_variant']):
        raise ValueError('The separately retained literal-HTML source variant differs.')
    header=source['header_resource'];header_body=retained_bytes(output,header)
    if (digest(header_body)!=HEADER_SHA or header.get('original_url')!=HEADER_URL
            or header.get('snapshot_url')!=HEADER_SNAPSHOT):
        raise ValueError('The original outside-analysis publication header has not been retained exactly.')
    header_metadata=json.loads(retained_bytes(output,header['response_metadata']))
    captured=header_metadata.get('capture',{})
    if (not header_metadata.get('primary_capture_matches_all_twelve_retained_native_header_bytes')
            or header_metadata.get('original_url')!=HEADER_URL or captured.get('requested_url')!=HEADER_SNAPSHOT
            or captured.get('final_url')!=HEADER_SNAPSHOT or captured.get('status')!=200
            or captured.get('sha256')!=HEADER_SHA or captured.get('bytes')!=len(header_body)):
        raise ValueError('The archived publication header capture evidence changed.')
    literal=copy.deepcopy(profile['literal_profile'])
    article,context=native_article(variant,year,label,profile['code'],literal_profile=literal)
    if context['native_headings']!=[profile['heading'],profile['author']]:
        raise ValueError('The original analysis heading or author changed.')
    for image in context['excluded_native_header_images']:
        if image['attributes'].get('src')!='/usaco/cow1.jpg':
            raise ValueError('A different original publication header needs explicit review.')
        image.update(native_image_bytes_retained=True,native_image_sha256=HEADER_SHA,
            retained_image_path=header['path'],original_image_url=HEADER_URL,
            archived_image_url=HEADER_SNAPSHOT,
            context='Original repeated publication banner before the analysis heading; exact primary capture and twelve native copies retained, outside the complete selected analysis body.')
    context['explicit_literal_markup_source_version']={
        'original_source_sha256':digest(body),'literal_variant_sha256':digest(variant),
        'reviewed_edits':profile['edits'],'byte_exact_original_reversal_proved':True,
        'no_original_words_code_formulas_or_whitespace_added_or_reordered':True}
    validate_content_review(source,context,body)
    markdown=literal_markdown([article]);parsed=BeautifulSoup(markdown,'html5lib').select_one('.qoj-native-source')
    binding={'version':1,'archive_format':FORMAT,'catalog_problem_id':problem['id'],
        'contest_id':contest['id'],'native_problem_id':profile['code'],'canonical_judge_url':source['judge_url'],
        'native_publication':native,'native_complete_lineup':lineup,'native_saved_analysis':saved,
        'snapshot':snapshot,'source_path':snapshot['path'],'source_sha256':digest(body),
        'source_url':snapshot['url'],'original_source_url':profile['original_url'],
        'literal_markup_review':source['literal_markup_review'],'retained_literal_variant':source['retained_literal_variant'],
        'header_resource':header,'review_note':source['review_note'],
        'native_DOM_sha256':digest(json.dumps([signature(article)],ensure_ascii=False)),
        'native_formulas':[],'images':[],'attachments':[],
        'native_source_context':context,'original_publisher_classification_not_inferred_from_archive_host':True}
    locator={'original_url':profile['original_url'],'archive_timestamp':profile['timestamp'],
        'native_task_code':profile['code'],'native_problem_number':members[0]['native_number'],
        'selector':'body > h2 through body end; all original siblings, explicit literal-HTML source variant'}
    detail={'url':snapshot['url'],'language':'en','material_id':None,'archive_id':None,
        'source_sha256':digest(body),'method':'html','scope':'problem','contest_id':contest['id'],
        'locator':locator,'editorial_kind':None,'judge_url':source['judge_url'],'source_family':FAMILY,
        'publication_binding':binding,'source_context':context,'native_author_credit':profile['author'],
        'original_publisher_hosting_and_official_classification_not_established_by_mirror':True}
    return {'body':body,'markdown':markdown,'lowered_html':markdown,'native_parts':[parsed],
        'visible_text':visible_text(parsed),'assets':[],'asset_bytes':{},'attachment_bytes':{},
        'binding':binding,'native_literal_profile':literal,'source':detail}
