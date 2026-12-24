"""Review pinned BOI Markdown editorials, linked resources and derived PDFs."""
import base64
import copy
import hashlib
import html
import json
from pathlib import Path, PurePosixPath
import re
import struct
import unicodedata
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
import fitz

from corpus.sources.import_usaco_corpus_html import MARKDOWN, pandoc
from corpus.sources.published_corpus_pdfs import NATIVE_TEXT_FORMATS, TEXT_FORMAT, git_blob, publication_binding, snapshot_directory, source_urls

RENDER_VERSION = 1
FONT_FILES = {'font.otf':'latinmodern-math.otf', 'license.txt':'GUST-FONT-LICENSE.txt', 'provenance.json':'provenance.json'}


def digest(body):
    return hashlib.sha256(body).hexdigest()


def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value)
                   if not c.isspace() and unicodedata.category(c) != 'Cf')


def ast(body):
    return json.loads(pandoc(body, MARKDOWN, 'json', '--preserve-tabs'))


def nodes(value, kind):
    result = []
    if isinstance(value, dict):
        if value.get('t') == kind:
            result.append(value)
        for child in value.values():
            result.extend(nodes(child, kind))
    elif isinstance(value, list):
        for child in value:
            result.extend(nodes(child, kind))
    return result


def resource_url(source, resource):
    member = resource['file']
    if (not re.fullmatch(r'editions/\d{4}/[A-Za-z0-9_-]+\.txt', member)
            or PurePosixPath(member).parent != PurePosixPath(source['file']).parent
            or resource.get('kind') != 'linked-text'
            or not re.fullmatch('[0-9a-f]{64}', resource.get('sha256', ''))
            or not re.fullmatch('[0-9a-f]{40}', resource.get('git_blob_sha1', ''))):
        raise ValueError('Repository Markdown has an invalid linked resource.')
    return source_urls(source)[0].rsplit('/', 1)[0] + '/' + PurePosixPath(member).name


def source_extension(source):
    return 'source.txt' if source.get('binding_format') == TEXT_FORMAT else 'source.md'


def source_text(source, original):
    encoding = source.get('encoding') if source.get('binding_format') == TEXT_FORMAT else 'utf-8-sig'
    if encoding not in ('utf-8-sig', 'windows-1252'):
        raise ValueError('Native text requires an explicit supported source encoding.')
    body = original.decode(encoding)
    return body.replace('\r\n', '\n').replace('\r', '\n')


def markdown(source, original):
    if (source.get('binding_format') not in NATIVE_TEXT_FORMATS
            or digest(original) != source['source_sha256'] or git_blob(original) != source['git_blob_sha1']):
        raise ValueError('Native repository Markdown bytes differ from the pinned source.')
    source_urls(source)
    body = source_text(source, original)
    if source.get('binding_format') == TEXT_FORMAT:
        if source.get('resources'):
            raise ValueError('Native plain text cannot declare Markdown resource bindings.')
        # The original is plain text: retain its quotes, spacing and notation
        # literally, including any characters that Markdown would interpret.
        fence = '`' * max(3, 1 + max((len(run) for run in re.findall(r'`+', body)), default=0))
        converted = fence + 'text\n' + body + '\n' + fence + '\n'
        blocks = ast(converted)['blocks']
        if len(blocks) != 1 or blocks[0]['t'] != 'CodeBlock' or blocks[0]['c'][1] != body:
            raise ValueError('Native plain-text conversion changed source characters or whitespace.')
        return converted
    document = ast(body)
    if (nodes(document, 'Image') or nodes(document, 'RawBlock') or nodes(document, 'RawInline')):
        raise ValueError('Repository Markdown images and raw HTML require explicit asset review.')
    resources = source.get('resources', [])
    if not isinstance(resources, list) or len({r['file'] for r in resources}) != len(resources):
        raise ValueError('Repository Markdown has duplicate or invalid linked resources.')
    replacements = {PurePosixPath(r['file']).name:resource_url(source, r) for r in resources}
    expected = copy.deepcopy(document)
    relative_links = {}
    for link in nodes(expected, 'Link'):
        target = link['c'][2][0]
        if urlsplit(target).scheme:
            if urlsplit(target).scheme not in ('http', 'https'):
                raise ValueError('Repository Markdown has an unsupported external link.')
            continue
        if target not in replacements:
            raise ValueError('A relative Markdown link lacks a pinned resource.')
        relative_links[target] = relative_links.get(target, 0) + 1
        link['c'][2][0] = replacements[target]
    if set(relative_links) != set(replacements):
        raise ValueError('Repository Markdown has an unreferenced resource binding.')
    for target, count in relative_links.items():
        literal = '](' + target + ')'
        if body.count(literal) != count:
            raise ValueError('This Markdown link syntax needs a separate source-location review.')
        body = body.replace(literal, '](' + replacements[target] + ')')
    if ast(body) != expected:
        raise ValueError('Markdown conversion changed source prose, math, tables or code.')
    return body


