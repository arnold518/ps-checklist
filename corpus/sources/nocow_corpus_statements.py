"""Bind archived original USACO text independently of reconstructed judge prose."""

import copy
from functools import lru_cache
import hashlib
import json
import posixpath
import re
from urllib.parse import quote

from bs4 import BeautifulSoup, NavigableString

from corpus.sources.classic_bzoj_corpus_statements import digest, git_blob, input_path, signature
from corpus.sources.tjsct_corpus_statements import edition, normalized


REPOSITORY = 'https://github.com/nocow-cn/nocow-cn.github.io'
INDEX_FILE = 'index.php/USACO_Contest/index.html'
SELECTOR = '#bodyContent; complete problem-title-to-printfooter sibling range'


@lru_cache(maxsize=8)
def repository_tree(commit_body, tree_body, index_body):
    commit, tree = json.loads(commit_body), json.loads(tree_body)
    root = commit['commit']['tree']['sha']
    if tree.get('truncated') or tree['sha'] not in (root, commit['sha']):
        raise ValueError('The archive requires a complete matching native Git tree.')
    entries = {e['path']:e for e in tree['tree']}
    if (len(entries) != len(tree['tree']) or entries.get(INDEX_FILE, {}).get('type') != 'blob'
            or entries[INDEX_FILE]['sha'] != git_blob(index_body)):
        raise ValueError('The native contest index differs from its committed Git blob.')
    children = {}
    for entry in tree['tree']:
        children.setdefault(posixpath.dirname(entry['path']), []).append(entry)
    for directory, expected in [('',root), *[(p,e['sha']) for p,e in entries.items() if e['type']=='tree']]:
        members = sorted(children.get(directory, []), key=lambda e:
            (posixpath.basename(e['path'])+('/' if e['type']=='tree' else '')).encode())
        raw = b''.join(e['mode'].lstrip('0').encode()+b' '+posixpath.basename(e['path']).encode()
            + b'\0'+bytes.fromhex(e['sha']) for e in members)
        if hashlib.sha1(b'tree '+str(len(raw)).encode()+b'\0'+raw).hexdigest() != expected:
            raise ValueError('The archived repository does not reconstruct its committed Git tree objects.')
    return commit, entries


def snapshot(output, spec):
    repo = spec['repository']
    if repo.get('url') != REPOSITORY or not re.fullmatch('[0-9a-f]{40}',repo.get('revision','')):
        raise ValueError('The original statement needs its explicitly pinned archive repository.')
    directory = input_path(output, repo['snapshot_path'])
    blobs = []
    for name in ('commit.json','tree.json','index.html'):
        body = (directory/name).read_bytes()
        if digest(body) != repo.get(name+'_sha256'):
            raise ValueError('A retained archive repository or native index fingerprint changed.')
        blobs.append(body)
    commit, entries = repository_tree(*blobs)
    if (commit['sha'] != repo['revision']
            or commit.get('html_url') != REPOSITORY+'/commit/'+repo['revision']):
        raise ValueError('The original statement repository commit identity differs.')
    return entries, blobs[2], commit['commit']['tree']['sha']


