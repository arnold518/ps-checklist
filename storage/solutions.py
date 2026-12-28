"""Local-preview equivalent of the hosted solution code operations."""

import uuid
from urllib.parse import parse_qs, urlsplit

from .app import StorageError


def identifier(value):
    try:
        return str(uuid.UUID(value))
    except (ValueError, TypeError, AttributeError):
        raise StorageError('Provide a valid ID.') from None


def dispatch(app, handler, method, route, body):
    token, _ = app.session(handler)
    if method == 'GET' and route != '/user/solution/delete':
        key, name, parameter = (('problemId', 'problem_solutions', 'p_problem_id') if route == '/user/solutions'
                                else ('id', 'solution', 'p_id'))
        query = parse_qs(urlsplit(handler.path).query)
        if set(query) != {key} or len(query[key]) != 1:
            raise StorageError('Provide one ID.')
        found = app.rpc('public', name, {parameter: identifier(query[key][0])}, token)
        if found is None:
            raise StorageError('This solution does not exist.', 404, 'NOT_FOUND')
        return found
    if method != 'POST' or route == '/user/solutions':
        raise StorageError('Unsupported solution operation.', 405)
    if route == '/user/solution/delete':
        if set(body) != {'id'}:
            raise StorageError('Provide one ID.')
        return app.rpc('public', 'delete_solution', {'p_id': identifier(body['id'])}, token)
    files = body.get('files')
    if (not {'problemId', 'files'} <= set(body) <= {'problemId', 'files', 'contestId', 'practiceId'}
            or not isinstance(files, list) or any(not isinstance(file, dict) or not isinstance(file.get('text'), str)
                                                  or '\0' in file['text'] for file in files)):
        raise StorageError('Provide a problem and its files as text.')
    optional = {key: None if body.get(key) is None else identifier(body[key]) for key in ('contestId', 'practiceId')}
    return app.rpc('public', 'save_solution', {'p_problem_id': identifier(body['problemId']), 'p_files': files,
        'p_contest_id': optional['contestId'], 'p_practice_id': optional['practiceId']}, token)