def validate_publication(output, source, problem, memberships, contests, original):
    if not contests or source.get('role') != 'editorial' or source.get('kind') not in (None, 'community'):
        raise ValueError('Native Markdown needs its contest, editorial role and reviewed publication kind.')
    url = publication_binding(output, source, problem, memberships, contests)
    content = source.get('content_review', {})
    if (set(content) != {'status','context','statement_url','statement_sha256','native_anchors','differences','notes'}
            or content['status'] != 'applicable' or content['context'] not in ('solution-notes','proposal-analysis')
            or not isinstance(content['notes'], str) or not content['notes'].strip()
            or not isinstance(content['differences'], list)
            or any(not isinstance(v, str) or not v.strip() for v in content['differences'])
            or (content['context'] == 'proposal-analysis' and not content['differences'])
            or not isinstance(content['native_anchors'], list) or len(content['native_anchors']) < 2):
        raise ValueError('Native Markdown needs an applicable final-statement content review.')
    contest = contests[source['contest_id']]
    materials = [m for m in contest.get('problemMaterials', []) if m.get('problemId') == problem['id']
                 and m['role'] == 'statement' and m['url'] == content['statement_url']]
    archives = json.loads((output/'inputs/archive-index.json').read_text())
    if (len(materials) != 1 or not re.fullmatch('[0-9a-f]{64}', content['statement_sha256'])
            or archives.get(materials[0].get('archiveId'), {}).get('sha256') != content['statement_sha256']):
        raise ValueError('Repository Markdown lost its final statement binding.')
    lines = source_text(source, original).splitlines()
    for anchor in content['native_anchors']:
        first, last, text = anchor.get('first_line'), anchor.get('last_line'), anchor.get('text')
        if (type(first) is not int or type(last) is not int or not 1 <= first <= last <= len(lines)
                or not isinstance(text, str) or not text.strip() or '\n'.join(lines[first-1:last]) != text):
            raise ValueError('Native Markdown source-line evidence changed.')
    if 'unofficial' in source_text(source, original).casefold() and source['kind'] != 'community':
        raise ValueError('The source unofficial disclaimer must retain community classification.')
    directory = snapshot_directory(output, source)
    tree = {r['path']:r for r in json.loads((directory/'tree.json').read_text())['tree']}
    for resource in source.get('resources', []):
        resource_url(source, resource)
        if tree.get(resource['file'], {}).get('sha') != resource['git_blob_sha1'] or tree[resource['file']]['type'] != 'blob':
            raise ValueError('The linked Markdown resource is absent from its pinned tree.')
    return url


def has_math_table(body):
    if len(body) < 12 or body[:4] not in (b'OTTO', b'\0\1\0\0'):
        return False
    count = struct.unpack('>H', body[4:6])[0]
    return len(body) >= 12+16*count and any(body[12+i*16:16+i*16] == b'MATH' for i in range(count))


