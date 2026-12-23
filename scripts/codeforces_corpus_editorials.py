"""Bind a Codeforces article or loaded tutorial to one catalog task."""

from copy import copy
import hashlib
import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

ENDPOINT = 'https://codeforces.com/data/problemTutorial'


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else str(value).encode()).hexdigest()


def task_key(url):
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or parsed.netloc != 'codeforces.com':
        return None
    match = re.fullmatch(r'/(contest|gym)/(\d+)/problem/([A-Za-z0-9]+)', parsed.path)
    if match:
        return match.groups()
    match = re.fullmatch(r'/problemset/problem/(\d+)/([A-Za-z0-9]+)', parsed.path)
    return ('contest', *match.groups()) if match else None


def article(body, url):
    soup = BeautifulSoup(body, 'lxml')
    candidates = [node for node in soup.select('.topic')
                  if any(urlsplit(urljoin(url, link['href'])).path == urlsplit(url).path
                         for link in node.select(':scope > .title a[href]'))]
    if len(candidates) != 1:
        raise ValueError('The saved page does not identify one requested blog post.')
    topic = candidates[0]
    blocks = topic.select(':scope > .content > .ttypography')
    if len(blocks) != 1:
        raise ValueError('The requested blog post does not have one article body.')
    return soup, topic, blocks[0]


def linked_editorial(output, problem, editorial_url):
    """Read a fingerprinted editorial link from this published task's sidebar."""
    judge_url = problem['link'].get('cf')
    key = task_key(judge_url or '')
    if not key:
        return None
    url = judge_url + '?locale=en'
    relative = 'inputs/cf-source-cache/' + digest(url) + '.html'
    path = output / relative
    metadata = path.with_suffix('.json')
    if not path.is_file() or not metadata.is_file():
        return None
    body, saved = path.read_bytes(), json.loads(metadata.read_bytes())
    if saved['url'] != url or saved['sha256'] != digest(body):
        raise ValueError('The cached problem page does not match its source receipt.')
    if task_key(saved.get('resolved_url', url)) != key:
        return None
    if urlsplit(editorial_url).path.encode() not in body:
        return None
    soup = BeautifulSoup(body, 'lxml')
    headings = soup.select('.problem-statement .header .title')
    if len(headings) != 1 or not headings[0].get_text(' ', strip=True).startswith(key[2] + '. '):
        return None
    matches = [a for a in soup.select('#sidebar .sidebar-menu a[href]')
               if urljoin(url, a['href']) == editorial_url
               and re.search(r'\b(?:tutorial|editorial)\b', a.get_text(' ', strip=True), re.I)]
    if len(matches) != 1:
        return None
    return {'url': url, 'judge_url': judge_url, 'html_path': relative,
            'html_sha256': digest(body), 'fetched_at': saved['fetched_at'],
            'locator': {'selector': '#sidebar .sidebar-menu a[href]',
                        'element_sha256': digest(matches[0])}}


