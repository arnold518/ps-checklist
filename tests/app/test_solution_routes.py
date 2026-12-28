"""Local preview routes for solution code, without a database."""

from types import SimpleNamespace
import unittest

from storage.app import StorageError
from storage.solutions import dispatch

P, S = '00000000-0000-4000-8000-000000000003', '00000000-0000-4000-8000-000000000004'
FILES = [{'name': 'main.cpp', 'text': 'int main(){}'}]


class SolutionRouteTests(unittest.TestCase):
    def send(self, method, path, body=None, found=True):
        calls = []
        app = SimpleNamespace(session=lambda handler: ('token', {'id': 'user'}),
                              rpc=lambda *call: calls.append(call) or found)
        dispatch(app, SimpleNamespace(path='/api' + path), method, path.split('?')[0], body or {})
        return calls[0]

    def test_routes_use_the_signed_in_token(self):
        self.assertEqual(self.send('POST', '/user/solution', {'problemId': P, 'files': FILES}),
            ('public', 'save_solution', {'p_problem_id': P, 'p_files': FILES, 'p_contest_id': None, 'p_practice_id': None}, 'token'))
        self.assertEqual(self.send('GET', f'/user/solutions?problemId={P}', found=[]),
                         ('public', 'problem_solutions', {'p_problem_id': P}, 'token'))
        self.assertEqual(self.send('GET', f'/user/solution?id={S}'), ('public', 'solution', {'p_id': S}, 'token'))
        self.assertEqual(self.send('POST', '/user/solution/delete', {'id': S}), ('public', 'delete_solution', {'p_id': S}, 'token'))

    def test_malformed_requests_are_rejected(self):
        for body in [{'files': FILES}, {'problemId': 'x', 'files': FILES}, {'problemId': None, 'files': FILES},
                     {'problemId': P, 'files': 'x'}, {'problemId': P, 'files': [None]},
                     {'problemId': P, 'files': [{'name': 'a.cpp', 'text': '\0'}]},
                     {'problemId': P, 'files': FILES, 'practiceId': 1}, {'problemId': P, 'files': FILES, 'userId': P}]:
            with self.assertRaises(StorageError):
                self.send('POST', '/user/solution', body)
        for method, path in [('GET', '/user/solution?id=x'), ('GET', '/user/solutions'), ('POST', '/user/solutions'),
                             ('GET', '/user/solution/delete')]:
            with self.assertRaises(StorageError):
                self.send(method, path)
        with self.assertRaises(StorageError) as missing:
            self.send('GET', f'/user/solution?id={S}', found=None)
        self.assertEqual(missing.exception.status, 404)


if __name__ == '__main__':
    unittest.main()