def validate_fonts(fonts):
    if (not has_math_table(fonts['font.otf']) or not fonts['license.txt'].strip()
            or json.loads(fonts['provenance.json']).get('font_sha256') != digest(fonts['font.otf'])):
        raise ValueError('Reviewed math font bytes, MATH table, license or provenance do not agree.')


def math_texts(fragment):
    result = []
    for node in fragment.select('math'):
        annotation = node.select_one('annotation[encoding="application/x-tex"]')
        if annotation is None:
            raise ValueError('Rendered math lost its editable TeX annotation.')
        visible = copy.deepcopy(node)
        for extra in visible.select('annotation'):
            extra.decompose()
        result.append((annotation.get_text(), visible.get_text()))
    return result


def semantic_text(value, mathematics):
    if isinstance(value, list):
        return ''.join(semantic_text(v, mathematics) for v in value)
    if not isinstance(value, dict):
        return ''
    kind, content = value.get('t'), value.get('c')
    if kind == 'Str':
        return content
    if kind in ('Space','SoftBreak','LineBreak'):
        return ' '
    if kind in ('Code','CodeBlock'):
        return content[1]
    if kind == 'Math':
        return mathematics[content[1]]
    return ''.join(semantic_text(v, mathematics) for v in value.values())


def table_grids(document, mathematics):
    result = []
    for node in nodes(document, 'Table'):
        data = node['c']
        rows = list(data[3][1])
        for body in data[4]:
            rows.extend(body[2]); rows.extend(body[3])
        rows.extend(data[5][1])
        grid = []
        for row in rows:
            cells = []
            for cell in row[1]:
                if cell[2:4] != [1,1]:
                    raise ValueError('Spanning Markdown table cells need a separate layout review.')
                cells.append(' '.join(semantic_text(cell[4], mathematics).split()))
            grid.append(cells)
        result.append(grid)
    return result


def document_html(body, font, language):
    if not has_math_table(font):
        raise ValueError('Repository Markdown needs an OpenType font with a MATH table.')
    fragment = pandoc(body, MARKDOWN, 'html', '--mathml', '--preserve-tabs')
    soup = BeautifulSoup(fragment, 'lxml')
    if soup.select('merror, img, iframe, object, script'):
        raise ValueError('Markdown rendering has unsupported math or media.')
    original_math = [n['c'][1] for n in nodes(ast(body), 'Math')]
    if [tex for tex, _ in math_texts(soup)] != original_math:
        raise ValueError('Rendered HTML changed the source TeX expressions.')
    encoded = base64.b64encode(font).decode()
    # Chromium draws ordinary disc markers as paths. Use the same visible
    # bullet as text so PDF extraction can independently verify every item.
    list_style = 'ul{list-style-type:"• "}' if soup.find('ul') else ''
    document = ('<!doctype html><html lang="'+html.escape(language)+'"><meta charset="utf-8"><style>'
        '@font-face{font-family:CorpusRepositoryMath;src:url(data:font/otf;base64,'+encoded+')} '
        'body{margin:0;width:680px;font:11pt/1.4 serif;color:#111;background:white;hyphens:none}'
        'math{font-family:CorpusRepositoryMath}pre{font:8pt/1.35 monospace;white-space:pre;break-inside:avoid}'
        'table{border-collapse:collapse;margin:1em 0}th,td{border:1px solid #888;padding:3px 7px;text-align:left}'
        'a{color:#0645ad}h1,h2,h3,h4{break-after:avoid}'+list_style+'</style><body><article id="corpus-source">'
        +fragment+'</article></body></html>')
    return document


def pdf_text(body):
    with fitz.open(stream=body) as document:
        if not document.is_pdf or len(document) != 1 or document.needs_pass:
            raise ValueError('Native Markdown rendering must retain one complete unsplit source page.')
        return document[0].get_text(), [link['uri'] for link in document[0].get_links() if link['kind'] == fitz.LINK_URI]


