"""Bind native QOJ statements, legacy math and required downloadable assets."""

from collections import Counter
import copy
from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup, NavigableString
import fitz
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from corpus.sources.classic_bzoj_corpus_statements import digest, input_path, signature, visible, verify_pdf as verify_opaque_pdf

FAMILY = 'qoj-native-html'
SELECTOR = 'h1.page-header, article.uoj-article'
RENDER_VERSION = 1
EXTENDED_RENDER_VERSION = 2
ARCHIVE_FAMILY = 'qoj-bound-archive-html'
CONFIG_SHA256 = '3e52c2db34745960b5c2926b9cccd89438cb3b9db4f7d0a239d19bfea58e1252'
PARSER_FILES = {
    'MathJax.js': '0d588838c61dc2533f6b1aa81833de5327f4bab2e81cc3784000812b2079f14c',
    'config/TeX-AMS-MML_HTMLorMML-full.js': '39364adf081d90db911202311fc8fcb8870ed9d55a1b200ef25198a84514a154',
    'extensions/toMathML.js': '2525fb4ad35a2e9d29153330a1a66e80c18fb98778804edac9af5f770791e119',
    'LICENSE': 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30',
    'jax/element/mml/optable/BasicLatin.js': '88076804e6d331db3a7d1c1b82565016b1fab7fe9d79c7131e6c1602c6b9818d',
    'jax/element/mml/optable/MathOperators.js': 'ab8ab191a688ead81b6f1133df00d4963ef5345e216f6bae6f72eaddbb3aea78',
    'extensions/TeX/mathchoice.js': 'b8c91017d077112f5ba5839f0ea76ea4a7abe41ad7690b7c4ba7f9230543663b',
}
CSS = '''
html, body { margin: 0; padding: 0; }
body { font: 11pt/1.4 serif; color: #111; background: white; }
pre { font: 10pt/1.35 monospace; white-space: pre; tab-size: 8; }
math { font-family: math; }
.center-block { display: block; margin-left: auto; margin-right: auto; }
* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
'''


def verify_pdf(document, selected):
    # The legacy verifier independently checks all text, links, bounds and RGB.
    # Version two additionally checks the separate native alpha samples.
    from corpus.sources.qoj_corpus_images import comparison_selected, verify_alpha

    comparison = comparison_selected(selected)
    jpeg_proof = {}
    if selected.get('binding', {}).get('archive_format') == 'usaco-release-zip-v1':
        from corpus.sources.usaco_release_zip import verify_native_jpegs
        comparison, jpeg_proof = verify_native_jpegs(document, comparison)
    proof = verify_opaque_pdf(document, comparison)
    proof.update(jpeg_proof)
    proof.update(verify_alpha(document, selected))
    if selected.get('binding', {}).get('attachments'):
        from corpus.sources.native_usaco_required_data import verify_required_data
        proof.update(verify_required_data(document, selected))
    if selected.get('parts') and 'usaco-release-statement' in selected['parts'][0].get('class', []):
        from corpus.sources.usaco_release_zip import verify_statement_grid
        proof.update(verify_statement_grid(document, selected))
    return proof


def retrieved_url(canonical, retrieved):
    before, after = urlsplit(canonical), urlsplit(retrieved)
    if (before.scheme != 'https' or before.netloc != 'qoj.ac'
            or after.scheme != 'https' or after.netloc not in ('qoj.ac', 'relia.uk')
            or (before.path, before.query, before.fragment) != (after.path, after.query, after.fragment)):
        raise ValueError('A QOJ alternate source must retain its canonical path, query and problem identity.')


def parser_binding(output, spec):
    if set(spec) != {'path', 'version', 'files'} or spec['version'] != '2.7.9' or spec['files'] != PARSER_FILES:
        raise ValueError('The native math profile requires the pinned MathJax 2.7.9 reference parser.')
    directory = input_path(output, spec['path'])
    for relative, expected in PARSER_FILES.items():
        if digest((directory / relative).read_bytes()) != expected:
            raise ValueError('A retained reference parser file changed.')
    return directory


