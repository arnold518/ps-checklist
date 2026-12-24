"""Guard an explicit native source replacement without weakening PDF recovery.

This composes checked scopes only. Installation must separately retain every
retired PDF and Markdown version and verify all intentional input revisions.
"""
import copy

from corpus.batches.problem_corpus_merge import counts, images, slots


def compose(baseline, before, after, targets, contest_id, role, source_url, source_sha256):
    if role not in ('statement', 'editorial') or not targets:
        raise ValueError('A source transition needs explicit native roles and targets.')
    if set(before['contests']) != {contest_id} or set(after['contests']) != {contest_id}:
        raise ValueError('A source transition requires one complete, closed contest.')
    members = {row['problemId'] for row in baseline['contests'][contest_id]['problems']}
    if (set(before['problems']) != members or set(after['problems']) != members or not targets <= members
            or before['contests'][contest_id] != baseline['contests'][contest_id]
            or any(before['problems'][pid] != baseline['problems'][pid] for pid in members)
            or any({m['contest_id'] for m in baseline['problems'][pid]['memberships']} != {contest_id}
                   for pid in members)):
        raise ValueError('Source transition baseline or complete membership closure changed.')

    def added_source(old, new):
        if (len(new) != len(old)+1 or new[1:] != old
                or new[0].get('url') != source_url
                or new[0].get('source_sha256') != source_sha256
                or new[0].get('contest_id') != contest_id):
            raise ValueError('Exactly one distinct source may precede the retained source inventory.')

    allowed = {'shared_candidates', 'preferred_source', 'markdown_status', 'markdown_sources',
               'pdf', 'assets', 'source_figures'}
    for pid in members:
        a, b = before['problems'][pid], after['problems'][pid]
        if {k: v for k, v in a.items() if k != 'materials'} != {
                k: v for k, v in b.items() if k != 'materials'}:
            raise ValueError('Problem identity or root metadata changed.')
        for other in ('statement', 'editorial'):
            old, new = a['materials'][other], b['materials'][other]
            if other != role:
                if old != new:
                    raise ValueError('An unrelated role changed.')
                continue
            added_source(old['shared_candidates'], new['shared_candidates'])
            if pid not in targets:
                if {k: v for k, v in old.items() if k != 'shared_candidates'} != {
                        k: v for k, v in new.items() if k != 'shared_candidates'}:
                    raise ValueError('An intact selected source, body, status or asset changed.')
                continue
            if ({k: v for k, v in old.items() if k not in allowed} != {
                    k: v for k, v in new.items() if k not in allowed}
                    or old['markdown_status'] != 'partial' or new['markdown_status'] != 'ready'
                    or not old.get('pdf') or not new.get('pdf') or new['pdf']['kind'] != 'excerpt'
                    or old['pdf']['sha256'] == new['pdf']['sha256']
                    or any(asset not in new['assets'] for asset in old['assets'])
                    or new.get('source_figures', []) != new['assets']):
                raise ValueError('A replacement changed protected provenance, readiness or native artwork.')
            source = new['pdf'].get('source') or {}
            if (source.get('url') != source_url or source.get('source_sha256') != source_sha256
                    or source.get('contest_id') != contest_id
                    or source.get('locator') != old['pdf']['source'].get('locator')):
                raise ValueError('The repaired excerpt needs its exact new edition and unchanged task locator.')
    a, b = before['contests'][contest_id], after['contests'][contest_id]
    if {k: v for k, v in a.items() if k != 'materials'} != {
            k: v for k, v in b.items() if k != 'materials'}:
        raise ValueError('Contest identity or lineup changed.')
    for other in ('statement', 'editorial'):
        old, new = a['materials'][other], b['materials'][other]
        if other != role:
            if old != new:
                raise ValueError('An unrelated contest role changed.')
            continue
        added_source(old['sources'], new['sources'])
        allowed_contest = {'sources', 'pdf', 'original_order', 'original_coverage', 'source_coverage_reviews'}
        if ({k: v for k, v in old.items() if k not in allowed_contest} != {
                k: v for k, v in new.items() if k not in allowed_contest}
                or new['pdf']['sha256'] != source_sha256
                or new['order_status'] != 'verified' or new['coverage_status'] != 'verified'
                or new['original_order']['source_sha256'] != source_sha256
                or new['original_coverage']['source_sha256'] != source_sha256):
            raise ValueError('Complete contest order, coverage, original versions or unrelated slots changed.')
    result = copy.deepcopy(baseline)
    result['problems'].update(copy.deepcopy(after['problems']))
    result['contests'].update(copy.deepcopy(after['contests']))
    reviews = [review for review in after.get('source_coverage_reviews', [])
               if (review['contest_id'], review['role'], review['url'], review['source_sha256'])
               == (contest_id, role, source_url, source_sha256)]
    if len(reviews) != 1 or any(review['url'] == source_url and review['contest_id'] == contest_id
                               for review in baseline.get('source_coverage_reviews', [])):
        raise ValueError('The source transition needs one new, independently checked native coverage review.')
    result['source_coverage_reviews'] = [*result.get('source_coverage_reviews', []), *copy.deepcopy(reviews)]
    result['counts'] = counts(result)
    old_slots, new_slots = slots(baseline), slots(result)
    expected = {('problems', pid, role, 'pdf') for pid in targets} | {('contests', contest_id, role, 'pdf')}
    changed = {key for key in old_slots if old_slots[key] != new_slots.get(key)}
    if old_slots.keys() != new_slots.keys() or changed != expected or not images(baseline) <= images(result):
        raise ValueError('An unexpected PDF slot changed or an active image was removed.')
    return result


def retained_slots(before, after, records):
    """Each changed primary slot needs its exact old PDF record in the vault."""
    old, new = slots(before), slots(after)
    expected = {key: value for key, value in old.items() if new.get(key) != value}
    actual = {tuple(row['slot']): row['pdf'] for row in records}
    if len(actual) != len(records) or actual != expected:
        raise ValueError('Every replaced PDF slot needs its exact retired source/provenance record.')
    return expected
