"""Verify literal historical USACO statements in the TJ SCT mirror."""

import hashlib
import json
from pathlib import Path
import re
from statistics import median
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
import fitz

BASE = 'https://tjsct.wikidot.com'
INDEX = BASE + '/usaco'
DEFAULT_ALIASES = Path(__file__).resolve().parents[2] / 'raw/audit/problem-corpus-source-aliases.json'
MONTHS = {'October': 'oct', 'November': 'nov', 'December': 'dec', 'January': 'jan',
          'February': 'feb', 'March': 'mar', 'US Open': 'open'}
HEADER = re.compile(r'(?m)^Problem (\d+):[ \t]+([^\n]+)')


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else str(value).encode()).hexdigest()


def normalized(text):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold() if c.isalnum())


def edition(contest):
    title = re.fullmatch(r'USACO (20\d\d) (.+?) Contest \((Bronze|Silver|Gold)\)', contest['title'])
    if (not title or title[2] not in MONTHS or contest.get('contestLabel') != title[2]
            or contest['category'][-1] != title[3] + ' Division'):
        raise ValueError('The historical catalog title disagrees about its year, contest label or division.')
    calendar_year = int(title[1])
    # Historical fall contests are filed under the following season year.
    years = {calendar_year, calendar_year + 1} if title[2] in ('October', 'November', 'December') else {calendar_year}
    if int(contest['year']) not in years:
        raise ValueError('The historical catalog year, contest label or division needs review.')
    return title[1], title[2], title[3].lower()


def source_page(output, spec):
    if (not isinstance(spec, dict) or set(spec) != {'url', 'path', 'sha256'}
            or not isinstance(spec['path'], str) or Path(spec['path']).is_absolute()):
        raise ValueError('A TJ mirror source needs a URL, relative input path and fingerprint.')
    parsed = urlsplit(spec['url'])
    if (parsed.scheme != 'https' or parsed.netloc != 'tjsct.wikidot.com'
            or parsed.query or parsed.fragment or not parsed.path.startswith('/usaco')):
        raise ValueError('The historical statement source is outside the TJ mirror.')
    path = (output / spec['path']).resolve()
    if not path.is_relative_to((output / 'inputs').resolve()):
        raise ValueError('A TJ mirror source must remain inside saved inputs.')
    if not path.is_file() or digest(path.read_bytes()) != spec['sha256']:
        raise ValueError('A retained TJ mirror source changed or is unavailable.')
    metadata = json.loads(path.with_suffix('.json').read_text())
    if (metadata['url'] != spec['url'] or metadata['resolved_url'] != spec['url']
            or metadata['status'] != 200 or metadata['sha256'] != spec['sha256']):
        raise ValueError('The TJ mirror download receipt does not identify its source.')
    body = path.read_bytes()
    soup = BeautifulSoup(body, 'lxml')
    expected = parsed.path.rsplit('/', 1)[-1].replace('-', '')
    title = soup.title.get_text(' ', strip=True) if soup.title else ''
    if not title.endswith(' - TJ Senior Computer Team') or normalized(title.rsplit(' - ', 1)[0]) != expected:
        raise ValueError('The TJ mirror page title does not identify its requested resource.')
    node = soup.select_one('#page-content')
    if node is None:
        raise ValueError('The TJ mirror page has no source content.')
    return soup, node, body