def literal_markdown(parts):
    original = [signature(p) for p in parts]
    copies = copy.deepcopy(parts)
    for part in copies:
        for pre in part.select('pre,listing,textarea'):
            if pre.contents and isinstance(pre.contents[0], NavigableString) and pre.contents[0].startswith('\n'):
                pre.contents[0].replace_with('\n' + str(pre.contents[0]))
    fragment = '<div class="qoj-native-source">' + ''.join(str(p) for p in copies) + '</div>'
    markdown = fragment.replace('\n', '&#10;') + '\n'
    parsed = BeautifulSoup(markdown, 'html5lib').select_one('.qoj-native-source')
    if [signature(p) for p in parsed.find_all(recursive=False)] != original:
        raise ValueError('Native Markdown serialization changed source attributes, text or whitespace.')
    return markdown


@lru_cache(maxsize=256)
def lower_math(markdown, config, parser_directory):
    """Reconstruct native math independently, including during corpus checks."""
    result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--lower-math', parser_directory],
        input=json.dumps({'markdown': markdown, 'config': config}), text=True,
        capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError('Native reference math reconstruction failed: ' + result.stderr[-3000:])
    return json.loads(result.stdout)


def lower_math_worker(directory, request):
    from playwright.sync_api import sync_playwright

    if digest(request['config']) != CONFIG_SHA256:
        raise ValueError('The native MathJax configuration requires a separate profile review.')
    directory = Path(directory)
    for relative, expected in PARSER_FILES.items():
        if digest((directory / relative).read_bytes()) != expected:
            raise ValueError('The reference parser differs from its pinned upstream bytes.')
    with sync_playwright() as runtime, runtime.chromium.launch(headless=True) as browser:
        page = browser.new_page(offline=True)
        page.set_content('<!doctype html><html><head><meta charset="utf-8"></head><body>'
                         + request['markdown'] + '</body></html>', wait_until='domcontentloaded', timeout=15000)
        before_pre = page.locator('.qoj-native-source pre').all_text_contents()
        page.evaluate('''() => {window.MathJax={skipStartupTypeset:true,delayStartupUntil:'configured',
            jax:['input/TeX'],extensions:[],showProcessingMessages:false,messageStyle:'none'};}''')
        page.add_script_tag(path=str(directory / 'MathJax.js'))
        page.add_script_tag(path=str(directory / 'config/TeX-AMS-MML_HTMLorMML-full.js'))
        # Only the exact, allowlisted configuration above is executed offline.
        page.evaluate('code => {Function(code)();}', request['config'])
        page.evaluate('MathJax.Hub.Configured()')
        page.wait_for_function('typeof MathJax.InputJax.TeX.Parse === "function"', timeout=15000)
        page.add_script_tag(path=str(directory / 'extensions/toMathML.js'))
        page.wait_for_function('typeof MathJax.ElementJax.mml.mbase.prototype.toMathML === "function"', timeout=15000)
        for relative in ('jax/element/mml/optable/BasicLatin.js', 'jax/element/mml/optable/MathOperators.js',
                         'extensions/TeX/mathchoice.js'):
            page.add_script_tag(path=str(directory / relative))
        result = page.evaluate('''() => {
            MathJax.Extension.tex2jax.PreProcess(document.querySelector('article'));
            const formulas=[];
            for(const script of [...document.querySelectorAll('article script[type^="math/tex"]')]) {
                const tex=script.textContent, display=script.type.includes('mode=display');
                const node=MathJax.InputJax.TeX.Parse(tex).mml();
                const root=MathJax.ElementJax.mml(node).root;
                root.display=display?'block':'inline';
                const mathml=root.toMathML('');
                const parsed=new DOMParser().parseFromString(mathml,'application/xml');
                if(parsed.querySelector('parsererror'))throw Error('Invalid reference MathML');
                const previous=script.previousSibling;
                if(previous?.nodeType===1 && previous.matches('.MathJax_Preview'))previous.remove();
                script.replaceWith(document.importNode(parsed.documentElement,true));
                formulas.push({tex,display,mathml});
            }
            return {formulas,html:document.querySelector('.qoj-native-source').outerHTML};
        }''')
        if page.locator('.qoj-native-source pre').all_text_contents() != before_pre:
            raise ValueError('The native math preprocessor changed source samples or code.')
    return result


