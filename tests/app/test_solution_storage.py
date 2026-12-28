"""Solution versions, ownership and practice record links on real PostgreSQL."""

import json
import unittest

import test_deployment_storage as deployment
import test_storage as foundation

A, B, P, C = deployment.A, deployment.B, deployment.P, deployment.C


def files(*pairs):
    return "'" + json.dumps([{'name': name, 'text': text} for name, text in pairs]).replace("'", "''") + "'::jsonb"


def save(text='int main(){}', extra=''):
    return f"SELECT public.save_solution('{P}',{files(('main.cpp', text))}{extra});"


AS_B = f"SET LOCAL request.jwt.claims='{{\"sub\":\"{B}\"}}';"
PRACTICE = f"SELECT set_config('test.practice',user_data.create_practice('{C}','2026-10-08')->>'id',true);"
LINK = f",'{C}',current_setting('test.practice')::uuid"


class SolutionStorageTests(unittest.TestCase):
    execute = classmethod(foundation.StorageTests.execute.__func__)
    remove_container = classmethod(foundation.StorageTests.remove_container.__func__)
    setUpClass = classmethod(foundation.StorageTests.setUpClass.__func__)
    records = classmethod(deployment.DeploymentStorageTests.records.__func__)

    def lines(self, sql):
        return self.execute(sql, role='authenticated', user=A).stdout.strip().splitlines()

    def denied(self, sql, role='authenticated'):
        self.assertNotEqual(self.execute(sql, role=role, user=A, check=False).returncode, 0)

    def test_changed_code_adds_a_version_and_a_retry_does_not(self):
        results = [json.loads(line) for line in self.lines(save('one') + save('one') + save('two') + save('one'))]
        self.assertEqual([(r['version'], r['created']) for r in results], [(1, True), (1, False), (2, True), (3, True)])
        self.assertEqual(results[0]['id'], results[1]['id'])
        listed = json.loads(self.lines(save('one') + save('둘') + f"SELECT public.problem_solutions('{P}');")[-1])
        self.assertEqual([(s['version'], s['files']) for s in listed],
                         [(2, [{'name': 'main.cpp', 'size': 3}]), (1, [{'name': 'main.cpp', 'size': 3}])])

    def test_code_is_private_to_its_owner(self):
        keep = "SELECT set_config('test.id',public.save_solution('%s',%s)->>'id',true);" % (P, files(('a.cpp', 'x')))
        own = json.loads(self.lines(keep + "SELECT public.solution(current_setting('test.id')::uuid);")[-1])
        self.assertEqual(own['files'], [{'name': 'a.cpp', 'text': 'x'}])
        other = self.lines(keep + AS_B + "SELECT public.solution(current_setting('test.id')::uuid) IS NULL,"
                           f"public.problem_solutions('{P}'),public.delete_solution(current_setting('test.id')::uuid),"
                           "(SELECT count(*) FROM user_data.solutions);")[-1]
        self.assertEqual(other, 't|[]|f|0')
        self.assertEqual(self.lines(keep + "SELECT public.delete_solution(current_setting('test.id')::uuid);"
                                    "SELECT count(*) FROM user_data.solutions;")[-2:], ['t', '0'])
        self.denied(save() + "UPDATE user_data.solutions SET version=9;")
        self.denied(f"INSERT INTO user_data.solutions(user_id,problem_id,version,files) VALUES('{B}','{P}',1,{files(('a.cpp', 'x'))});")
        self.denied(save(), role='anon')

    def test_deleting_a_practice_record_keeps_the_code(self):
        sql = PRACTICE + save(extra=LINK) + "SELECT user_data.delete_practice(current_setting('test.practice')::uuid);"
        saved = json.loads(self.lines(sql + f"SELECT public.problem_solutions('{P}');")[-1])[0]
        self.assertEqual((saved['contestId'], saved['practiceId']), (C, None))

    def test_a_contest_can_be_practiced_again_on_another_date(self):
        create = "SELECT user_data.create_practice('%s','%s');"
        self.assertEqual(self.lines(create % (C, '2026-10-08') + create % (C, '2026-10-09')
                                    + 'SELECT count(*) FROM user_data.practice_sessions;')[-1], '2')
        self.denied(create % (C, '2026-10-08') * 2)

    def test_references_must_belong_together(self):
        self.denied(PRACTICE + AS_B + save(extra=LINK))
        self.denied(PRACTICE + save(extra=",NULL,current_setting('test.practice')::uuid"))
        self.denied(save(extra=f",'{foundation.identity(999)}'"))
        self.denied(f"SET LOCAL ROLE service_role; UPDATE catalog.problems SET is_public=false WHERE id='{P}';"
                    "SET LOCAL ROLE authenticated;" + save())

    def test_file_rules(self):
        def attempt(value):
            return f"SELECT public.save_solution('{P}',{value});"
        self.lines(attempt(files(('Alice.cpp', 'a'), ('Bob.cpp', 'b'))))
        self.lines(attempt(files(('a.cpp', 'x' * 262144))))
        for bad in [files(), files(('../a.cpp', 'x')), files(('.a', 'x')), files(('a.cpp', 'x'), ('a.cpp', 'y')),
                    files(*[(f'{n}.cpp', 'x') for n in range(11)]), files(('a.cpp', 'x' * 262145)),
                    "'{}'::jsonb", "'[1]'::jsonb", "'[{\"name\":\"a.cpp\"}]'::jsonb",
                    "'[{\"name\":\"a.cpp\",\"text\":\"x\",\"more\":1}]'::jsonb", 'NULL']:
            self.denied(attempt(bad))


if __name__ == '__main__':
    unittest.main()
