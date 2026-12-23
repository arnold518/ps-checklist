"""Successor to the frozen linked-slide policy, retaining validated inert widgets.

Only the exact pdfpages helper schema accepted by presentation_state is allowed.
No form data, script, or downloaded TeX is executed. Earlier policies stay frozen.
"""
import copy
import hashlib
from pathlib import Path
import re
from urllib.parse import quote, unquote

import fitz

from scripts.export_problem_corpus import copied_pdf_bytes, copy_page_group
from scripts.packet_corpus_equivalence import internal_destination, link_appearance, same_navigation, LINK_APPEARANCE
from scripts.presentation_corpus_navigation import (
    NAMED_ACTIONS, LINK_KEYS, annotation_xrefs, rectangle, presentation_state,
    page_navigation as original_page_navigation, append_annotation,
    copy_presentation_state,
)

POLICY='retained-source-named-widget-beamer-v2'
MARKER='PSCorpusNavPolicy'
ORIGINAL='PSCorpusOriginalSHA256'


def marked_original(document):
    kind,value=document.xref_get_key(document.pdf_catalog(),MARKER)
    if kind=='null':return None
    if (kind,value)!=('name','/'+POLICY):raise ValueError('Unknown derived navigation policy.')
    kind,digest=document.xref_get_key(document.pdf_catalog(),ORIGINAL)
    if kind!='string' or not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Derived navigation lacks its original PDF hash.')
    return digest


def source_initial_fit(document):
    kind,value=document.xref_get_key(document.pdf_catalog(),'OpenAction')
    if kind=='null':return False
    if kind=='xref':value=document.xref_object(int(value.split()[0]))
    elif kind!='dict':raise ValueError('Initial PDF action needs a separate review.')
    compact=re.sub(r'\s+','',value)
    expected='<< /S /GoTo /D [ '+str(document.page_xref(0))+' 0 R /Fit ] >>'
    if compact!=re.sub(r'\s+','',expected):raise ValueError('Only an initial fit-to-cover view is supported.')
    return True


def inspect_source(document):
    if (document.needs_pass or document.get_toc() or document.embfile_count()
            or any(document.xref_get_key(document.pdf_catalog(),key)[0]!='null' for key in ('AcroForm','AA'))):
        raise ValueError('Source forms, outlines, attachments or actions need another policy.')
    kind,value=document.xref_get_key(document.pdf_catalog(),'Names')
    if kind=='xref':
        if set(document.xref_get_keys(int(value.split()[0])))!={'Dests'}:
            raise ValueError('Only a native destination name tree is supported.')
    elif kind!='null':raise ValueError('Native destination names need a reviewed indirect tree.')
    source_initial_fit(document)
    navigation=[]
    for page in document:
        if page.cropbox_position!=fitz.Point(0,0):raise ValueError('Nonzero page origins need a separate review.')
        state=presentation_state(page)
        navigation.append(original_page_navigation(page,appearance=True))
    return navigation


def physical_pages(document,locator):
    pages=[];previous=0
    if locator.get('regions') or locator.get('archive_member'):raise ValueError('Linked navigation requires whole native pages.')
    for span in [*locator.get('context_pages',[]),locator['pages']]:
        if (not isinstance(span,list) or len(span)!=2 or any(type(n) is not int for n in span)
                or not previous<span[0]<=span[1]<=len(document)):
            raise ValueError('Linked excerpt ranges are invalid or overlap.')
        pages.extend(range(span[0]-1,span[1]));previous=span[1]
    return pages


def mapped_navigation(document,physical,digest):
    if not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('Original PDF hash is invalid.')
    native=inspect_source(document);positions={number:i for i,number in enumerate(physical)}
    if len(positions)!=len(physical):raise ValueError('A source page was selected twice.')
    names=document.resolve_names();mapped=[];redirects=[]
    for number in physical:
        links=copy.deepcopy(native[number]);refs=[xref for xref in annotation_xrefs(document[number])
            if document.xref_get_key(xref,'Subtype')[1]=='/Link']
        if len(refs)!=len(links):raise ValueError('Native link order/count changed.')
        for position,(xref,link) in enumerate(zip(refs,links,strict=True)):
            target=link['target']
            if target['type']!='internal':continue
            if target['page'] in positions:target['page']=positions[target['page']];continue
            kind,name=document.xref_get_key(xref,'A/D')
            if kind=='name':name=name[1:]
            elif kind!='string':raise ValueError('An external-to-excerpt target needs its original destination name.')
            if names.get(name,{}).get('page')!=target['page']:raise ValueError('Named source target changed or is unresolved.')
            uri='../../../objects/'+digest+'.pdf#nameddest='+quote(name,safe='')
            redirects.append({'source_page':number+1,'link_index':position,'native_target':copy.deepcopy(target),'native_name':name,'uri':uri})
            link['target']={'type':'uri','uri':uri}
        mapped.append(links)
    return mapped,redirects