def retained_body(output, spec):
    body = input_path(output, spec['source_path']).read_bytes()
    if digest(body) != spec['source_sha256']:
        raise ValueError('A retained QOJ source differs from its reviewed bytes.')
    return body


def source_structure(article):
    """Fingerprint complete native sections without moving or rewriting them."""
    headings = article.select('h3,h4')
    sections = []
    for heading in headings:
        nodes = [heading]
        for node in heading.next_siblings:
            if getattr(node, 'name', None) == 'h3' or (heading.name == 'h4' and getattr(node, 'name', None) == 'h4'):
                break
            nodes.append(node)
        sections.append({'level': heading.name, 'heading': heading.get_text(' ', strip=True),
            'native_DOM_sha256': digest(json.dumps([signature(n) for n in nodes], ensure_ascii=False))})
    return {'h3': [h.get_text(' ', strip=True) for h in article.select('h3')],
        'h4': [h.get_text(' ', strip=True) for h in article.select('h4')], 'sections': sections,
        'preformatted_text_sha256': [digest(p.get_text()) for p in article.select('pre')]}


def validate_structure(article, body, review):
    expected_keys = {'version', 'source_sha256', 'task_mode', 'source_status', 'review_note', *source_structure(article)}
    if (not isinstance(review, dict) or set(review) != expected_keys or review.get('version') != 1
            or review.get('source_sha256') != digest(body) or not review.get('review_note')
            or any(review.get(k) != v for k, v in source_structure(article).items())):
        raise ValueError('The complete native sections, samples, scoring or protocol differ from their structural review.')
    text = article.get_text(' ', strip=True)
    interactive = ('Interaction' in review['h3'] or any('interaction' in h.casefold() for h in review['h4'])
                   or bool(re.search(r'\b(?:this is an interactive (?:problem|task)|this is an interactive problem)\b', text, re.I)))
    output_only = bool(re.search(r'\boutput-only (?:problem|task)\b', text, re.I))
    expected_mode = 'interactive' if interactive else 'output-only' if output_only else 'batch'
    if (interactive and output_only) or review['task_mode'] != expected_mode:
        raise ValueError('The native interaction/output-only task mode differs from its reviewed protocol.')
    reconstruction = bool(re.search(r'\bRestored statement\b|\ba reconstruction because\b', text, re.I))
    if (review['source_status'] not in ('published', 'judge-adaptation', 'publisher-reconstruction')
            or reconstruction != (review['source_status'] == 'publisher-reconstruction')):
        raise ValueError('A reconstructed publication must retain its explicit source-authenticity issue.')
    core = review['h3']
    if (any(core.count(h) != 1 for h in ('Input', 'Output', 'Examples'))
            or not (core.index('Input') < core.index('Output') < core.index('Examples'))):
        raise ValueError('The native input/output/examples sections are missing, duplicated or reordered.')
    for heading in article.select('h3'):
        nodes = []
        for node in heading.next_siblings:
            if getattr(node, 'name', None) == 'h3':
                break
            nodes.append(node)
        if not ''.join(n.get_text() if hasattr(n, 'get_text') else str(n) for n in nodes).strip():
            raise ValueError('A native input, output, scoring or interaction section is empty.')
    for heading in article.select('h4'):
        blocks = []
        for node in heading.next_siblings:
            if getattr(node, 'name', None) in ('h3', 'h4'):
                break
            if getattr(node, 'name', None) == 'pre':
                blocks.append(node)
            elif hasattr(node, 'select'):
                blocks.extend(node.select('pre'))
        if not blocks or any(not p.get_text().strip() for p in blocks):
            raise ValueError('A reviewed sample input, output or interaction transcript is missing.')