def render(browser, body, font, language):
    document = ast(body)
    rendered = document_html(body, font, language)
    fragment = BeautifulSoup(rendered, 'lxml')
    mathematics = dict(math_texts(fragment))
    expected_text = semantic_text(document['blocks'], mathematics)
    expected_code = [node['c'][1] for node in nodes(document, 'CodeBlock')]
    expected_tables = table_grids(document, mathematics)
    expected_links = [node['c'][2][0] for node in nodes(document, 'Link')]
    page = browser.new_page(viewport={'width':680,'height':1000},java_script_enabled=False,offline=True)
    try:
        page.set_content(rendered)
        # Text-only sources do not reference the math font in a visible node.
        # Load it explicitly so their font provenance is still checked.
        page.evaluate('document.fonts.load("11pt CorpusRepositoryMath")')
        page.evaluate('document.fonts.ready')
        if not page.evaluate('Array.from(document.fonts).some(f=>f.family==="CorpusRepositoryMath" && f.status==="loaded")'):
            raise ValueError('Chromium did not load the reviewed mathematics font.')
        projected = page.locator('#corpus-source').evaluate('''x=>{let n=x.cloneNode(true);for(let m of n.querySelectorAll('math')){for(let a of m.querySelectorAll('annotation'))a.remove();m.replaceWith(m.textContent)}return n.textContent}''')
        code = page.locator('pre code').all_text_contents()
        grids = page.locator('table').evaluate_all('(xs)=>xs.map(t=>Array.from(t.rows,r=>Array.from(r.cells,c=>c.textContent.trim())))')
        if (normalized(projected) != normalized(expected_text) or code != expected_code
                or grids != expected_tables or page.locator('a[href]').evaluate_all('(xs)=>xs.map(x=>x.href)') != expected_links):
            raise ValueError('Browser rendering changed Markdown prose, table cells, code spacing or links.')
        if not page.locator('pre,table,math').evaluate_all('(xs)=>xs.every(x=>x.getBoundingClientRect().left>=-.1 && x.getBoundingClientRect().right<=680.1 && x.scrollWidth<=x.clientWidth+1)'):
            raise ValueError('A Markdown formula, table or text diagram overflows the printable width.')
        height = page.evaluate('document.documentElement.scrollHeight')
        millimeters = (height+2)*25.4/96+30
        if millimeters > 4000:
            raise ValueError('Native Markdown exceeds the bounded complete-page height.')
        metrics = page.locator('math').evaluate_all('(xs)=>xs.map(x=>({tex:x.querySelector("annotation").textContent,width:x.getBoundingClientRect().width,height:x.getBoundingClientRect().height}))')
        if any(v['width'] <= 0 or v['height'] <= 0 for v in metrics):
            raise ValueError('A native mathematical expression is invisible.')
        pdf = page.pdf(width='210mm',height=f'{millimeters}mm',margin={s:'15mm' for s in ('top','right','bottom','left')})
    finally:
        page.close()
    actual_text, links = pdf_text(pdf)
    bullets = sum(len(n['c']) for n in nodes(document, 'BulletList'))
    if (actual_text.count('•') != bullets or normalized(actual_text.replace('•','')) != normalized(expected_text)
            or links != expected_links):
        raise ValueError('Derived PDF text, mathematical glyphs or links differ from the native Markdown.')
    return pdf, rendered, {'render_version':RENDER_VERSION,'source_math':list(mathematics.items()),
        'math_expressions':metrics,'source_code_blocks':expected_code,'source_table_grids':expected_tables,
        'source_links':expected_links,'source_bullets':bullets,'semantic_text':expected_text,
        'all_browser_content_and_pdf_glyphs_match':True,'math_font_loaded':True,'complete_pdf_pages':1}


