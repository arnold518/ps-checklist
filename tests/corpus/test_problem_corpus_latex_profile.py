import unittest

from corpus.batches import problem_corpus_latex as predecessor
from corpus.batches.problem_corpus_latex_profile import convert


def identity(source, converter):
    return source, []


class ProtectedNativeProfileTests(unittest.TestCase):
    def test_unchanged_simple_source_matches_predecessor(self):
        source = r'\begin{problem}{Title}{in}{out}{2 seconds}Text $x^2$.\end{problem}'
        expected, _ = predecessor.convert(source, index='A', context='')
        actual, proof = convert(source, index='A', context='', protected_profile=identity)
        self.assertEqual(actual, expected)
        self.assertEqual(proof['new_ready_roles'], 0)

    def test_profile_never_sees_literal_percent_or_code_comments(self):
        source = ('\\begin{problem}{Title}{in}{out}{2 seconds}\n'
                  '\\begin{quote}\n\\begin{verbatim}\n  x %= 2; // 100%\n'
                  '\\end{verbatim}\n\\end{quote}\n\\end{problem}')
        def profile(protected, converter):
            self.assertNotIn('100%', protected)
            self.assertEqual(len(converter.code), 1)
            return predecessor.strip_comments(protected), []
        actual, proof = convert(source, index='E', context='',
                                protected_profile=profile, allow_quotes=True)
        self.assertIn('x %= 2; // 100%', actual)
        self.assertIn('>', actual)
        self.assertTrue(proof['source_profile_after_literal_protection'])

    def test_unknown_commands_and_unbalanced_quotes_are_rejected(self):
        for body in (r'\newcommand{\lost}{value}Text',
                     r'\begin{quote}Text', r'\end{quote}Text'):
            source = r'\begin{problem}{Title}{in}{out}{2 seconds}'+body+r'\end{problem}'
            with self.subTest(body=body), self.assertRaises(ValueError):
                convert(source, index='A', context='', protected_profile=identity,
                        allow_quotes=True)


if __name__ == '__main__':
    unittest.main()