def native_title(problem, contest, canonical, qid, headers, soup, body, review):
    title = problem['title']
    if review:
        keys = {'version', 'source_sha256', 'catalog_title', 'native_title', 'canonical_judge_url',
                'native_contest_url', 'review_note'}
        if (set(review) != keys or review['version'] != 1 or review['source_sha256'] != digest(body)
                or review['catalog_title'] != title or review['canonical_judge_url'] != canonical
                or review['native_contest_url'] != contest['link'].get('qoj')
                or not review['native_title'] or review['native_title'] == title or not review['review_note']):
            raise ValueError('The explicit catalog/native title alias does not identify this exact source and edition.')
        title = review['native_title']
    if (len(headers) != 1 or not soup.title
            or soup.title.get_text(' ', strip=True) != title + ' - Problem - QOJ.ac'
            or headers[0].get_text(' ', strip=True) != '#' + qid + '. ' + title):
        raise ValueError('The QOJ document title, native ID or visible heading differs from the catalog.')
    return title


def dependent_archive(output, spec, article, source_url):
    """Keep the full public archive plus original named members separately."""
    body = retained_body(output, spec)
    retrieved_url(spec['url'], spec['retrieved_url'])
    qid = urlsplit(source_url).path.rsplit('/', 1)[-1]
    if spec['url'] != 'https://qoj.ac/download.php?type=problem&id=' + qid:
        raise ValueError('A dependent archive identifies a different QOJ problem.')
    if spec.get('profile') == 'pearl-bracelet-inputs-v1':
        from corpus.sources.qoj_corpus_archives import pearl_inputs

        return pearl_inputs(body, spec, article)
    if spec.get('profile') != 'word-games-dictionary-v1' or not spec.get('review_note'):
        raise ValueError('A required data archive needs its explicit native-file review.')
    members, contents = [], {}
    with ZipFile(BytesIO(body)) as archive:
        if sorted(archive.namelist()) != ['ex_1.ans', 'ex_1.in', 'scrbl.txt']:
            raise ValueError('The native dictionary archive has missing, duplicate or unreviewed members.')
        for item in archive.infolist():
            if item.flag_bits & 1 or item.file_size > 20 * 1024 * 1024:
                raise ValueError('An encrypted or oversized native archive member requires separate review.')
            data = archive.read(item)
            extension = Path(item.filename).suffix
            path = '../attachments/' + digest(data) + extension
            members.append({'native_filename': item.filename, 'path': path, 'sha256': digest(data),
                            'bytes': len(data), 'archive_member_CRC32': item.CRC})
            contents[path] = data
        dictionary = archive.read('scrbl.txt')
        words = dictionary.decode('ascii').splitlines()
        pres = [p.get_text() for p in article.select('pre')]
        if len(pres) != 2 or archive.read('ex_1.in').decode('ascii') != pres[0] + '\n' or archive.read('ex_1.ans').decode('ascii') != pres[1] + '\n':
            raise ValueError('The native archive samples differ from the bound statement samples.')
        tiles, count = pres[0].splitlines()[1], int(pres[0].splitlines()[0].split()[1])
        rack = Counter(tiles)
        matched = [word for word in words if sum((Counter(word) - rack).values()) <= rack['#']]
        if (len(words) != count or len(set(words)) != count or b'\r' in dictionary
                or any(not re.fullmatch('[A-Z]{1,10}', word) for word in words)
                or matched != pres[1].splitlines()):
            raise ValueError('The retained dictionary does not reproduce the native sample in original dictionary order.')
    path = '../attachments/' + digest(body) + '.zip'
    contents[path] = body
    return {'url': spec['url'], 'retrieved_url': spec['retrieved_url'], 'source_path': spec['source_path'],
        'path': path, 'sha256': digest(body), 'bytes': len(body), 'profile': spec['profile'],
        'review_note': spec['review_note'], 'members': members,
        'dictionary_words': count, 'sample_reproduced_in_native_dictionary_order': True}, contents


