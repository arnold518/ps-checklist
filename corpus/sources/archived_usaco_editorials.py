"""Bind complete archived USACO HTML analyses to native task codes and editions."""

import copy
from functools import lru_cache
import hashlib
import json
from pathlib import PurePosixPath
import posixpath
import re
from statistics import median
from urllib.parse import quote, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString
import fitz

from corpus.sources.classic_bzoj_corpus_statements import digest, git_blob, input_path, signature, visible
from corpus.sources.qoj_corpus_statements import CSS, literal_markdown, native_identity, verify_pdf
from corpus.sources.tjsct_corpus_statements import edition, normalized


FORMAT = 'archived-usaco-html-v1'
FAMILY = 'archived-usaco-html'
REPOSITORY = 'https://github.com/JARVIS-AI/acm-1'
RENDER_VERSION = 1
MONTHS = {'JAN':'January','FEB':'February','MAR':'March','APR':'US Open','OPEN':'US Open','DEC':'December','OCT':'October','NOV':'November'}
FULL_MONTHS = {'January':'January','February':'February','March':'March','April':'US Open','December':'December'}


@lru_cache(maxsize=8)
def native_tree(commit_body, tree_body):
    commit,tree=json.loads(commit_body),json.loads(tree_body)
    root=commit['commit']['tree']['sha']
    if tree.get('truncated') or tree['sha'] not in (root,commit['sha']):
        raise ValueError('Archived analyses require a complete matching native Git tree.')
    entries={e['path']:e for e in tree['tree']}
    if len(entries)!=len(tree['tree']):
        raise ValueError('The archive contains duplicate native paths.')
    children={}
    for e in tree['tree']:children.setdefault(posixpath.dirname(e['path']),[]).append(e)
    for directory,expected in [('',root),*[(p,e['sha']) for p,e in entries.items() if e['type']=='tree']]:
        members=sorted(children.get(directory,[]),key=lambda e:(posixpath.basename(e['path'])+('/' if e['type']=='tree' else '')).encode())
        raw=b''.join(e['mode'].lstrip('0').encode()+b' '+posixpath.basename(e['path']).encode()+b'\0'+bytes.fromhex(e['sha']) for e in members)
        if hashlib.sha1(b'tree '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=expected:
            raise ValueError('The archived analyses do not reconstruct their committed Git tree objects.')
    return commit,entries


def snapshot(output,source):
    repo=source['repository']
    if repo.get('url')!=REPOSITORY or not re.fullmatch('[0-9a-f]{40}',repo.get('revision','')):
        raise ValueError('The native analysis requires its explicitly pinned archive repository.')
    directory=input_path(output,repo['snapshot_path']);bodies=[]
    for name in ('commit.json','tree.json'):
        body=(directory/name).read_bytes()
        if digest(body)!=repo.get(name+'_sha256'):
            raise ValueError('The retained analysis repository metadata changed.')
        bodies.append(body)
    commit,entries=native_tree(*bodies)
    if commit['sha']!=repo['revision'] or commit.get('html_url')!=REPOSITORY+'/commit/'+repo['revision']:
        raise ValueError('The analysis repository commit identity differs.')
    return directory,entries,commit['commit']['tree']['sha']


def member_bytes(directory,entries,spec):
    member=spec.get('file','');path=PurePosixPath(member)
    if (not member.startswith('usaco/') or path.is_absolute() or any(p in ('','.','..') for p in member.split('/'))
            or path.suffix not in ('.html','.htm')):
        raise ValueError('A native analysis or publication packet needs a safe original HTML path.')
    body=(directory/member).read_bytes()
    if (entries.get(member,{}).get('type')!='blob' or entries[member]['sha']!=git_blob(body)
            or git_blob(body)!=spec.get('git_blob_sha1') or digest(body)!=spec.get('source_sha256')):
        raise ValueError('The native analysis or packet differs from its reviewed source/Git blob.')
    return body


def title_aliases(output,source,contest,problems):
    aliases={}
    for spec in source.get('title_alias_receipts',[]):
        pid=spec['problem_id']
        if pid in aliases or pid not in {m['problemId'] for m in contest['problems']}:
            raise ValueError('An analysis publication title alias is duplicated or outside this contest.')
        receipt=input_path(output,spec['path'])
        if digest(receipt.read_bytes())!=spec['sha256']:
            raise ValueError('The reviewed native-title alias receipt changed.')
        review=json.loads(receipt.read_text());binding=review.get('source_binding',{})
        alias=binding.get('title_alias_review',{})
        problem=problems[pid]
        if (review.get('source_family')!='qoj-native-html' or review.get('judge_url')!=problem['link'].get('qoj')
                or binding.get('catalog_problem_id')!=pid or binding.get('source_sha256')!=review.get('html_sha256')
                or digest(receipt.with_suffix('.html').read_bytes())!=review.get('html_sha256')
                or alias.get('catalog_title')!=problem['title']
                or alias.get('native_contest_url')!=contest['link'].get('qoj')):
            raise ValueError('The native-title alias no longer identifies this exact task/source/edition.')
        native_identity(output,{**{k:binding[k] for k in ('source_path','source_sha256','review_note')},
            'url':binding['source_url'],'title_alias_review':alias},problem,contest)
        aliases[pid]=alias
    return aliases


def packet_calendar(soup,year,label):
    # Read published text, never a saved session's script or login links.
    clone=copy.deepcopy(soup)
    for node in clone.select('script,style,pre'):node.decompose()
    text=clone.get_text(' ',strip=True)
    tokens=[token+year[-2:] for token,name in MONTHS.items() if name==label]
    if label=='US Open' and 'OPEN'+year[-2:] not in tokens:tokens.append('OPEN'+year[-2:])
    if any(re.search(r'\b'+token+r'\b',text) for token in tokens):
        return {'mode':'native-release-token','native_tokens':[t for t in tokens if re.search(r'\b'+t+r'\b',text)]}
    clock=clone.select_one('#Contest');native_clock=clock.get_text(' ',strip=True) if clock else ''
    match=re.match(r'(?:Elite )?([A-Z][a-z]+),? (20\d\d):',native_clock)
    if match and FULL_MONTHS.get(match[1])==label and match[2]==year:
        return {'mode':'native-visible-contest-date','native_Contest_text':native_clock}
    return None


def packet_binding(output,source,packet,contest,problems,calendar_context=None):
    year,label,division=edition(contest)
    soup=BeautifulSoup(packet,'html5lib');text='\n'.join(n.get_text() for n in soup.select('pre'))
    anchors=list(re.finditer(r'(?m)^Problem\s+(\d+):\s*(.*?)\s*$',text))
    numbers=[int(a[1]) for a in anchors]
    if (not numbers or numbers!=list(range(numbers[0],numbers[0]+len(numbers)))
            or len(numbers)!=len(contest['problems']) or division.upper()+' PROBLEMS' not in text[:anchors[0].start()]):
        raise ValueError('The native publication packet lacks its complete original numbered division lineup.')
    calendar=packet_calendar(soup,year,label)
    if calendar is None:
        context_spec=source.get('calendar_context',{})
        if (calendar_context is None or not context_spec.get('review_note')
                or PurePosixPath(context_spec.get('file','')).parent!=PurePosixPath(source['packet']['file']).parent
                or PurePosixPath(context_spec['file']).parts[:2]!=PurePosixPath(source['file']).parts[:2]):
            raise ValueError('An undated saved packet requires its pinned dated sibling release context.')
        sibling=packet_calendar(BeautifulSoup(calendar_context,'html5lib'),year,label)
        if not sibling:
            raise ValueError('The native sibling publication calendar differs from the analysis edition.')
        calendar={'mode':'same-native-release-dated-sibling','dated_sibling':context_spec,
            'native_sibling_calendar':sibling,'saved_packet_omits_visible_date':True}
    aliases=title_aliases(output,source,contest,problems);lookup={}
    for member in contest['problems']:
        problem=problems[member['problemId']]
        title=aliases.get(problem['id'],{}).get('native_title',problem['title']);key=normalized(title)
        if not key or key in lookup:
            raise ValueError('The publication has ambiguous complete catalog task titles.')
        lookup[key]=(problem,member)
    lineup=[];seen=set();codes=set()
    for i,anchor in enumerate(anchors):
        unit=text[anchor.start():anchors[i+1].start() if i+1<len(anchors) else len(text)]
        title=re.sub(r'\s*\[[^]]+\]\s*$','',anchor[2]);names=re.findall(r'(?m)^PROBLEM NAME:[ \t]*([a-z0-9]+)[ \t]*$',unit)
        if normalized(title) not in lookup or len(names)!=1 or names[0] in codes:
            raise ValueError('A native task title or task code is missing, duplicated or outside the published contest.')
        problem,member=lookup[normalized(title)]
        if problem['id'] in seen:
            raise ValueError('The native publication repeats a catalog task.')
        seen.add(problem['id']);codes.add(names[0])
        lineup.append({'problem_id':problem['id'],'catalog_index':member['index'],'native_number':int(anchor[1]),
            'native_title':title,'native_printed_heading':anchor[2],'native_task_code':names[0],
            'native_task_text_sha256':digest(unit)})
    if seen!={m['problemId'] for m in contest['problems']}:
        raise ValueError('The native publication does not cover every catalog member.')
    return {'catalog_calendar_year':year,'catalog_contest_label':label,'catalog_division':division,
        'native_complete_lineup':lineup,'title_aliases':aliases,'native_calendar_binding':calendar,
        'native_order_and_catalog_indices_preserved_separately':True}


def period(value):
    short=re.fullmatch(r'(OPEN|[A-Z]{3})(\d\d)',value)
    full=re.fullmatch(r'([A-Z][a-z]+) (20\d\d)',value)
    if short and short[1] in MONTHS:return '20'+short[2],MONTHS[short[1]]
    if full and full[1] in FULL_MONTHS:return full[2],FULL_MONTHS[full[1]]
    raise ValueError('The native analysis date requires a separate publication profile.')


def native_article(body,year,label,code,*,header_profile='cow1',literal_profile=None):
    soup=BeautifulSoup(body,'html5lib')
    title=re.fullmatch(r'(?:USACO )?(.+?) '+re.escape(code)+r' [Aa]nalysis',soup.title.get_text(' ',strip=True) if soup.title else '')
    children=list(soup.body.contents);starts=[i for i,n in enumerate(children) if getattr(n,'name',None)=='h2']
    if not title or period(title[1])!=(year,label) or len(starts)!=1:
        raise ValueError('The native analysis title, date or complete body range differs.')
    start=starts[0];heading=children[start].get_text(' ',strip=True)
    declared=re.fullmatch(r"(?:USACO )?(.+?) Problem '([a-z0-9]+)' Analysis",heading)
    if not declared or declared[2]!=code or period(declared[1])!=(year,label):
        raise ValueError('The native analysis heading supplies a different date, code or source role.')
    prefix=children[:start];prefix_nodes=[n for n in prefix if signature(n) is not None and not (isinstance(n,NavigableString) and not n.strip())]
    if header_profile=='none':
        if prefix_nodes:
            raise ValueError('The original native analysis has unreviewed content before its heading.')
        image=None
    elif header_profile=='cow1' and (len(prefix_nodes)!=1 or getattr(prefix_nodes[0],'name',None)!='center'
            or prefix_nodes[0].get_text(strip=True) or len(prefix_nodes[0].select('img'))!=1
            or len(prefix_nodes[0].find_all(True))!=1):
        raise ValueError('Unselected source context contains unreviewed prose, code or figures.')
    elif header_profile=='cow1':
        image=prefix_nodes[0].img
    else:
        raise ValueError('The native analysis header profile is unreviewed.')
    if image is not None and (PurePosixPath(image.get('src','')).name!='cow1.jpg'
            or image.get('width')!='742' or image.get('height')!='118'):
        raise ValueError('The native header image needs its exact outside-body source-context review.')
    article=soup.new_tag('article',attrs={'class':'native-archived-editorial'})
    for node in children[start:]:article.append(copy.deepcopy(node))
    if article.select('img,script,style,svg,math,canvas,iframe,object,embed,video,audio,form'):
        raise ValueError('A native analysis figure, active content or TeX/math tree needs an asset-aware profile.')
    if any(k.lower().startswith('on') for n in article.find_all(True) for k in n.attrs):
        raise ValueError('A native analysis event attribute is unreviewed.')
    if literal_profile is not None:
        from corpus.sources.native_corpus_literals import validate_structure
        validate_structure(article,literal_profile)
    for index,pre in enumerate(article.select('pre'),1):
        reviewed_empty=literal_profile is not None and index in literal_profile['empty_pre_blocks'] and pre.get_text()==''
        reviewed_blank=literal_profile is not None and any(item['pre']==index and item['text']==pre.get_text()
            for item in literal_profile.get('blank_pre_blocks',[]))
        if pre.get('style') or (not pre.get_text().strip() and not (reviewed_empty or reviewed_blank)) or any(ord(c)>127 for c in pre.get_text()):
            raise ValueError('Native code/formula blocks require their complete literal ASCII print-grid profile.')
    for link in article.select('a[href]'):
        if urlsplit(link['href']).scheme not in ('http','https'):
            raise ValueError('Native editorial links require an explicit retained resource or canonical web URL.')
    if len(article.select('h4'))!=1 or not re.fullmatch(r'by .+',article.h4.get_text(' ',strip=True)):
        raise ValueError('The native analysis author credit is missing or ambiguous.')
    context={'native_document_title':soup.title.get_text(' ',strip=True),'native_body_attributes':soup.body.attrs,
        'native_headings':[h.get_text(' ',strip=True) for h in article.select('h2,h4')],
        'native_start_body_child':start,'native_selected_sibling_nodes':len(children)-start,
        'native_range_DOM_sha256':digest(json.dumps([signature(n) for n in children[start:]],ensure_ascii=False)),
        'native_prefix_DOM_sha256':digest(json.dumps([signature(n) for n in prefix],ensure_ascii=False)),
        'preformatted_text_sha256':[digest(p.get_text()) for p in article.select('pre')],
        'excluded_native_header_images':([{'attributes':dict(image.attrs),'in_selected_analysis':False,
            'native_image_bytes_retained':False,'context':'repeated native header image before the analysis heading; literal reference retained, not a selected content figure'}]
            if image is not None else [])}
    if literal_profile is not None:
        context['native_literal_profile']=literal_profile
    return article,context


def validate_content_review(source,context,body):
    review=source.get('content_review',{})
    if (set(review)!={'version','source_sha256','review_note',*context} or review.get('version')!=1
            or review.get('source_sha256')!=digest(body) or not review.get('review_note')
            or any(review.get(k)!=v for k,v in context.items())):
        raise ValueError('The complete original editorial, author, raw prose, code or excluded header context differs from its review.')


def selected(output,source,problem,memberships,contests,problems):
    if source.get('binding_format')=='usaco-original-snapshot-html-v1':
        from corpus.sources.usaco_snapshot_editorials import selected as snapshot_selected
        return snapshot_selected(output,source,problem,memberships,contests,problems)
    if source.get('binding_format')=='usaco-release-zip-v1':
        from corpus.sources.usaco_release_zip import editorial
        return editorial(output,source,problem,memberships,contests,problems)
    if (source.get('binding_format')!=FORMAT or source.get('role')!='editorial' or source.get('kind') is not None
            or source.get('language')!='en' or source.get('problem_id')!=problem['id']
            or source.get('judge_url')!=problem['link'].get('qoj')
            or source.get('contest_id') not in {m['contest_id'] for m in memberships}
            or not contests or not problems or not source.get('review_note')):
        raise ValueError('The archived editorial needs its exact catalog identity, edition, role and explicitly unknown publication classification.')
    directory,entries,tree_root=snapshot(output,source);body=member_bytes(directory,entries,source)
    packet=member_bytes(directory,entries,source['packet']);contest=contests[source['contest_id']]
    calendar_context=(member_bytes(directory,entries,source['calendar_context']) if source.get('calendar_context') else None)
    publication=packet_binding(output,source,packet,contest,problems,calendar_context)
    path=re.fullmatch(r'usaco/([A-Z]{3}\d\d)/(?:analysis/)?([a-z][a-z0-9]*)\.html?',source['file'])
    year,label,division=edition(contest)
    if not path or period(path[1])!=(year,label):
        raise ValueError('The native analysis file period differs from the selected contest.')
    matches=[m for m in publication['native_complete_lineup'] if m['problem_id']==problem['id'] and m['native_task_code']==path[2]]
    if len(matches)!=1:
        raise ValueError('The native analysis task code belongs to a different catalog UUID.')
    article,context=native_article(body,year,label,path[2])
    validate_content_review(source,context,body)
    markdown=literal_markdown([article])
    fragment=BeautifulSoup(markdown,'html5lib').select_one('.qoj-native-source')
    locator={'repository':REPOSITORY,'revision':source['repository']['revision'],'file':source['file'],
        'native_task_code':path[2],'native_problem_number':matches[0]['native_number'],
        'selector':'body > h2 through body end; all native sibling nodes'}
    url='https://raw.githubusercontent.com/JARVIS-AI/acm-1/'+source['repository']['revision']+'/'+quote(source['file'],safe='/')
    detail={'url':url,'language':'en','material_id':None,'archive_id':None,'source_sha256':digest(body),
        'method':'html','scope':'problem','contest_id':contest['id'],'locator':locator,'editorial_kind':None,
        'judge_url':source['judge_url'],'source_family':FAMILY,
        'publication_binding':{'native_root_tree_sha1':tree_root,'native_packet':source['packet'],**publication},
        'source_context':context,'native_author_credit':context['native_headings'][1],
        'original_publisher_hosting_and_official_classification_not_established_by_mirror':True}
    return {'body':body,'markdown':markdown,'lowered_html':markdown,'native_parts':[fragment],
        'visible_text':fragment.get_text(),'assets':[],'asset_bytes':{},'attachment_bytes':{},
        'binding':{'native_DOM_sha256':digest(json.dumps([signature(article)],ensure_ascii=False)),'native_formulas':[]},
        'source':detail}


def verify_code_grid(document,selection):
    """Independently verify PDF code/formula rows and spaces, beyond text hashes."""
    root=BeautifulSoup(selection['markdown'],'html5lib').select_one('.qoj-native-source')
    blocks=[];offset=0
    literal_profile=selection.get('native_literal_profile')
    if literal_profile is not None:
        from corpus.sources.native_corpus_literals import events,validate_structure,literal_points
        validate_structure(root,literal_profile)
        for kind,value in events(root):
            if kind=='pre':blocks.append((offset,value))
            else:offset+=len(visible(value))
    else:
        for node in root.descendants:
            if getattr(node,'name',None)=='pre':blocks.append((offset,node))
            if isinstance(node,NavigableString) and not isinstance(node,Comment):offset+=len(visible(str(node)))
    glyphs=[]
    for block in document[0].get_text('rawdict')['blocks']:
        for line in block.get('lines',[]):
            for span in line['spans']:
                for char in span['chars']:
                    glyphs.extend((c,char['origin'],span['size']) for c in visible(char['c']))
    if ''.join(c for c,_,_ in glyphs)!=visible(selection['visible_text']):
        raise ValueError('The native editorial PDF changed source characters or reading order.')
    checked=0;empty_blocks=0;subscripts=0;blank_blocks=0
    for index,(start,pre) in enumerate(blocks,1):
        text=pre.get_text()
        if literal_profile is not None:
            expected=literal_points(pre,selection.get('native_subscript_geometry'))
        else:
            expected=[(row,col,c,1.0,0.0) for row,line in enumerate(text.expandtabs(8).splitlines())
                for col,c in enumerate(line) if not c.isspace()]
        if not expected and literal_profile is not None and index in literal_profile['empty_pre_blocks'] and text=='':
            empty_blocks+=1
            continue
        if not expected and literal_profile is not None and any(item['pre']==index and item['text']==text
                for item in literal_profile.get('blank_pre_blocks',[])):
            blank_blocks+=1
            continue
        actual=glyphs[start:start+len(expected)]
        if ''.join(c for _,_,c,_,_ in expected)!=''.join(c for c,_,_ in actual):
            raise ValueError('The native editorial PDF code/formula block changed characters.')
        points=[(row,col,xy[0],xy[1]-shift,size,scale) for (row,col,_,scale,shift),(_,xy,size) in zip(expected,actual,strict=True)]
        widths=[(b[2]-a[2])/(b[1]-a[1]) for a,b in zip(points,points[1:]) if a[0]==b[0] and b[1]>a[1]]
        if not widths or any(abs(p[4]-10*p[5])>.03 for p in points):
            raise ValueError('The native editorial PDF code font/grid needs an explicit print review.')
        width=median(widths);left=median(x-col*width for _,col,x,_,_,_ in points)
        by_row={}
        for row,_,_,y,_,scale in points:
            if scale==1:by_row.setdefault(row,[]).append(y)
        rows=sorted((r,median(ys)) for r,ys in by_row.items())
        # Chromium's PDF text runs can shift at a CSS-pixel boundary. Recover
        # integer source row gaps exactly; a lost blank line is a full 13.5pt,
        # not the observed at-most-one-pixel (0.75pt) run transition.
        geometry=selection.get('native_subscript_geometry',{})
        extra_rows={}
        if literal_profile is not None:
            for item in literal_profile['inline_subscripts']:
                if item['pre']==index:
                    row=pre.get_text()[:item['text_offset']].count('\n')
                    extra_rows[row]=.75*geometry['source_extra_following_row_css_px']
        row_gaps_exact=True
        for a,b in zip(rows,rows[1:]):
            extra=sum(value for row,value in extra_rows.items() if a[0]<=row<b[0])
            delta=b[1]-a[1]-extra
            row_gaps_exact &= round(delta/13.5)==b[0]-a[0] and abs(delta-13.5*(b[0]-a[0]))<=.7501
        if (width<=0 or any(abs(x-left-col*width)>.08 or abs(y-median(by_row[row]))>.08 for row,col,x,y,_,_ in points)
                or not row_gaps_exact):
            raise ValueError('The native editorial PDF changed code/formula spaces, rows or blank-line spacing.')
        checked+=len(points)
        subscripts+=sum(p[5]!=1 for p in points)
    proof={'native_PDF_code_blocks_grid_checked':len(blocks),'native_PDF_code_characters_grid_checked':checked,
        'native_PDF_code_rows_columns_and_blank_line_spacing_exact':True}
    if literal_profile is not None:
        proof.update(native_empty_pre_artifacts_retained=empty_blocks,native_inline_subscript_glyphs_grid_checked=subscripts,
            native_ordered_list_markers_checked=sum(literal_profile['ordered_lists']))
        if 'blank_pre_blocks' in literal_profile:
            proof.update(native_blank_PRE_artifacts_retained=blank_blocks,
                native_italic_pseudocode_annotations_preserved=len(literal_profile['inline_markup']),
                native_unordered_list_shapes_preserved=literal_profile['unordered_lists'])
    return proof


def validate_review(output,source,problem,memberships,contests,problems):
    prefix=output/'inputs/repository-editorials'/problem['id']/'editorial'
    if not prefix.with_suffix('.json').is_file():return None
    review=json.loads(prefix.with_suffix('.json').read_text())
    if (review.get('binding')!=source or review.get('converter_version')!=1
            or review.get('render_version')!=RENDER_VERSION or review.get('renderer_CSS_sha256')!=digest(CSS)
            or review.get('source_family')!=FAMILY or review.get('kind') is not None
            or review.get('assets')!=[] or review.get('issues')!=[]):
        raise ValueError('The native archived editorial receipt differs from its reviewed source/profile.')
    selection=selected(output,source,problem,memberships,contests,problems)
    for extension in ('html','md','pdf'):
        if digest(prefix.with_suffix('.'+extension).read_bytes())!=review.get(extension+'_sha256'):
            raise ValueError('The reviewed archived editorial bytes changed.')
    if prefix.with_suffix('.html').read_bytes()!=selection['body'] or prefix.with_suffix('.md').read_text()!=selection['markdown']:
        raise ValueError('The archived editorial no longer retains its complete native raw prose/code/attribution.')
    witness=review.get('visual_review',{})
    if (witness.get('source_DOM_sha256')!=selection['binding']['native_DOM_sha256']
            or not witness.get('native_GFM_DOM_and_sample_geometry_match')
            or not witness.get('all_reference_MathML_nodes_and_attributes_unchanged_in_browser')
            or witness.get('maximum_native_sample_geometry_error_px',1)>.02):
        raise ValueError('The archived editorial lacks its native DOM/code geometry rendering proof.')
    from corpus.sources.repository_corpus_editorials import pandoc
    actual=BeautifulSoup(pandoc(selection['markdown'],'html'),'html5lib').select_one('.qoj-native-source')
    expected=BeautifulSoup(selection['markdown'],'html5lib').select_one('.qoj-native-source')
    if not actual or signature(actual)!=signature(expected):
        raise ValueError('GFM parsing changed the archived editorial source DOM.')
    pdf=prefix.with_suffix('.pdf').read_bytes()
    with fitz.open(stream=pdf) as document:
        verify_pdf(document,selection);verify_code_grid(document,selection)
    return {'source':selection['source'],'markdown':selection['markdown'],'pdf':pdf,'review':review}


def import_editorial(output,source_dir,source,problem,memberships,contests,problems,browser,*,retained_renderings=None):
    from corpus.export_problem_corpus import write_file
    from corpus.sources.import_qoj_corpus_statements import render_statement

    prefix=output/'inputs/repository-editorials'/problem['id']/'editorial'
    if prefix.with_suffix('.json').exists() or (output/'inputs/html'/problem['id']/'editorial.json').exists():
        raise ValueError('An editorial receipt already exists; reconcile before importing another source.')
    if source.get('binding_format') in ('usaco-release-zip-v1','usaco-original-snapshot-html-v1'):
        # ZIP and native member bytes are staged with the reviewed source spec.
        # selected() verifies the complete pinned archive and independent index.
        pass
    else:
        directory=input_path(output,source['repository']['snapshot_path'])
        names=['commit.json','tree.json',source['file'],source['packet']['file']]
        if source.get('calendar_context'):names.append(source['calendar_context']['file'])
        for name in names:
            original=(source_dir/name).read_bytes();target=directory/name
            if target.exists():
                if target.read_bytes()!=original:raise ValueError('A retained archive snapshot file differs.')
            else:write_file(target,original,keep=True)
    selection=selected(output,source,problem,memberships,contests,problems)
    adopted=None
    if retained_renderings:
        report=json.loads((retained_renderings/'report.json').read_text())
        candidates=[r for r in report['completed'] if r['problem_id']==problem['id']]
        if report.get('status')!='passed' or len(candidates)!=1:
            raise ValueError('The retained editorial rendering lacks a successful unique source witness.')
        retained=candidates[0];pdf=(retained_renderings/(problem['id']+'.pdf')).read_bytes()
        if (retained['source_sha256']!=digest(selection['body']) or retained['PDF_sha256']!=digest(pdf)
                or (retained_renderings/(problem['id']+'.md')).read_text()!=selection['markdown']
                or retained['markdown_sha256']!=digest(selection['markdown'])):
            raise ValueError('The retained editorial source/Markdown/PDF differs from its rendering witness.')
        witness=retained['witness'];adopted={'report_sha256':digest((retained_renderings/'report.json').read_bytes()),
            'PDF_sha256':digest(pdf),'identical_previously_rendered_source_DOM_and_Markdown':True}
    else:
        pdf,witness=render_statement(browser,selection)
    with fitz.open(stream=pdf) as document:
        proof=verify_pdf(document,selection);proof.update(verify_code_grid(document,selection))
    parts={'html':selection['body'],'md':selection['markdown'].encode(),'pdf':pdf}
    review={'binding':source,'source_family':FAMILY,'converter_version':1,'render_version':RENDER_VERSION,
        'renderer_CSS_sha256':digest(CSS),'kind':None,'assets':[],'issues':[],'visual_review':witness,
        'adopted_identical_rendering':adopted,'native_PDF_code_grid_proof':proof,
        **{ext+'_sha256':digest(body) for ext,body in parts.items()}}
    for family,contents in [('assets',selection.get('asset_bytes',{})),
                            ('attachments',selection.get('attachment_bytes',{}))]:
        for relative,body in contents.items():
            target=(output/'problems'/relative).resolve()
            if not target.is_relative_to((output/family).resolve()):
                raise ValueError('A native editorial dependent file escapes its corpus directory.')
            write_file(target,body,keep=True)
    for extension,body in parts.items():write_file(prefix.with_suffix('.'+extension),body)
    write_file(prefix.with_suffix('.json'),(json.dumps(review,ensure_ascii=False,indent=4)+'\n').encode())
    validate_review(output,source,problem,memberships,contests,problems)
    return {'status':'checked','PDF_sha256':digest(pdf),'adopted_identical_previously_completed_rendering':bool(adopted),**proof}