def page_navigation(page,*,appearance=False):
    digest=marked_original(page.parent)
    if digest is None:return original_page_navigation(page,appearance=appearance)
    presentation_state(page);document=page.parent;records=[]
    for xref in annotation_xrefs(page):
        # presentation_state already validated every non-Link as an inert helper.
        if document.xref_get_key(xref,'Subtype')==('name','/Widget'):continue
        keys=set(document.xref_get_keys(xref))
        if (not {'Type','Subtype','Rect','A'}<=keys or not keys<=LINK_KEYS
                or document.xref_get_key(xref,'Subtype')!=('name','/Link')
                or document.xref_get_key(xref,'Type')!=('name','/Annot')):
            raise ValueError('Derived excerpt has an unreviewed annotation.')
        backend=fitz.mupdf;pdf=fitz._as_pdf_document(document)
        action=backend.pdf_dict_gets(backend.pdf_load_object(pdf,xref),'A')
        if not backend.pdf_is_dict(action) or backend.pdf_dict_len(action)!=2:raise ValueError('Unsupported or chained derived action.')
        kind=document.xref_get_key(xref,'A/S')
        if kind==('name','/URI'):
            uri_kind,uri=document.xref_get_key(xref,'A/URI');prefix='../../../objects/'+digest+'.pdf#nameddest='
            if uri_kind!='string' or not uri.startswith(prefix):raise ValueError('A derived link leaves its retained original.')
            name=uri[len(prefix):]
            if not name or quote(unquote(name),safe='')!=name:raise ValueError('A derived destination name is not canonically encoded.')
            target={'type':'uri','uri':uri}
        elif kind==('name','/Named'):
            name_kind,name=document.xref_get_key(xref,'A/N')
            if name_kind!='name' or name[1:] not in NAMED_ACTIONS:raise ValueError('Unreviewed viewer action.')
            target={'type':'named-action','name':name[1:]}
        elif kind==('name','/GoTo'):
            # Derived local destinations are explicit page references.
            value=document.xref_get_key(xref,'A/D')[1];match=re.match(r'\[\s*(\d+)\s+0\s+R\b',value)
            pages={document.page_xref(i):i for i in range(len(document))}
            if not match or int(match[1]) not in pages:raise ValueError('Derived local destination is unresolved.')
            number,point,zoom=internal_destination(page,{'xref':xref,'page':pages[int(match[1])]})
            target={'type':'internal','page':number,'point':point,'zoom':zoom}
        else:raise ValueError('Unsupported derived link action.')
        record={'box':rectangle(document,xref,page),'target':target}
        if appearance:record['appearance']=link_appearance(page,{'xref':xref})
        records.append(record)
    return records


def insert_navigation(document,navigation):
    number=lambda value:format(value,'.10g')
    for index,links in enumerate(navigation):
        page=document[index]
        if annotation_xrefs(page):raise ValueError('Navigation copying needs clean page annotations.')
        for link in links:
            box=fitz.Rect(link['box'])*~page.transformation_matrix;target=link['target']
            raw='<< /Type /Annot /Subtype /Link /Rect ['+' '.join(map(number,box))+'] '
            if target['type']=='uri':raw+='/A << /S /URI /URI '+fitz.get_pdf_str(target['uri'])+' >> '
            elif target['type']=='named-action':raw+='/A << /S /Named /N /'+target['name']+' >> '
            elif target['type']=='internal':
                point=fitz.Point(target['point'])*~document[target['page']].transformation_matrix
                raw+='/A << /S /GoTo /D ['+str(document.page_xref(target['page']))+' 0 R /XYZ '
                raw+=' '.join(map(number,[point.x,point.y,target['zoom']]))+'] >> '
            else:raise ValueError('Unknown copied link target.')
            raw+=' '.join('/'+key+' '+value for key,value in link['appearance'].items() if key in LINK_APPEARANCE)
            append_annotation(document,index,raw+' >>')