def validate_review(output, source, problem, memberships, contests):
    prefix = output/'inputs/repository-editorials'/problem['id']/'editorial'
    receipt = prefix.with_suffix('.json')
    if not receipt.is_file():
        raise ValueError('Registered native Markdown is missing its source receipt.')
    review_bytes = receipt.read_bytes()
    review = json.loads(review_bytes)
    if (review.get('binding') != source or review.get('render_version') != RENDER_VERSION
            or review.get('kind') != source['kind'] or review.get('assets') != [] or review.get('issues') != []):
        raise ValueError('Native Markdown review differs from its source registry.')
    original_key = source_extension(source)
    parts = {ext:prefix.with_suffix('.'+ext).read_bytes() for ext in (original_key,'md','html','pdf','render.json')}
    if any(digest(body) != review.get(ext+'_sha256') for ext,body in parts.items()):
        raise ValueError('Reviewed native Markdown artifacts changed.')
    url = validate_publication(output, source, problem, memberships, contests, parts[original_key])
    expected = markdown(source, parts[original_key])
    if parts['md'].decode() != expected:
        raise ValueError('Native Markdown content no longer matches its source.')
    font_parts = review.get('font_parts', {})
    if set(font_parts) != set(FONT_FILES):
        raise ValueError('Native Markdown rendering lost its font provenance or license.')
    fonts = {}
    for name, record in font_parts.items():
        relative = Path(record['path'])
        path = (output/relative).resolve()
        if relative.is_absolute() or not path.is_relative_to((output/'inputs/repository-editorials/renderers').resolve()):
            raise ValueError('Renderer font provenance escapes saved inputs.')
        fonts[name] = path.read_bytes()
        if digest(fonts[name]) != record['sha256']:
            raise ValueError('The reviewed rendering font assets changed.')
    validate_fonts(fonts)
    if parts['html'].decode() != document_html(expected, fonts['font.otf'],source['language']):
        raise ValueError('Derived Markdown HTML differs from its reviewed rendering.')
    report = json.loads(parts['render.json'])
    soup = BeautifulSoup(parts['html'],'lxml')
    document = ast(expected)
    mathematics = dict(math_texts(soup))
    expected_text = semantic_text(document['blocks'], mathematics)
    text, links = pdf_text(parts['pdf'])
    bullets = sum(len(n['c']) for n in nodes(document,'BulletList'))
    if (report.get('render_version') != RENDER_VERSION or report.get('semantic_text') != expected_text
            or report.get('source_math') != [list(pair) for pair in mathematics.items()]
            or report.get('source_code_blocks') != [n['c'][1] for n in nodes(document,'CodeBlock')]
            or report.get('source_table_grids') != table_grids(document, mathematics)
            or report.get('source_links') != links
            or links != [n['c'][2][0] for n in nodes(document,'Link')]
            or text.count('•') != bullets or normalized(text.replace('•','')) != normalized(expected_text)
            or not report.get('all_browser_content_and_pdf_glyphs_match') or not report.get('math_font_loaded')):
        raise ValueError('Native Markdown rendering no longer retains its source content.')
    source_parts = [{'url':url,'path':str(prefix.with_suffix('.'+original_key).relative_to(output)),'sha256':source['source_sha256']}]
    directory = snapshot_directory(output,source)
    for name, fingerprint in [('readme.md',source['readme_sha256']),('commit.json',source['commit_sha256']),('tree.json',source['tree_sha256'])]:
        source_parts.append({'path':str((directory/name).relative_to(output)),'sha256':fingerprint})
    for resource in source.get('resources',[]):
        relative = Path('inputs/repository-editorials')/problem['id']/'resources'/(resource['sha256']+PurePosixPath(resource['file']).suffix)
        body = (output/relative).read_bytes()
        if digest(body) != resource['sha256'] or git_blob(body) != resource['git_blob_sha1']:
            raise ValueError('The linked native Markdown resource changed.')
        source_parts.append({'url':resource_url(source,resource),'path':str(relative),'sha256':resource['sha256'],
                             'repository_file':resource['file'],'kind':'linked-text'})
    content = source['content_review']
    detail = {'url':url,'language':source['language'],'material_id':None,'archive_id':None,
        'source_sha256':source['source_sha256'],'method':'markdown','scope':'problem','contest_id':source['contest_id'],
        'locator':{'repository':source['repository_url'],'revision':source['revision'],'file':source['file'],
            'layout':'native-plain-text' if source.get('binding_format') == TEXT_FORMAT else 'native-markdown'},
        'editorial_kind':source['kind'],
        'source_family':'repository-text' if source.get('binding_format') == TEXT_FORMAT else 'repository-markdown','source_parts':source_parts,
        'publication_context':{'kind':content['context'],'differences':content['differences'],
            'statement_url':content['statement_url'],'statement_sha256':content['statement_sha256']},
        'native_markdown_review':{'path':str(receipt.relative_to(output)),'sha256':digest(review_bytes)}}
    if source.get('binding_format') == TEXT_FORMAT:
        detail['locator']['encoding'] = source['encoding']
    return {'source':detail,'markdown':expected,'pdf':parts['pdf'],'review':review}