def select_task(body, url, judge_url, title):
    """Select source context plus exactly one task, retaining original bytes' hashes."""
    key = task_key(judge_url)
    if not key:
        raise ValueError('The editorial needs a published Codeforces task binding.')
    soup, topic, block = article(body, url)
    placeholders = block.select('.problemTutorial[problemcode]')
    locator = {'task_url': judge_url}
    selected = soup.new_tag('div')
    if placeholders:
        code = key[1] + key[2]
        matches = [node for node in placeholders if node['problemcode'] == code]
        if key[0] != 'contest' or len(matches) != 1:
            raise ValueError('The article does not contain exactly one tutorial for this task.')
        placeholder = matches[0]
        children = [node for node in block.children if isinstance(node, Tag)]
        credit_pattern = re.compile(r'^([A-Za-z][A-Za-z0-9]*):\s*Authors?:', re.I)
        credit_headings = [node for node in children if not node.select('.problemTutorial')
                           and credit_pattern.match(node.get_text(' ', strip=True))]
        # Some official posts use "A: Author: ...; Prepared by: ..." rather
        # than a linked problem heading. Every task must have such a heading;
        # an isolated introductory credit keeps its previous interpretation.
        credited = len(placeholders) > 1 and len(credit_headings) == len(placeholders)
        starts = []
        for index, node in enumerate(children):
            # Heading paragraphs must identify one task and contain no tutorial
            # themselves. Credits, reference code, and figures then stay with it.
            keys = {task_key(urljoin(url, a['href'])) for a in node.select('a[href]')}
            keys.discard(None)
            if not keys and credited and node in credit_headings:
                letter = credit_pattern.match(node.get_text(' ', strip=True))[1]
                keys = {('contest', key[1], letter)}
            if keys and not node.select('.problemTutorial'):
                starts.append((index, keys))
        if starts:
            declared = {('contest', re.match(r'\d+', node['problemcode'])[0],
                         re.sub(r'^\d+', '', node['problemcode'])) for node in placeholders}
            if (len(starts) != len(placeholders) or any(len(keys) != 1 for _, keys in starts)
                    or {next(iter(keys)) for _, keys in starts} != declared):
                raise ValueError('The article has task headings that need explicit boundaries.')
            context = children[:starts[0][0]]
            sections = []
            for i, (first, keys) in enumerate(starts):
                last = starts[i + 1][0] if i + 1 < len(starts) else len(children)
                nodes = children[first:last]
                found = [p for node in nodes for p in
                         ([node] if 'problemTutorial' in node.get('class', []) else node.select('.problemTutorial'))]
                if len(found) != 1 or found[0]['problemcode'] != ''.join(next(iter(keys))[1:]):
                    raise ValueError('A task heading does not bound exactly its own tutorial.')
                if next(iter(keys)) == key:
                    sections = nodes
            unit = soup.new_tag('div')
            for node in sections:
                unit.append(copy(node))
            locator.update(layout='credit_headings' if credited else 'task_headings',
                           unit_elements_sha256=[digest(node) for node in sections])
        else:
            unit = placeholder
            while unit.parent is not block:
                unit = unit.parent
            if len(unit.select('.problemTutorial')) + int('problemTutorial' in unit.get('class', [])) != 1:
                raise ValueError('The selected tutorial shares an unsplit task container.')
            context = []
            for sibling in children:
                if sibling.select('.problemTutorial') or 'problemTutorial' in sibling.get('class', []):
                    break
                context.append(sibling)
            units = []
            for node in placeholders:
                while node.parent is not block:
                    node = node.parent
                units.append(node)
            if any(node not in [*context, *units] for node in children):
                raise ValueError('The article has additional task content that needs explicit boundaries.')
        for node in [*context, unit]:
            selected.append(copy(node))
        locator.update(selector='.problemTutorial', problem_code=code,
                       element_sha256=digest(placeholder), unit_sha256=digest(unit),
                       context_sha256=[digest(node) for node in context])
    else:
        links = [a for a in block.select('a[href]') if task_key(urljoin(url, a['href']))]
        keys = {task_key(urljoin(url, a['href'])) for a in links}
        heading = topic.select_one(':scope > .title').get_text(' ', strip=True)
        # A single task link alone is insufficient for a multi-problem article.
        if keys == {key} and title.casefold() in heading.casefold():
            selected.append(copy(block))
            locator.update(selector='.ttypography', element_sha256=digest(block),
                           task_links_sha256=[digest(a) for a in links])
        elif len(keys) > 1 and key in keys:
            children = [node for node in block.children if isinstance(node, Tag)]
            starts = []
            for index, node in enumerate(children):
                anchors = [a for a in node.select('a[href]') if task_key(urljoin(url, a['href']))]
                if len(anchors) == 1 and node.get_text(' ', strip=True) == anchors[0].get_text(' ', strip=True):
                    starts.append((index, task_key(urljoin(url, anchors[0]['href']))))
            if len(starts) != len(keys) or {task for _, task in starts} != keys:
                raise ValueError('The static article has task headings that need explicit boundaries.')
            context = children[:starts[0][0]]
            first = next(i for i, (_, task) in enumerate(starts) if task == key)
            stop = starts[first + 1][0] if first + 1 < len(starts) else len(children)
            nodes = children[starts[first][0]:stop]
            for node in [*context, *nodes]:
                selected.append(copy(node))
            locator.update(selector='.ttypography', layout='task_headings',
                           element_sha256=digest(block), unit_elements_sha256=[digest(node) for node in nodes],
                           context_sha256=[digest(node) for node in context])
        else:
            raise ValueError('This article is not an identified single-problem editorial.')
    heading = soup.new_tag('h2')
    original = topic.select_one(':scope > .title a')
    for child in list(original.contents):
        # The source wraps a title in a paragraph; headings cannot contain it.
        if isinstance(child, Tag) and child.name == 'p':
            for text in list(child.contents):
                heading.append(copy(text))
        else:
            heading.append(copy(child))
    selected.insert(0, heading)
    author = topic.select_one(':scope > .info > a[href^="/profile/"]')
    if author:
        credit = soup.new_tag('p')
        credit.append('By ')
        credit.append(copy(author))
        heading.insert_after(credit)
    return soup, selected, locator