def bind_source(output, contest, problems, index, parent, source):
    if ('USA Computing Olympiad (USACO)' not in contest['category']
            or contest.get('contestLabel') not in MONTHS
            or not re.fullmatch(r'20\d\d', str(contest['year']))):
        raise ValueError('The historical USACO edition needs a supported year and contest label.')
    calendar_year, label, division = edition(contest)
    token = MONTHS[label] + calendar_year[-2:]
    parent_url = BASE + '/usaco-' + token
    if (index['url'] != INDEX or parent['url'] != parent_url
            or source['url'] != parent_url + '-' + division):
        raise ValueError('The TJ source URLs disagree with the catalog year, contest label or division.')
    _, root, _ = source_page(output, index)
    _, edition_node, _ = source_page(output, parent)
    soup, content, body = source_page(output, source)
    root_links = [a for a in root.select('a[href]') if urljoin(INDEX, a['href']) == parent_url]
    expected_label = ('Open' if token.startswith('open') else label) + ' ' + calendar_year
    if len(root_links) != 1 or normalized(root_links[0].get_text()) != normalized(expected_label):
        raise ValueError('The TJ historical index does not identify this contest edition.')
    division_links = [a for a in edition_node.select('a[href]') if urljoin(parent_url, a['href']) == source['url']]
    link_label = normalized(division_links[0].get_text()) if len(division_links) == 1 else None
    combined_october = division == 'gold' and label == 'October' and link_label == 'problems'
    if len(division_links) != 1 or (link_label != division + 'problems' and not combined_october):
        raise ValueError('The TJ contest page does not identify this division statement page.')
    if content.select('svg,canvas,iframe,object,embed,table'):
        raise ValueError('A historical statement has nontext figures needing separate source review.')
    blocks = content.select('pre')
    if not blocks or content.select('pre img'):
        raise ValueError('The TJ division page needs review of its preformatted statement packet.')
    outside = BeautifulSoup(str(content), 'lxml').select_one('#page-content')
    for node in outside.select('pre,img'):
        node.decompose()
    related_navigation = None
    headings = [h for h in outside.select('h2') if h.get_text(' ', strip=True) == 'Related Pages']
    if len(headings) == 1:
        heading = headings[0]
        related = heading.find_next_sibling()
        links = related.select('a[href]') if related and related.name == 'p' else []
        expected_links = {parent_url + '-' + d: normalized(token + d + 'Problems')
                          for d in ('bronze', 'silver', 'gold') if d != division}
        if (links and len({a['href'] for a in links}) == len(links)
                and all(expected_links.get(urljoin(source['url'], a['href'])) == normalized(a.get_text()) for a in links)
                and normalized(related.get_text()) == ''.join(normalized(a.get_text()) for a in links)):
            related_navigation = {'heading_sha256': digest(heading), 'links_sha256': digest(related),
                'links': [{'url': urljoin(source['url'], a['href']), 'text': a.get_text(' ', strip=True)} for a in links]}
            heading.decompose()
            related.decompose()
    context = normalized(outside.get_text(' ', strip=True))
    navigation = None
    if context not in ('', 'partof' + normalized(parent_url.rsplit('/', 1)[-1])):
        links = outside.select('a[href]')
        if (len(links) != 1 or urljoin(source['url'], links[0]['href']) != parent_url
                or normalized(links[0].get_text()) != 'usaco' + normalized(root_links[0].get_text())
                or context != 'partof' + normalized(links[0].get_text())):
            raise ValueError('The historical page has extra source prose needing separate placement review.')
        navigation = {'url': parent_url, 'text': outside.get_text(' ', strip=True),
                      'link_sha256': digest(links[0])}
    # The HTML pre element ignores its first literal newline in the browser.
    text, images = '', []
    for node in content.find_all(['pre', 'img']):
        if node.name == 'pre':
            text += node.get_text().replace('\r\n', '\n').removeprefix('\n')
        else:
            images.append({'url': urljoin(source['url'], node.get('src', '')), 'alt': node.get('alt', ''),
                           'text_offset': len(text), 'element_sha256': digest(node), 'ordinal': len(images) + 1})
    if re.search(r'[\x00-\x08\x0b-\x1f\ufffd]', text):
        raise ValueError('The historical source contains unsupported control or replacement characters.')
    anchors = list(HEADER.finditer(text))
    numbers = [int(a[1]) for a in anchors]
    if not numbers or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        raise ValueError('The historical packet has missing or repeated task numbers.')
    prefix = text[:anchors[0].start()]
    if division.upper() + ' PROBLEMS' not in prefix:
        raise ValueError('The printed historical packet division differs from its catalog binding.')
    declared = re.search(r'(?i)(\w+) problems? numbered (\d+) through (\d+)', prefix)
    counts = {'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9}
    if (not declared or (int(declared[2]), int(declared[3])) != (numbers[0], numbers[-1])
            or counts.get(declared[1].lower(), int(declared[1]) if declared[1].isdigit() else None) != len(anchors)):
        raise ValueError('The printed historical packet count does not cover its complete task sequence.')
    lookup = {}
    for member in contest['problems']:
        key = normalized(problems[member['problemId']]['title'])
        if key in lookup:
            raise ValueError('The historical catalog has ambiguous duplicate task titles.')
        lookup[key] = member
    aliases = json.loads(DEFAULT_ALIASES.read_text()) if DEFAULT_ALIASES.is_file() else []
    units, members, unmatched = {}, [], []
    for i, anchor in enumerate(anchors):
        title = re.sub(r'\s+\[[^\]\n]+\]$', '', anchor[2])
        title = re.sub(r'\s+\[\d+ points\]$', '', title)
        unit = text[anchor.start():anchors[i + 1].start() if i + 1 < len(anchors) else len(text)]
        names = re.findall(r'(?m)^PROBLEM NAME:[ \t]+([a-zA-Z0-9_]+)[ \t]*$', unit)
        if len(names) != 1 or not all(label in unit for label in ('INPUT FORMAT:', 'OUTPUT FORMAT:', 'SAMPLE INPUT', 'SAMPLE OUTPUT')):
            raise ValueError('A historical task lacks its unique problem code or complete input/output sections.')
        member = lookup.get(normalized(title))
        alias = None
        if member is None:
            reviewed = [r for r in aliases if r['contest_id'] == contest['id'] and r['source_title'] == title
                and r['problem_number'] == int(anchor[1]) and r['problem_name'] == names[0]
                and r['unit_sha256'] == digest(unit) and r.get('review_note')
                and any(p['problemId'] == r['problem_id'] and p['index'] == r['catalog_index']
                        and problems[p['problemId']]['title'] == r['catalog_title'] for p in contest['problems'])]
            if len(reviewed) > 1:
                raise ValueError('The historical source title has conflicting reviewed aliases.')
            if reviewed:
                alias = reviewed[0]
                member = next(m for m in contest['problems'] if m['problemId'] == alias['problem_id'])
        if member is None:
            unmatched.append({'title': title, 'problem_number': int(anchor[1]), 'problem_name': names[0],
                              'unit_sha256': digest(unit)})
            continue
        pid = member['problemId']
        if pid in units:
            raise ValueError('A historical source repeats a catalog task.')
        locator = {'selector': '#page-content pre', 'problem_number': int(anchor[1]), 'problem_name': names[0],
            'heading': anchor[0], 'prefix_sha256': digest(prefix), 'unit_sha256': digest(unit), 'packet_sha256': digest(text)}
        if alias:
            locator['source_title_alias'] = alias
        # A figure exactly at a task boundary needs review for both neighbors.
        figures = [image for image in images if image['text_offset'] < anchors[0].start()
                   or anchor.start() <= image['text_offset'] <= (anchors[i + 1].start() if i + 1 < len(anchors) else len(text))]
        if figures:
            locator['source_images'] = figures
        members.append({'problem_id': pid, 'index': member['index'], 'title': title, **locator})
        units[pid] = {'text': prefix + unit, 'locator': locator, 'source_images': figures}
    if not members:
        raise ValueError('The historical packet has no matching catalog task titles.')
    order = [p['problemId'] for p in contest['problems'] if p['problemId'] in units]
    if len({m['problem_name'] for m in members}) != len(members):
        raise ValueError('The historical source repeats a native task code.')
    if order != [p['problem_id'] for p in members]:
        raise ValueError('The historical source task order conflicts with the catalog members it covers.')
    license_node = soup.select_one('#license-area')
    if license_node is None:
        raise ValueError('The historical mirror source has no retained attribution/license notice.')
    license_links = [urljoin(source['url'], a['href']) for a in license_node.select('a[href]')]
    binding = {'version': 1, 'contest_id': contest['id'], 'index': index, 'parent': parent, 'source': source,
        'index_link_sha256': digest(root_links[0]), 'division_link_sha256': digest(division_links[0]),
        'catalog_members': len(contest['problems']), 'covered_members': len(members), 'members': members,
        'mirror_license': {'text': license_node.get_text(' ', strip=True), 'urls': license_links},
        'publication': 'historical mirror; original statement credits are retained as printed'}
    if images:
        binding['source_images'] = images
    if unmatched:
        binding['unmatched_source_members'] = unmatched
    if navigation:
        binding['source_navigation'] = navigation
    if related_navigation:
        binding['source_related_navigation'] = related_navigation
    if combined_october:
        binding['parent_link_label'] = division_links[0].get_text(' ', strip=True)
    return binding, units


def literal_markdown(text):
    fence = '`' * max(3, 1 + max((len(s) for s in re.findall(r'`+', text)), default=0))
    return fence + '\n' + text + ('' if text.endswith('\n') else '\n') + fence + '\n'


def compact(text):
    return ''.join(c for c in text if not c.isspace())


def verify_grid(document, text):
    """Check both characters and their source row/column positions in the PDF."""
    if len(document) != 1:
        raise ValueError('The historical source must retain its uninterrupted layout on one PDF page.')
    glyphs = []
    for block in document[0].get_text('rawdict')['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                glyphs.extend(c for c in span['chars'] if not c['c'].isspace())
    if any(not (document[0].rect + (-.1, -.1, .1, .1)).contains(fitz.Rect(c['bbox'])) for c in glyphs):
        raise ValueError('The historical PDF clips a source character or diagram.')
    rows = []
    for glyph in sorted(glyphs, key=lambda c: (c['origin'][1], c['origin'][0])):
        y = glyph['origin'][1]
        if not rows or abs(rows[-1][0] - y) > .04:
            rows.append((y, []))
        rows[-1][1].append(glyph)
    expected = [(r, [(column, c) for column, c in enumerate(line.expandtabs(8)) if not c.isspace()])
                for r, line in enumerate(text.splitlines()) if line.strip()]
    if len(rows) != len(expected):
        raise ValueError('The historical PDF changed the source line layout.')
    points, horizontal, vertical = [], [], []
    for (y, actual), (row, source) in zip(rows, expected, strict=True):
        actual.sort(key=lambda c: c['origin'][0])
        if ''.join(c['c'] for c in actual) != ''.join(c for _, c in source):
            raise ValueError('The historical PDF lost or changed source text or diagram characters.')
        for (column, _), glyph in zip(source, actual, strict=True):
            points.append((column, row, glyph['origin'][0], glyph['origin'][1]))
        horizontal.extend((right['origin'][0] - left['origin'][0]) / (b[0] - a[0])
                          for left, right, a, b in zip(actual, actual[1:], source, source[1:]))
    vertical = [(b[0] - a[0]) / (eb[0] - ea[0])
                for a, b, ea, eb in zip(rows, rows[1:], expected, expected[1:])]
    if not horizontal or not vertical:
        raise ValueError('The historical PDF does not provide a verifiable character grid.')
    width, height = median(horizontal), median(vertical)
    left = median(x - column * width for column, _, x, _ in points)
    top = median(y - row * height for _, row, _, y in points)
    if width <= 0 or height <= 0 or any(abs(x - left - column * width) > .08
            or abs(y - top - row * height) > .08 for column, row, x, y in points):
        raise ValueError('The historical PDF changed source whitespace or the ASCII diagram grid.')
    return {'columns': max(map(len, (line.expandtabs(8) for line in text.splitlines()))),
            'rows': len(text.splitlines()), 'character_width_pt': width, 'line_height_pt': height}


def validate_review(output, prefix, review, problem, contests, problems):
    from corpus.sources.import_usaco_corpus_html import MARKDOWN, pandoc

    binding = review.get('source_binding')
    if (review.get('source_family') != 'usaco-tjsct' or review.get('method') != 'markdown'
            or review.get('judge') != 'qoj' or review.get('assets') != [] or not isinstance(binding, dict)
            or review['contest_id'] != binding.get('contest_id') or review['contest_id'] not in contests):
        raise ValueError('The historical mirror review has no current catalog/source binding.')
    expected, units = bind_source(output, contests[review['contest_id']], problems,
                                 binding['index'], binding['parent'], binding['source'])
    if (binding != expected or problem['id'] not in units or review['url'] != binding['source']['url']
            or review['locator'] != units[problem['id']]['locator']
            or review['judge_url'] != problem['link'].get('qoj')):
        raise ValueError('The historical task selection or source provenance differs from its review.')
    if units[problem['id']]['source_images']:
        raise ValueError('This historical task needs its separately retained source figures before import.')
    if prefix.with_suffix('.html').read_bytes() != (output / binding['source']['path']).read_bytes():
        raise ValueError('The historical statement HTML differs from its retained source page.')
    text = units[problem['id']]['text']
    markdown = prefix.with_suffix('.md').read_text()
    blocks = json.loads(pandoc(markdown, MARKDOWN, 'json'))['blocks']
    if len(blocks) != 1 or blocks[0]['t'] != 'CodeBlock' or blocks[0]['c'][1] != text.removesuffix('\n'):
        raise ValueError('The historical Markdown changed source whitespace, text or ASCII diagrams.')
    options = review.get('render_options')
    if options not in ({'include_title': False, 'preserve_preformatted': True},
                       {'include_title': False, 'preserve_preformatted': True, 'allow_wide_preformatted': True}):
        raise ValueError('The historical source needs an unwrapped preformatted PDF rendering.')
    with fitz.open(prefix.with_suffix('.pdf')) as document:
        verify_grid(document, text)
    return text