def native_identity(output, spec, problem, contest):
    """Check native problem and edition identity independently of source selection."""
    canonical = problem['link'].get('qoj')
    if not canonical or not re.fullmatch(r'https://qoj\.ac/problem/[1-9]\d*', canonical):
        raise ValueError('A native QOJ statement needs an exact canonical catalog problem URL.')
    retrieved_url(canonical, spec['url'])
    if not spec.get('review_note') or not any(p['problemId'] == problem['id'] for p in contest['problems']):
        raise ValueError('A native QOJ statement needs its source review and exact catalog membership.')
    body = retained_body(output, spec)
    soup = BeautifulSoup(body, 'html5lib')
    headers, articles = soup.select('h1.page-header'), soup.select('article.uoj-article')
    qid = canonical.rsplit('/', 1)[-1]
    if len(articles) != 1:
        raise ValueError('The QOJ document title, native ID or visible heading differs from the catalog.')
    title = native_title(problem, contest, canonical, qid, headers, soup, body, spec.get('title_alias_review'))
    native_contest = contest['link'].get('qoj')
    if not native_contest or urlsplit(native_contest).netloc != 'qoj.ac':
        raise ValueError('A native statement requires its catalog QOJ contest binding.')
    links = [a for a in soup.select('a[href]') if a['href'] == urlsplit(native_contest).path
             and a.get_text(' ', strip=True) == contest['title']]
    if len(links) != 1:
        raise ValueError('The native QOJ contest ID, title, year or division differs from the catalog.')
    return {'body':body, 'soup':soup, 'header':headers[0], 'article':articles[0],
        'canonical':canonical, 'qid':qid, 'title':title, 'native_contest':native_contest}