def load_tutorial(payload, expected):
    result = json.loads(payload)
    if result.get('success') != 'true' or result.get('public') != 'true':
        raise ValueError('The requested tutorial is not a successful public result.')
    soup = BeautifulSoup(result['html'], 'lxml')
    links = soup.select('h3 a[href]')
    if len(links) != 1 or task_key(urljoin(ENDPOINT, links[0]['href'])) != task_key(expected):
        raise ValueError('The loaded tutorial heading belongs to a different task.')
    content = soup.select('.problem-statement')
    if len(content) != 1 or len(content[0].get_text(' ', strip=True)) < 80:
        raise ValueError('The loaded tutorial does not contain a complete explanation.')
    if soup.select('.problemTutorial, iframe, object, embed'):
        raise ValueError('The loaded tutorial has unresolved source content.')
    return soup


def validate_review(output, prefix, review, problem, inputs=None):
    """Recheck identity, source selection, and every additional source payload."""
    if review['judge_url'] != problem['link'].get('cf'):
        raise ValueError('The editorial no longer matches the catalog task binding.')
    if review.get('judge_binding'):
        current = linked_editorial(output, problem, review['url'])
        if not current or current != review['judge_binding']:
            raise ValueError('The problem-to-editorial source link differs from its receipt.')
    inputs = inputs or {}
    body = inputs['html'] if 'html' in inputs else prefix.with_suffix('.html').read_bytes()
    soup, selected, locator = select_task(body, review['url'], review['judge_url'], problem['title'])
    if locator != review['locator']:
        raise ValueError('The editorial source selection differs from its receipt.')
    parts = review.get('source_parts', [])
    if locator['selector'] == '.problemTutorial':
        if len(parts) != 1:
            raise ValueError('A loaded tutorial needs its original JSON response.')
        part = parts[0]
        expected_path = prefix.with_suffix('.tutorial.json').relative_to(output).as_posix()
        if (part['path'] != expected_path or part['url'] != ENDPOINT or part['method'] != 'POST'
                or part['parameters'] != {'problemCode': locator['problem_code']}):
            raise ValueError('The tutorial response does not identify the source request.')
        payload = inputs['tutorial'] if 'tutorial' in inputs else (output / part['path']).read_bytes()
        if digest(payload) != part['sha256']:
            raise ValueError('The loaded tutorial response changed after review.')
        loaded = load_tutorial(payload, review['judge_url'])
        placeholder = selected.select_one('.problemTutorial')
        wrapper = soup.new_tag('div')
        for child in list(loaded.body.contents):
            wrapper.append(child)
        placeholder.replace_with(wrapper)
    elif parts:
        raise ValueError('A static article has unexpected tutorial payloads.')
    return soup, selected
