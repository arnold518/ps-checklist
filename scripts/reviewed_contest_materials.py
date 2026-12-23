"""Apply source-bound, manually reviewed material choices to a raw batch."""

import copy
from storage.app import StorageError


def selection(artifact, review):
    item = (review or {}).get('rows', {}).get(str(artifact['row']))
    if not item:
        return None
    for key, value in item['sourceLinks'].items():
        if artifact['raw'].get('link.' + key) != value:
            raise StorageError('Reviewed materials refer to a different source edition.')
    roster = [(p['url'], p['name']) for s in artifact['result']['data']['sources']
        if s['data']['source'] == item['rosterSource'] for p in s['data'].get('problems') or []]
    if roster != [(p['url'], p['title']) for p in item['roster']]:
        raise StorageError('The reviewed native problem roster changed.')
    return item


def apply(body, item):
    if not item:
        return
    contest = body['contest']
    rules = body['refresh']['contest']
    manual = set(rules.get('manual', []))
    for material in item.get('materials', []):
        contest['materials'] = [m for m in contest['materials'] if m['role'] != material['role']]
        contest['materials'].append(copy.deepcopy(material))
    members = {p['problemId'] for p in contest['problems']}
    by_url = {url: p['id'] for p in body['problems'] for url in p['link'].values() if url}
    for selected in item.get('problemMaterials', []):
        pid = by_url.get(selected['problemUrl'])
        if pid not in members:
            raise StorageError('A reviewed document has no matching contest problem.')
        material = {key: value for key, value in selected.items() if key != 'problemUrl'}
        material['problemId'] = pid
        contest['problemMaterials'] = [m for m in contest.get('problemMaterials', [])
            if (m['problemId'], m['role']) != (pid, material['role'])]
        contest['problemMaterials'].append(material)
        field = f'problemMaterials.{pid}.{material["role"]}'
        manual.add(field)
        rules.get('problemMaterialSources', {}).pop(field, None)
    if item.get('official'):
        contest['link']['official'] = item['official']
        manual.add('link.official')
    rules['manual'] = sorted(manual)