def index_binding(index_body, code, problem, contest, problems):
    index = BeautifulSoup(index_body,'html5lib')
    anchors = index.select('a[href="/index.php/USACO/'+code+'"]')
    if len(anchors) != 1:
        raise ValueError('The original task code does not identify one published contest index entry.')
    anchor = anchors[0]
    tasks = anchor.find_parent('ul')
    division_node = tasks.parent if tasks else None
    division = ''.join(str(n) for n in division_node.contents if isinstance(n,NavigableString)).strip() if division_node else ''
    year, label, expected_division = edition(contest)
    season, month = anchor.find_previous('h2'), anchor.find_previous('h3')
    season_text = season.get_text(' ',strip=True) if season else ''
    month_text = month.get_text(' ',strip=True) if month else ''
    season_match = re.fullmatch(r'(20\d\d)-(20\d\d)',season_text)
    months = {'October':('October','October(Qualification)'), 'November':('November',),
        'December':('December',), 'January':('January',), 'February':('February','Feberary'),
        'March':('March',), 'US Open':('April(Open)',)}
    if (not season_match or int(season_match[2]) != int(season_match[1])+1
            or month_text not in months.get(label,()) or division.casefold() != expected_division
            or year != season_match[1 if label in ('October','November','December') else 2]):
        raise ValueError('The native archive index year, month or division differs from the catalog edition.')
    native_tasks = tasks.find_all('li',recursive=False)
    if len(native_tasks) != len(contest['problems']):
        raise ValueError('The native archive index does not cover the complete catalog contest lineup.')
    lineup = []
    for position,(node,member) in enumerate(zip(native_tasks,contest['problems'],strict=True),1):
        task = node.find('a',recursive=False)
        identity = re.fullmatch(r'(.+?)\(([a-z0-9]+)\)',task.get_text(' ',strip=True) if task else '')
        target = problems[member['problemId']]
        if (not identity or task.get('href') != '/index.php/USACO/'+identity[2]
                or str(member['index']) not in (str(position),chr(64+position))
                or not normalized(identity[1]) or normalized(identity[1]) != normalized(target['title'])):
            raise ValueError('An original task title, code or position differs from the complete catalog lineup.')
        lineup.append({'problem_id':target['id'],'index':member['index'],
            'native_title':identity[1],'native_task_code':identity[2],'native_href':task['href']})
    selected = [m for m in lineup if m['problem_id']==problem['id'] and m['native_task_code']==code]
    if len(selected) != 1:
        raise ValueError('The original source task code is bound to a different catalog problem.')
    return {'season':season_text,'month':month_text,'division':division,'lineup':lineup,
        'selected_index_DOM_sha256':digest(json.dumps(signature(tasks),ensure_ascii=False))}


def native_range(body, code, title, year):
    soup = BeautifulSoup(body,'html5lib')
    if (not soup.title or soup.title.get_text(' ',strip=True) != 'NOCOW - USACO:'+code
            or len(soup.select('h1.firstHeading')) != 1
            or soup.select_one('h1.firstHeading').get_text(' ',strip=True) != 'USACO:'+code):
        raise ValueError('The archived document heading or native task code differs.')
    containers = soup.select('#bodyContent')
    if len(containers) != 1:
        raise ValueError('The archived statement requires one native body container.')
    container = containers[0]
    children = list(container.contents)
    starts = [i for i,n in enumerate(children) if getattr(n,'name',None)=='p'
        and re.fullmatch(re.escape(title)+r' \[[^\]\n]+, '+re.escape(year)+r'\]',n.get_text(' ',strip=True))]
    ends = [i for i,n in enumerate(children) if getattr(n,'name',None)=='div' and 'printfooter' in n.get('class',[])]
    if len(starts)!=1 or len(ends)!=1 or starts[0]>=ends[0]:
        raise ValueError('The original title, printed credit/year or complete source range is ambiguous.')
    nodes = children[starts[0]:ends[0]]
    article = soup.new_tag('article',attrs={'class':'nocow-archive-statement'})
    for node in nodes:
        article.append(copy.deepcopy(node))
    if article.select('img,script,style,svg,math,canvas,iframe,object,embed,video,audio,form'):
        raise ValueError('The original archive has media or active/math content needing another preservation profile.')
    if any(k.lower().startswith('on') for n in article.find_all(True) for k in n.attrs):
        raise ValueError('The original archive contains unreviewed native event attributes.')
    text = article.get_text()
    if any(label not in text for label in ('PROBLEM NAME: '+code,'INPUT FORMAT:',
            'OUTPUT FORMAT:','SAMPLE INPUT','SAMPLE OUTPUT')):
        raise ValueError('The complete original task name, input/output or sample labels are missing.')
    if any(not pre.get_text().strip() for pre in article.select('pre')):
        raise ValueError('An original source code or interaction block is empty.')
    if article.select('a[href]') or re.search(r'\$|\\\(|\\\[',text):
        raise ValueError('Native source links or TeX require another explicit archive rendering profile.')
    credits, license_node = soup.select('#credits'), soup.select('#copyright')
    if (len(credits)!=1 or len(license_node)!=1 or not credits[0].get_text(strip=True)
            or 'GNU Free Documentation License 1.2' not in license_node[0].get_text(' ',strip=True)
            or not license_node[0].select_one('a[href="http://www.gnu.org/copyleft/fdl.html"]')):
        raise ValueError('The archived original requires its native revision credit and license context.')
    locator = {'selector':SELECTOR,'native_task_code':code,
        'start_native_child':starts[0],'end_native_child_exclusive':ends[0]}
    context = {'native_printed_title_and_credit':nodes[0].get_text(' ',strip=True),
        'native_range_DOM_sha256':digest(json.dumps([signature(n) for n in nodes],ensure_ascii=False)),
        'preformatted_text_sha256':[digest(p.get_text()) for p in article.select('pre')],
        'native_revision_credit_text':credits[0].get_text(' ',strip=True),
        'native_revision_credit_DOM_sha256':digest(json.dumps(signature(credits[0]),ensure_ascii=False)),
        'native_license_text':license_node[0].get_text(' ',strip=True),
        'native_license_DOM_sha256':digest(json.dumps(signature(license_node[0]),ensure_ascii=False)),
        'native_printfooter_text':children[ends[0]].get_text(' ',strip=True),
        'native_revision_last_editor_is_not_original_authorship':True}
    return article,locator,context