def create_excerpt(source,locator,digest):
    if not source.name or hashlib.sha256(Path(source.name).read_bytes()).hexdigest()!=digest:
        raise ValueError('Linked source must be the exact retained original PDF file.')
    physical=physical_pages(source,locator);navigation,redirects=mapped_navigation(source,physical,digest)
    initial=source_initial_fit(source)
    if initial and (not physical or physical[0]!=0):raise ValueError('Initial cover view is outside the excerpt.')
    with fitz.open() as target:
        for number in physical:
            # Native widgets are copied explicitly after validation. PyMuPDF's
            # automatic widget graft would create a new interactive AcroForm.
            target.insert_pdf(source,from_page=number,to_page=number,links=False,annots=False,widgets=False)
            copy_page_group(target,target.page_xref(len(target)-1),source,number)
        target.xref_set_key(target.pdf_catalog(),MARKER,'/'+POLICY)
        target.xref_set_key(target.pdf_catalog(),ORIGINAL,fitz.get_pdf_str(digest))
        target.set_metadata({key:value for key,value in source.metadata.items() if key not in ('format','encryption')})
        if initial:target.xref_set_key(target.pdf_catalog(),'OpenAction','<< /S /GoTo /D ['+str(target.page_xref(0))+' 0 R /Fit ] >>')
        insert_navigation(target,navigation)
        for index,number in enumerate(physical):copy_presentation_state(target,source[number],index)
        data=copied_pdf_bytes(target)
    with fitz.open(stream=data,filetype='pdf') as target:
        visual=verify_excerpt(source,target,locator,digest)
    return data,{'physical_source_pages':[n+1 for n in physical],'navigation_links':sum(map(len,navigation)),
        'cross_source_redirects':redirects,'original_SHA256':digest,'original_names_retained_in_original':len(source.resolve_names()),
        'initial_cover_view_preserved':initial,'page_links_appearances_order_and_viewer_actions_verified':True,**visual}


def verify_excerpt(source,target,locator,digest,*,scale=1.5):
    if (not source.name or hashlib.sha256(Path(source.name).read_bytes()).hexdigest()!=digest
            or marked_original(target)!=digest or source_initial_fit(target)!=source_initial_fit(source)):
        raise ValueError('Derived provenance, original bytes or initial view changed.')
    if (target.get_toc() or target.embfile_count() or
            any(target.xref_get_key(target.pdf_catalog(),key)[0]!='null' for key in ('AcroForm','AA','Names'))):
        raise ValueError('Derived document added forms, actions, names, outlines or attachments.')
    metadata=lambda doc:{key:value for key,value in doc.metadata.items() if key not in ('format','encryption')}
    if metadata(target)!=metadata(source):raise ValueError('Native document metadata changed.')
    physical=physical_pages(source,locator);navigation,_=mapped_navigation(source,physical,digest)
    if len(target)!=len(physical):raise ValueError('Derived native page count changed.')
    pixels=[]
    for index,number in enumerate(physical):
        if not same_navigation(page_navigation(target[index],appearance=True),navigation[index]):raise ValueError('Copied links differ from the explicit source mapping.')
        if presentation_state(target[index])!=presentation_state(source[number]):raise ValueError('Native presentation state changed.')
        if target[index].rect!=source[number].rect or target[index].get_text()!=source[number].get_text():raise ValueError('Native page dimensions or text changed.')
        original=source[number].get_pixmap(matrix=fitz.Matrix(scale,scale),colorspace=fitz.csRGB,alpha=False)
        copied=target[index].get_pixmap(matrix=fitz.Matrix(scale,scale),colorspace=fitz.csRGB,alpha=False)
        if (original.width,original.height,original.samples)!=(copied.width,copied.height,copied.samples):raise ValueError('Native whole-page visible content changed.')
        pixels.append({'source_page':number+1,'derived_page':index+1,'RGB_sha256':hashlib.sha256(original.samples).hexdigest()})
    return {'whole_native_pages_pixel_identical':len(pixels),'pixel_comparison_scale':scale,'page_comparisons':pixels}