def statement(output, spec, problem, contest, contests, problems):
    if spec.get('source_family') == ARCHIVE_FAMILY:
        if spec.get('archive_format') == 'usaco-release-zip-v1':
            from corpus.sources.usaco_release_zip import statement as archive_statement
        else:
            from corpus.sources.nocow_corpus_statements import statement as archive_statement

        return archive_statement(output, spec, problem, contest, contests, problems)
    extended = bool(spec.get('native_structure_review'))
    if spec.get('title_alias_review') and not extended:
        raise ValueError('A catalog/native title alias requires the extended structural source review.')
    identity = native_identity(output, spec, problem, contest)
    body, soup = identity['body'], identity['soup']
    canonical, qid, title = identity['canonical'], identity['qid'], identity['title']
    native_contest, article = identity['native_contest'], identity['article']
    if extended:
        validate_structure(article, body, spec['native_structure_review'])
    elif [h.get_text(' ', strip=True) for h in article.select('h3')] != ['Input', 'Output', 'Examples']:
        raise ValueError('The native QOJ statement needs its complete input, output and example sections.')
    if not extended and [h.get_text(' ', strip=True) for h in article.select('h4')] != ['Input 1', 'Output 1']:
        raise ValueError('Additional or missing native examples need a separate source profile review.')
    headings = article.select('h3')
    description = ''.join(n.get_text() if hasattr(n, 'get_text') else str(n)
                          for n in headings[0].previous_siblings).strip()
    if not description:
        raise ValueError('The native statement description is empty.')
    for heading in headings[:2]:
        contents = []
        for node in heading.next_siblings:
            if getattr(node, 'name', None) == 'h3':
                break
            contents.append(node.get_text() if hasattr(node, 'get_text') else str(node))
        if not ''.join(contents).strip():
            raise ValueError('The native input or output section is empty.')
    for heading in article.select('h4'):
        if extended:
            continue
        following = heading.find_next_sibling()
        if not following or following.name != 'pre' or not following.get_text().strip():
            raise ValueError('A native example input or output is missing.')
    configurations = [s.string for s in soup.select('script:not([src])')
                      if s.string and 'MathJax.Hub.Config' in s.string]
    runtimes = [s['src'] for s in soup.select('script[src]') if 'MathJax.js' in s['src']]
    if (len(configurations) != 1 or digest(configurations[0]) != CONFIG_SHA256
            or runtimes != ['/js/mathjax/MathJax.js?config=TeX-AMS_SVG']):
        raise ValueError('The QOJ native math configuration needs a separate profile review.')
    parts = [copy.deepcopy(identity['header']), copy.deepcopy(article)]
    attachments, attachment_bytes = [], {}
    needs_dictionary = bool(re.search(r'attached file|provided separately|downloadable files', article.get_text(), re.I))
    if extended and spec['native_structure_review']['task_mode'] == 'output-only':
        needs_dictionary = True
    if needs_dictionary != bool(spec.get('dependent_archive')):
        raise ValueError('A required external data file is missing or incorrectly bound.')
    if needs_dictionary:
        attached, attachment_bytes = dependent_archive(output, spec['dependent_archive'], article, canonical)
        anchors = [a for a in soup.select('a[href]')
                   if a.get_text(' ', strip=True) == 'Attachments' and urljoin(canonical, a['href']) == attached['url']]
        if len(anchors) != 1:
            raise ValueError('The statement does not link its reviewed native data archive.')
        anchor = copy.deepcopy(anchors[0])
        anchor['href'] = attached['path']
        parts.insert(1, anchor)
        if extended:
            placements = 0
            for part in parts:
                for link in ([part] if part.name == 'a' else []) + part.select('a[href]'):
                    if link['href'] == attached['path'] or urljoin(canonical, link['href']) == attached['url']:
                        link['href'] = attached['path']
                        placements += 1
            attached['native_link_placements'] = placements
        attachments.append(attached)
    for part in parts:
        if part.select('script,style,svg,canvas,iframe,object,embed,video,audio,form'):
            raise ValueError('Native active content or media needs a separate source review.')
        if any(k.lower().startswith('on') for element in [part, *part.find_all(True)] for k in element.attrs):
            raise ValueError('Native event attributes require a separate review.')
    assets, asset_bytes = [], {}
    images = spec.get('images', [])
    nodes = [n for part in parts for n in part.select('img')]
    if len(images) != len(nodes):
        raise ValueError('The statement lacks a retained native diagram placement.')
    for ordinal, (image, record) in enumerate(zip(nodes, images, strict=True), 1):
        source_url = urljoin(canonical, image['src'])
        if source_url != record['url']:
            raise ValueError('A retained image identifies a different native diagram URL or placement.')
        retrieved_url(source_url, record['retrieved_url'])
        data = retained_body(output, record)
        with Image.open(BytesIO(data)) as native:
            native.load()
            rgba = native.convert('RGBA')
            transparent = rgba.getchannel('A').getextrema() != (255, 255)
            if getattr(native, 'n_frames', 1) != 1 or (transparent and not extended):
                raise ValueError('A native animated or nonopaque image needs an explicit preservation profile.')
            if extended and (native.info.get('icc_profile') or native.getexif().get(274, 1) != 1):
                raise ValueError('Native image color profiles or orientation need a separate preservation review.')
            if transparent:
                from corpus.sources.qoj_corpus_images import PROFILE
                if (record.get('alpha_profile') != PROFILE or not record.get('native_filename')
                        or not record.get('review_note') or set(rgba.getchannel('A').tobytes()) != {0, 255}):
                    raise ValueError('A transparent figure needs its explicit binary-alpha and original-file preservation profile.')
            elif record.get('alpha_profile'):
                raise ValueError('An opaque figure must not claim a transparent image preservation profile.')
            extension = {'GIF': '.gif', 'PNG': '.png', 'JPEG': '.jpg'}.get(native.format)
            if not extension:
                raise ValueError('The native diagram format requires a separate profile.')
            asset = {'kind': 'image', 'path': '../assets/' + digest(data) + extension,
                'sha256': digest(data), 'source_url': source_url, 'retrieved_url': record['retrieved_url'],
                'locator': {'ordinal': ordinal, 'literal_src': image['src'], 'source_path': record['source_path']},
                'alt': image.get('alt', ''), 'native_format': native.format,
                'native_width': native.width, 'native_height': native.height,
                'native_RGB_sha256': digest(native.convert('RGB').tobytes()), 'native_RGBA_sha256': digest(rgba.tobytes())}
            if transparent:
                asset.update(native_alpha_sha256=digest(rgba.getchannel('A').tobytes()),
                    native_alpha_extrema=list(rgba.getchannel('A').getextrema()),
                    PDF_alpha_profile=PROFILE, native_filename=record['native_filename'])
        image['src'] = asset['path']
        assets.append(asset)
        asset_bytes[asset['path']] = data
    markdown = literal_markdown(parts)
    directory = parser_binding(output, spec['reference_parser'])
    lower = lower_math(markdown, configurations[0], str(directory))
    lowered = BeautifulSoup(lower['html'], 'html5lib').select_one('.qoj-native-source')
    # Keep offline Markdown links local. The derived PDF retains the native
    # canonical web URI, explicitly recorded as a presentation adaptation.
    for attached in attachments:
        matches = lowered.select('a[href]')
        matches = [a for a in matches if a['href'] == attached['path']]
        if len(matches) != attached.get('native_link_placements', 1):
            raise ValueError('The native downloadable archive link changed during math reconstruction.')
        for link in matches:
            link['href'] = attached['url']
    binding = {'version': 1, 'catalog_problem_id': problem['id'], 'native_problem_id': qid,
        'contest_id': contest['id'], 'native_contest_url': native_contest, 'native_contest_title': contest['title'],
        'canonical_judge_url': canonical, 'source_url': spec['url'], 'source_path': spec['source_path'],
        'source_sha256': digest(body), 'native_article_HTML_sha256': digest(str(article)),
        'native_DOM_sha256': digest(json.dumps([signature(p) for p in parts], ensure_ascii=False)),
        'native_math_configuration_sha256': CONFIG_SHA256, 'native_math_runtime_URL': runtimes[0],
        'reference_parser': spec['reference_parser'], 'reference_parser_is_not_claimed_exact_publisher_binary': True,
        'math_profile': 'MathJax 2.7.9 reference input tree printed as native MathML; no cross-version token normalization',
        'native_formulas': [{'tex': f['tex'], 'display': f['display'], 'MathML_sha256': digest(f['mathml'])}
                            for f in lower['formulas']],
        'attachments': attachments, 'images': images, 'review_note': spec['review_note'],
        'native_document_language': soup.html.get('lang', ''), 'language': 'en',
        'source_representation': 'native HTML in Markdown with unchanged TeX, text, attributes, samples and native images',
        'PDF_attachment_link_profile': 'native canonical QOJ URI; Markdown points to the original retained local archive',
        'alternate_host_does_not_establish_original_USACO_hosting_or_authorship': True}
    if extended:
        memberships = []
        for cid, member_contest in sorted(contests.items()):
            members = [m for m in member_contest['problems'] if m['problemId'] == problem['id']]
            if not members:
                continue
            url = member_contest['link'].get('qoj')
            matches = [a for a in soup.select('a[href]') if url
                and a['href'] == urlsplit(url).path and a.get_text(' ',strip=True) == member_contest['title']]
            if len(members) != 1 or len(matches) != 1:
                raise ValueError('A complete catalog membership lacks its exact native contest ID/title binding.')
            memberships.append({'contest_id':cid,'index':members[0]['index'],
                'native_contest_url':url,'native_contest_title':member_contest['title']})
        binding.update(version=2, native_structure_review=spec['native_structure_review'],
            task_mode=spec['native_structure_review']['task_mode'],
            source_status=spec['native_structure_review']['source_status'], native_title=title,
            catalog_memberships=memberships)
        if spec.get('title_alias_review'):
            binding['title_alias_review'] = spec['title_alias_review']
    return {'body': body, 'markdown': markdown, 'binding': binding, 'assets': assets,
        'asset_bytes': asset_bytes, 'attachment_bytes': attachment_bytes,
        'native_parts': [lowered],
        'visible_text': lowered.get_text(), 'lowered_html': str(lowered), 'parts': parts}


