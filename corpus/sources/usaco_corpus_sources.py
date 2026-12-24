"""Bind complete catalog lineups to fingerprinted official USACO archives."""

import hashlib
from pathlib import Path
import re
from urllib.parse import parse_qs, urljoin, urlsplit

from bs4 import BeautifulSoup

from catalog.usaco_official import normalize, official_url


def digest(value):
    return hashlib.sha256(value if isinstance(value, bytes) else str(value).encode()).hexdigest()


def archive_binding(contest, problems, body, url, relative):
    if (not official_url(url) or 'USA Computing Olympiad (USACO)' not in contest['category']
            or contest['link'].get('official') not in (url, 'https://usaco.org/index.php')):
        raise ValueError('The official USACO archive does not match this catalog contest.')
    division = contest['category'][-1].removesuffix(' Division')
    label = contest.get('contestLabel')
    if division not in ('Bronze', 'Silver', 'Gold', 'Platinum') or not label:
        raise ValueError('The USACO edition needs an explicit catalog division and contest label.')
    soup = BeautifulSoup(body, 'lxml')
    headings = []
    for heading in soup.select('h2'):
        match = re.fullmatch(r'USACO (\d{4}) (.+?) Contest, (Bronze|Silver|Gold|Platinum)(?: Division)?',
                             heading.get_text(' ', strip=True))
        if (match and match[1] == str(contest['year']) and normalize(match[2]) == normalize(label)
                and match[3] == division):
            headings.append(heading)
    if len(headings) != 1:
        raise ValueError('The official archive does not identify one matching USACO edition and division.')
    heading = headings[0]
    panels = []
    for sibling in heading.next_siblings:
        if getattr(sibling, 'name', None) == 'h2':
            break
        if getattr(sibling, 'name', None) == 'div' and 'historypanel' in sibling.get('class', []):
            panels.append(sibling)
    if len(panels) != len(contest['problems']) or not panels:
        raise ValueError('The official USACO lineup does not cover the entire catalog contest.')
    members = []
    for number, (member, panel) in enumerate(zip(contest['problems'], panels, strict=True), 1):
        title_node, ordinal = panel.select_one('b'), panel.select_one('h1')
        problem = problems[member['problemId']]
        if (not title_node or not ordinal or ordinal.get_text(strip=True) != str(number)
                or str(member['index']) not in (str(number), chr(64 + number))
                or normalize(title_node.get_text(' ', strip=True)) != normalize(problem['title'])):
            raise ValueError('A USACO source task title, ordinal, or catalog index differs.')
        statements, editorials = [], []
        for anchor in panel.select('a[href]'):
            target = urljoin(url, anchor['href'])
            if not official_url(target):
                raise ValueError('A USACO archive task link leaves its organizer site.')
            query = parse_qs(urlsplit(target).query)
            if (query.get('page') == ['viewproblem2'] and len(query.get('cpid', [])) == 1
                    and re.fullmatch(r'\d+', query['cpid'][0])):
                statements.append(target)
            if anchor.get_text(' ', strip=True) == 'Solution':
                editorials.append(target)
        if len(statements) != 1 or len(editorials) != 1:
            raise ValueError('A USACO archive task needs one statement and one solution link.')
        members.append({'problem_id': problem['id'], 'index': member['index'],
            'title': title_node.get_text(' ', strip=True), 'ordinal': number,
            'statement_url': statements[0], 'editorial_url': editorials[0],
            'panel_sha256': digest(panel)})
    if any(len({m[role + '_url'] for m in members}) != len(members) for role in ('statement', 'editorial')):
        raise ValueError('The official USACO lineup repeats a task source link.')
    return {'version': 1, 'contest_id': contest['id'], 'archive_url': url,
        'archive_path': relative, 'archive_sha256': digest(body),
        'section_heading': heading.get_text(' ', strip=True), 'section_heading_sha256': digest(heading),
        'problems': members}


def validate_binding(output, review, problem, role, contests, problems):
    binding = review.get('organizer_binding')
    if (review.get('organizer') != 'usaco' or not isinstance(binding, dict)
            or binding.get('version') != 1 or role not in ('statement', 'editorial')
            or review['contest_id'] != binding.get('contest_id') or review['contest_id'] not in contests):
        raise ValueError('The reviewed USACO source needs a current organizer binding.')
    relative = binding.get('archive_path')
    if not isinstance(relative, str) or Path(relative).is_absolute():
        raise ValueError('A USACO archive needs a relative saved input path.')
    path = (output / relative).resolve()
    if not path.is_relative_to((output / 'inputs').resolve()):
        raise ValueError('The USACO archive must remain inside saved inputs.')
    if not path.is_file() or digest(path.read_bytes()) != binding.get('archive_sha256'):
        raise ValueError('The saved USACO organizer archive changed or is unavailable.')
    expected = archive_binding(contests[review['contest_id']], problems, path.read_bytes(),
                               binding['archive_url'], relative)
    if binding != expected:
        raise ValueError('The USACO organizer binding differs from its complete published lineup.')
    selected = [member for member in expected['problems'] if member['problem_id'] == problem['id']]
    if len(selected) != 1 or selected[0][role + '_url'] != review['url']:
        raise ValueError('The USACO organizer task or statement/editorial source differs.')
    return {'url': review['url'], 'scope': 'problem', 'contest_id': review['contest_id'], 'language': 'en'}
