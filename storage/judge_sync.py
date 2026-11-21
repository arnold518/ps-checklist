"""Same-origin preview routes for private judge connections."""

import re
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from .app import StorageError


def dispatch(app, handler, method, route, body, token, user):
    if not user:
        raise StorageError('Sign in to sync submissions.', 401, 'AUTH_REQUIRED')
    if method == 'GET' and route == '/user/judge-sync':
        return app.rpc('public', 'judge_connections', {}, token)
    if method == 'GET' and route == '/user/judge-sync/submissions':
        query = parse_qs(urlsplit(handler.path).query, keep_blank_values=True)
        if set(query) - {'before', 'problemId', 'judge'} or any(len(values) != 1 for values in query.values()):
            raise StorageError('Invalid submission query.')
        judge = query.get('judge', ['cf'])[0]
        before = query.get('before', [None])[0]
        problem = query.get('problemId', [None])[0]
        if judge not in ('cf', 'atcoder'):
            raise StorageError('Invalid submission judge.')
        if before is not None and not re.fullmatch('[1-9][0-9]{0,17}', before):
            raise StorageError('Invalid submission cursor.')
        if problem is not None and str(UUID(problem)) != problem.lower():
            raise StorageError('Invalid problem ID.')
        rpc = 'atcoder_submissions' if judge == 'atcoder' else 'judge_submissions'
        return app.rpc('public', rpc, {'p_before': before, 'p_problem_id': problem}, token)
    if method == 'POST' and route in ('/user/judge-sync', '/user/judge-sync/run'):
        run = route.endswith('/run')
        handle = body.get('handle')
        if (set(body) != ({'judge'} if run else {'judge', 'handle'}) or body.get('judge') not in ('cf', 'boj', 'atcoder')
                or (handle is not None and not isinstance(handle, str))):
            raise StorageError('Invalid judge connection.')
        return app.rpc('public', 'set_judge_connection', {
            'p_judge': body['judge'], 'p_handle': handle.strip() if handle is not None else None, 'p_run': run,
        }, token)
    raise StorageError('Unsupported judge sync operation.')
