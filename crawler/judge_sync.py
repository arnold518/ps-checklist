"""Pull submission records and solved.ac observations for opted-in accounts."""

import logging
import math
import re
import threading
import time
from urllib.parse import urlencode

from crawler.contracts import FetchContext, FetchError
from crawler.sources.codeforces import api_result
from crawler.transport import ATCODER_SUBMISSION_HOST, ATCODER_SUBMISSION_PATH
from storage.app import StorageError

LOGGER = logging.getLogger(__name__)
CF_PAGE_SIZE = 100
CF_PAGE_OVERLAP = 25
ATCODER_PAGE_SIZE = 500
ATCODER_RECHECK_SECONDS = 7 * 86400


def codeforces_batch(transport, handle, cursor, context):
    offset = cursor.get('page', 1)
    query = urlencode({'handle': handle, 'from': offset, 'count': CF_PAGE_SIZE})
    page = transport.get('https://codeforces.com/api/user.status?' + query, context, cache=False)
    response = page.json()
    if isinstance(response, dict) and response.get('status') == 'FAILED':
        comment = str(response.get('comment', ''))
        if re.search(r'handle.*(?:not found|does not exist)', comment, re.I):
            raise FetchError('HANDLE_NOT_FOUND', 'Codeforces could not find that handle.', 404)
        if 'call limit' in comment.lower():
            raise FetchError('RATE_LIMITED', 'Codeforces rate limited submission sync.', 429, True, 600)
    rows = api_result(page)
    if not isinstance(rows, list) or len(rows) > CF_PAGE_SIZE:
        raise FetchError('UPSTREAM_PARSE_ERROR', 'Codeforces returned an invalid submission list.')
    ids = []
    submissions = []
    for row in rows:
        if (not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] < 1
                or type(row.get('creationTimeSeconds')) is not int
                or not 0 < row['creationTimeSeconds'] < 4102444800):
            raise FetchError('UPSTREAM_PARSE_ERROR', 'Codeforces returned an invalid submission.')
        ids.append(row['id'])
        author, problem = row.get('author'), row.get('problem')
        members = author.get('members', []) if isinstance(author, dict) else []
        if (not isinstance(members, list)
                or not any(isinstance(member, dict) and str(member.get('handle', '')).casefold() == handle.casefold()
                           for member in members)
                or not isinstance(problem, dict) or not isinstance(problem.get('name'), str)
                or not isinstance(row.get('programmingLanguage'), str)):
            raise FetchError('UPSTREAM_PARSE_ERROR', 'Could not verify a Codeforces submission.')
        index = problem.get('index')
        problem_contest = problem.get('contestId')
        key = (f'{problem_contest}/{index}' if type(problem_contest) is int and problem_contest > 0
               and isinstance(index, str) and re.fullmatch('[A-Za-z0-9]+', index) else None)
        contest = row.get('contestId')
        verdict, testset = row.get('verdict'), row.get('testset')
        points, max_points = row.get('points'), problem.get('points')
        if any(value is not None and (not isinstance(value, str) or not re.fullmatch('[A-Z0-9_]{1,64}', value))
               for value in (verdict, testset)):
            raise FetchError('UPSTREAM_PARSE_ERROR', 'Codeforces returned an invalid verdict or test set.')
        submissions.append({
            'id': row['id'], 'contest': contest if type(contest) is int and contest > 0 else None,
            'problem': key, 'name': problem['name'][:256], 'language': row['programmingLanguage'][:128],
            'epoch': row['creationTimeSeconds'], 'verdict': verdict, 'testset': testset,
            'points': points if type(points) in (int, float) and math.isfinite(points) else None,
            'max_points': max_points if type(max_points) in (int, float) and math.isfinite(max_points) else None,
        })

    if any(before <= after for before, after in zip(ids, ids[1:])):
        raise FetchError('UPSTREAM_PARSE_ERROR', 'Codeforces returned submissions out of order.')
    previous = cursor.get('watermark', 0)
    top = cursor.get('top', ids[0] if ids else previous)
    # Revisit recent verdicts because pretests can become final between syncs.
    past_recent = rows and rows[-1]['creationTimeSeconds'] < time.time() - 7 * 86400
    done = len(rows) < CF_PAGE_SIZE or bool(previous and ids[-1] <= previous and past_recent)
    new_cursor = {'watermark': max(previous, top)} if done else {
        'watermark': previous, 'top': top, 'page': offset + CF_PAGE_SIZE - CF_PAGE_OVERLAP}
    return submissions, new_cursor, done