def import_editorial(output, source_dir, source, problem, memberships, contests, browser, font_dir):
    from corpus.export_problem_corpus import json_text, write_file
    prefix = output/'inputs/repository-editorials'/problem['id']/'editorial'
    if prefix.with_suffix('.json').exists():
        validate_review(output,source,problem,memberships,contests)
        return 'cached'
    directory = snapshot_directory(output,source)
    for name in ('readme.md','commit.json','tree.json'):
        write_file(directory/name,(source_dir/name).read_bytes(),keep=True)
    member = (source_dir/source['file']).resolve()
    if not member.is_relative_to(source_dir.resolve()):
        raise ValueError('The native Markdown member escapes its saved snapshot.')
    original = member.read_bytes()
    validate_publication(output,source,problem,memberships,contests,original)
    body = markdown(source,original)
    if font_dir is None:
        raise ValueError('Native Markdown import requires --font-dir with the reviewed mathematics font assets.')
    font_parts, fonts = {}, {}
    for name, original_name in FONT_FILES.items():
        fonts[name] = (font_dir/original_name).read_bytes()
    validate_fonts(fonts)
    font_key = digest(fonts['font.otf'])
    for name, content in fonts.items():
        relative = Path('inputs/repository-editorials/renderers')/font_key/name
        write_file(output/relative,content,keep=True)
        font_parts[name] = {'path':str(relative),'sha256':digest(content)}
    for resource in source.get('resources',[]):
        member = (source_dir/resource['file']).resolve()
        if not member.is_relative_to(source_dir.resolve()):
            raise ValueError('The linked resource escapes its saved snapshot.')
        data = member.read_bytes()
        if digest(data) != resource['sha256'] or git_blob(data) != resource['git_blob_sha1']:
            raise ValueError('The incoming linked Markdown resource differs from its pinned blob.')
        relative = Path('inputs/repository-editorials')/problem['id']/'resources'/(resource['sha256']+PurePosixPath(resource['file']).suffix)
        write_file(output/relative,data,keep=True)
    pdf, rendered, report = render(browser,body,fonts['font.otf'],source['language'])
    parts = {source_extension(source):original,'md':body.encode(),'html':rendered.encode(),'pdf':pdf,'render.json':json_text(report).encode()}
    review = {'binding':source,'render_version':RENDER_VERSION,'kind':source['kind'],'font_parts':font_parts,
        'assets':[],'issues':[],**{ext+'_sha256':digest(data) for ext,data in parts.items()}}
    for ext, data in parts.items():
        write_file(prefix.with_suffix('.'+ext),data,keep=True)
    write_file(prefix.with_suffix('.json'),json_text(review).encode(),keep=True)
    validate_review(output,source,problem,memberships,contests)
    return 'checked'