def statement(output, spec, problem, contest, contests, problems):
    from corpus.sources.qoj_corpus_statements import ARCHIVE_FAMILY, literal_markdown, native_identity, retained_body

    entries,index_body,root_tree = snapshot(output,spec)
    member = spec.get('file','')
    file_match = re.fullmatch(r'index\.php/USACO%3a([a-z0-9]+)/index\.html',member)
    if not file_match or not spec.get('review_note'):
        raise ValueError('The archive requires its exact original task-code file and source review.')
    code = file_match[1]
    body = retained_body(output,spec)
    if entries.get(member,{}).get('type')!='blob' or entries[member]['sha']!=git_blob(body):
        raise ValueError('The original statement differs from its committed native source blob.')
    url = 'https://raw.githubusercontent.com/nocow-cn/nocow-cn.github.io/'+spec['repository']['revision']+'/'+quote(member,safe='/')
    if spec.get('url') != url:
        raise ValueError('The original source URL differs from its pinned repository file.')
    judge = native_identity(output,spec['judge_context'],problem,contest)
    index = index_binding(index_body,code,problem,contest,problems)
    year,_,_ = edition(contest)
    article,locator,context = native_range(body,code,problem['title'],year)
    review = spec['archive_review']
    mode = 'interactive' if re.search(r'\binteractive (?:task|problem)\b',article.get_text(),re.I) else 'batch'
    expected = {'version':1,'source_sha256':digest(body),'task_mode':mode,
        'native_range_DOM_sha256':context['native_range_DOM_sha256'],
        'preformatted_text_sha256':context['preformatted_text_sha256'],'review_note':review.get('review_note')}
    if review!=expected or not review['review_note']:
        raise ValueError('The original statement range, code/dialog whitespace or task mode differs from its review.')
    markdown = literal_markdown([article])
    lowered = BeautifulSoup(markdown,'html5lib').select_one('.qoj-native-source')
    locator['repository_file'] = member
    binding = {'version':2,'catalog_problem_id':problem['id'],'native_problem_id':code,
        'canonical_judge_problem_id':judge['qid'],'canonical_judge_url':judge['canonical'],
        'contest_id':contest['id'],'native_contest_url':judge['native_contest'],
        'native_contest_title':contest['title'],'source_url':url,'source_path':spec['source_path'],
        'source_sha256':digest(body),'file':member,'native_source_git_blob_sha1':git_blob(body),
        'repository':spec['repository'],'native_root_tree_sha1':root_tree,'native_index':index,
        'judge_context':spec['judge_context'],'judge_context_is_identity_only_not_merged_prose':True,
        'archive_review':review,'review_note':spec['review_note'],'task_mode':mode,
        'source_status':'archived-original-text','source_representation':'complete original native HTML sibling range including raw text; no merged reconstructed prose',
        'native_DOM_sha256':digest(json.dumps([signature(article)],ensure_ascii=False)),
        'native_formulas':[],'native_math_profile':'native literal ASCII; no TeX preprocessing',
        'images':[],'attachments':[],'language':'en',**context}
    return {'body':body,'markdown':markdown,'binding':binding,'source_family':ARCHIVE_FAMILY,
        'locator':locator,'assets':[],'asset_bytes':{},'attachment_bytes':{},'native_parts':[lowered],
        # The literal HTML serialization compensates HTML5's initial-LF rule.
        # Re-serializing the parsed DOM would strip another leading source LF.
        'visible_text':lowered.get_text(),'lowered_html':markdown,'parts':[article]}