def atcoder_batch(transport, handle, cursor, context):
    watermark = cursor.get('watermark', 0)
    start = cursor.get('page', max(0, watermark - ATCODER_RECHECK_SECONDS))
    query = urlencode({'user': handle, 'from_second': start})
    url = 'https://' + ATCODER_SUBMISSION_HOST + ATCODER_SUBMISSION_PATH + '?' + query
    rows = transport.get(url, context, cache=False).json()
    if not isinstance(rows, list) or len(rows) > ATCODER_PAGE_SIZE:
        raise FetchError('UPSTREAM_PARSE_ERROR', 'AtCoder Problems returned an invalid submission list.')
    records = []
    ids = set()
    last = start
    for row in rows:
        if not isinstance(row, dict):
            raise FetchError('UPSTREAM_PARSE_ERROR', 'AtCoder Problems returned an invalid submission.')
        sid, epoch = row.get('id'), row.get('epoch_second')
        user, contest, problem = (row.get(key) for key in ('user_id', 'contest_id', 'problem_id'))
        language, verdict, points = (row.get(key) for key in ('language', 'result', 'point'))
        if (type(sid) is not int or not 0 < sid < 10**18 or sid in ids
                or type(epoch) is not int or not max(1, last) <= epoch < 4102444800
                or not isinstance(user, str) or user.casefold() != handle.casefold()
                or any(not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', key)
                       for key in (contest, problem))
                or not isinstance(language, str) or not language.strip()
                or not isinstance(verdict, str) or not re.fullmatch(r'[A-Za-z0-9_? -]{1,32}', verdict)
                or type(points) not in (int, float) or not -1e12 <= points <= 1e12):
            raise FetchError('UPSTREAM_PARSE_ERROR', 'AtCoder Problems returned an invalid submission.')
        records.append({'id': sid, 'contest': contest, 'problem': problem, 'epoch': epoch,
                        'language': language[:128], 'verdict': verdict, 'points': points})
        ids.add(sid)
        last = epoch

    watermark = max(watermark, last)
    if len(rows) < ATCODER_PAGE_SIZE:
        return records, {'watermark': watermark}, True
    if last == start:
        raise FetchError('UPSTREAM_PARSE_ERROR', 'AtCoder Problems could not advance the submission cursor.')
    # from_second is inclusive, so a page boundary can share a submission timestamp.
    return records, {'watermark': watermark, 'page': last}, False


def boj_batch(solvedac, handle, cursor, context):
    config = solvedac.settings()
    page = cursor.get('page', 1)
    collecting_solves = cursor.get('phase') == 'solved'
    query = 'solved_by:' + handle if collecting_solves else f'tried_by:{handle} -solved_by:{handle}'
    if not solvedac.lock.acquire(timeout=context.remaining()):
        raise FetchError('UPSTREAM_TIMEOUT', 'Timed out waiting for the solved.ac client.', 504, True)
    try:
        if not cursor:
            try:
                solvedac.read('users/' + handle, {}, context, config)
            except FetchError as error:
                if error.status == 404:
                    raise FetchError('HANDLE_NOT_FOUND', 'solved.ac could not find that handle.', 404) from None
                raise
        judge = solvedac.boj_judge_id(context, config)
        data = solvedac.read('problems', {'q': query, 'page': page}, context, config, cost=3)
    finally:
        solvedac.lock.release()
    rows, total, size = (data.get(key) for key in ('problems', 'total', 'pageSize'))
    if (not isinstance(rows, list) or type(total) is not int or total < 0
            or type(size) is not int or not 1 <= size <= 50 or data.get('page') != page
            or data.get('diagnostics') or len(rows) != max(0, min(size, total - (page - 1) * size))):
        raise FetchError('UPSTREAM_PARSE_ERROR', 'solved.ac returned an invalid problem list.')
    ids = set()
    for problem in rows:
        if not isinstance(problem, dict):
            raise FetchError('UPSTREAM_PARSE_ERROR', 'solved.ac returned an invalid problem.')
        for ref in solvedac.judge_ids(problem):
            if ref['ojId'] == judge and ref['subId'] == '' and re.fullmatch('[1-9][0-9]{0,11}', ref['problemId']):
                ids.add(int(ref['problemId']))
    records = [{'id': value, 'status': 2 if collecting_solves else 1} for value in sorted(ids)]
    if page * size < total:
        return records, {'phase': 'solved' if collecting_solves else 'tried', 'page': page + 1}, False
    return (records, {}, True) if collecting_solves else (records, {'phase': 'solved', 'page': 1}, False)


def sync_connection(app, service, connection):
    params = {'p_id': connection['id'], 'p_lease': connection['lease']}
    context = FetchContext(45)
    try:
        if connection['judge'] == 'cf':
            records, cursor, done = codeforces_batch(service.transport, connection['handle'], connection['cursor'], context)
        elif connection['judge'] == 'atcoder':
            records, cursor, done = atcoder_batch(service.transport, connection['handle'], connection['cursor'], context)
        else:
            records, cursor, done = boj_batch(service.adapters['solvedac'], connection['handle'], connection['cursor'], context)
        params.update(p_cursor=cursor, p_records=records, p_done=done)
    except FetchError as error:
        params.update(p_cursor={}, p_records=[], p_done=False, p_error=str(error),
                      p_retry_after=error.retry_after or (21600 if error.status == 404 else 600))
    return app.rpc('public', 'finish_judge_sync', params, privileged=True)


def sync_one(app, service):
    connection = app.rpc('public', 'claim_judge_sync', {}, privileged=True)
    if not connection:
        return False
    sync_connection(app, service, connection)
    return True


def start_sync(app, service, stop):
    def run():
        while not stop.is_set():
            try:
                delay = 2 if sync_one(app, service) else 15
            except StorageError as error:
                LOGGER.warning('Judge sync storage unavailable (%s).', error.code)
                delay = 60
            except Exception:
                LOGGER.exception('Judge sync batch failed.')
                delay = 60
            stop.wait(delay)

    thread = threading.Thread(target=run, name='judge-sync', daemon=True)
    thread.start()
    return thread