def validate_review(output, prefix, review, problem, contests, problems):
    binding = review.get('source_binding', {})
    version = EXTENDED_RENDER_VERSION if binding.get('version') == 2 else RENDER_VERSION
    family = review.get('source_family')
    if (family not in (FAMILY, ARCHIVE_FAMILY) or review.get('method') != 'html' or review.get('judge') != 'qoj'
            or review.get('judge_url') != problem['link'].get('qoj') or review.get('contest_id') not in contests
            or review.get('render_version') != version or review.get('renderer_CSS_sha256') != digest(CSS)
            or not isinstance(review.get('issues'), list)):
        raise ValueError('The QOJ source requires its exact native identity and rendering binding.')
    if family == ARCHIVE_FAMILY and binding.get('archive_format') == 'usaco-release-zip-v1':
        keys = ('source_path', 'source_sha256', 'review_note', 'archive_format', 'archive',
                'identity_context', 'file', 'archive_review', 'catalog_problem_id', 'contest_id')
    else:
        keys = (('source_path', 'source_sha256', 'review_note', 'repository', 'file', 'judge_context', 'archive_review')
                if family == ARCHIVE_FAMILY else ('source_path', 'source_sha256', 'review_note', 'reference_parser', 'images'))
    spec = {k: binding[k] for k in keys}
    if binding.get('archive_format') == 'usaco-release-zip-v1':
        spec['problem_id'] = spec.pop('catalog_problem_id')
        spec['issues'] = review['issues']
    spec['source_family'] = family
    spec['url'] = binding['source_url']
    for key in ('native_structure_review', 'title_alias_review'):
        if key in binding:
            spec[key] = binding[key]
    if binding.get('attachments') and binding.get('archive_format') != 'usaco-release-zip-v1':
        a = binding['attachments'][0]
        spec['dependent_archive'] = {'source_path': a['source_path'], 'source_sha256': a['sha256'],
            'url': a['url'], 'retrieved_url': a['retrieved_url'], 'profile': a['profile'], 'review_note': a['review_note']}
    selected = statement(output, spec, problem, contests[review['contest_id']], contests, problems)
    expected_locator = selected.get('locator', {'selector': SELECTOR, 'native_problem_id': binding['native_problem_id']})
    if (binding != selected['binding'] or review.get('url') != binding['source_url']
            or review.get('locator') != expected_locator or review.get('language') != 'en'
            or review.get('assets') != selected['assets']):
        raise ValueError('The QOJ source, source version, native math or dependent assets changed.')
    for extension in ('html', 'md', 'pdf'):
        if digest(prefix.with_suffix('.' + extension).read_bytes()) != review.get(extension + '_sha256'):
            raise ValueError('The reviewed QOJ statement bytes changed.')
    if (prefix.with_suffix('.html').read_bytes() != selected['body']
            or prefix.with_suffix('.md').read_text() != selected['markdown']):
        raise ValueError('The reviewed statement no longer retains its native HTML, TeX or sample whitespace.')
    converted = subprocess.run(['pandoc', '--from', 'gfm-tex_math_gfm', '--to', 'html', '--preserve-tabs'],
        input=selected['markdown'], text=True, capture_output=True, check=True)
    actual = BeautifulSoup(converted.stdout, 'html5lib').select_one('.qoj-native-source')
    expected = BeautifulSoup(selected['markdown'], 'html5lib').select_one('.qoj-native-source')
    if converted.stderr or not actual or signature(actual) != signature(expected):
        raise ValueError('GFM parsing changed the native statement DOM or literal math/source samples.')
    for family, blobs in [('assets', selected['asset_bytes']), ('attachments', selected['attachment_bytes'])]:
        for relative, data in blobs.items():
            path = (output / 'problems' / relative).resolve()
            if not path.is_relative_to((output / family).resolve()) or path.read_bytes() != data:
                raise ValueError('A retained native image, dictionary or downloadable archive changed.')
    witness = review.get('visual_review', {})
    if (not isinstance(review.get('issues'), list) or witness.get('source_DOM_sha256') != binding['native_DOM_sha256']
            or not witness.get('native_GFM_DOM_and_sample_geometry_match')
            or witness.get('reference_MathML_formulas_checked') != len(binding['native_formulas'])):
        raise ValueError('The native QOJ statement lacks its explicit DOM, math and sample geometry review.')
    if binding.get('source_status') == 'publisher-reconstruction' and not review['issues']:
        raise ValueError('A reconstructed source retains its missing-original-statement completeness issue.')
    with fitz.open(prefix.with_suffix('.pdf')) as document:
        return verify_pdf(document, selected)


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--lower-math':
        raise SystemExit('Use --lower-math PATH with a JSON request on standard input.')
    print(json.dumps(lower_math_worker(sys.argv[2], json.load(sys.stdin)), ensure_ascii=False))
