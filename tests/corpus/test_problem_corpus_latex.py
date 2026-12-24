import unittest

from corpus.batches.problem_corpus_latex import convert, group, strip_comments


def unit(body):
    return '\\begin{problem}{Example}{}{}{3 seconds}\n'+body+'\n\\end{problem}\n'


class NativeLatexTests(unittest.TestCase):
    def test_unnumbered_display_equation_retains_cases_and_following_text(self):
        source=unit('\\begin{equation*}f(x)=\\begin{cases}0 & x<0\\\\1 & x\\ge0\\end{cases}\\end{equation*}\n\\noindent Following $x$.')
        markdown,_=convert(source,index='J',context='')
        self.assertIn(r'\begin{cases}',markdown)
        self.assertIn(r'x\ge0',markdown)
        self.assertIn('Following',markdown)
        with self.assertRaises(ValueError):convert(unit(r'\begin{equation}x=1\end{equation}'),index='J',context='')

    def test_explicit_grid_profile_keeps_values_bold_suffixes_and_every_rule(self):
        table=r'\begin{tabular}{|r|l|}\hline Decimal & Comment \\\hline 10{\bf 10} & 2nd number \\\hline\end{tabular}'
        with self.assertRaises(ValueError):convert(unit(table),index='B',context='')
        markdown,proof=convert(unit(table),index='B',context='',table_profile='olymp-grid-v1')
        self.assertIn(r'10\mathbf{10}',markdown)
        self.assertIn(r'\text{2nd number}',markdown)
        self.assertEqual(markdown.count(r'\hline'),3)
        self.assertEqual(proof['native_tables'][0]['rows'][1],['10{\\bf 10}','2nd number'])

    def test_grid_profile_rejects_unknown_commands_columns_and_incomplete_rows(self):
        for table in [r'\begin{tabular}{r}\unknown{lost}\end{tabular}',
                      r'\begin{tabular}{p{2cm}}text\end{tabular}',
                      r'\begin{tabular}{rr}one\end{tabular}']:
            with self.subTest(table=table),self.assertRaises(ValueError):
                convert(unit(table),index='I',context='',table_profile='olymp-grid-v1')

    def test_balanced_arguments_keep_nested_math_and_escaped_braces(self):
        self.assertEqual(group(r'{a {b} \} c}', 0)[0], r'a {b} \} c')
        with self.assertRaisesRegex(ValueError, 'Unclosed'):
            group('{unfinished', 0)

    def test_comments_and_escaped_percent_follow_tex_rules(self):
        self.assertEqual(strip_comments('first% comment\nsecond'), 'firstsecond')
        self.assertEqual(strip_comments(r'100\% complete'), r'100\% complete')
        self.assertEqual(strip_comments('a\\\\% comment\nb'), 'a\\\\b')

    def test_argument_comments_do_not_change_brace_balance_or_block_the_next_argument(self):
        self.assertEqual(group('% ignored }\n {a% ignored {\nb}', 0)[0], 'a% ignored {\nb')

    def test_reviewed_olymp_sample_profile_keeps_spaces_and_decodes_only_known_syntax(self):
        source = unit('\\Examples\\begin{examplewide}\\exmp{\nOh  No\n}{% ignored }\n~x \\&\\& y\n}\\end{examplewide}')
        markdown, proof = convert(source, index='A', context='', sample_profile='olymp-2016')
        self.assertEqual(proof['sample_cases'], [{'input': 'Oh  No', 'output': ' x && y'}])
        self.assertIn(' x && y', markdown)
        for sample in [r'\input{file}', r'\unknown', '$x$', 'a&b']:
            with self.subTest(sample=sample), self.assertRaisesRegex(ValueError, 'Unreviewed macro'):
                convert(unit('\\begin{example}\\exmp{1}{'+sample+'}\\end{example}'),
                        index='H', context='', sample_profile='olymp-2016')

    def test_minipage_figures_keep_each_caption_in_source_order(self):
        source = unit(r'\begin{figure}\begin{minipage}[c]{0.5\textwidth}\centering\includegraphics{one}\\First caption\end{minipage}'
                      r'\begin{minipage}[c]{0.5\textwidth}\includegraphics{two}\\$k=2$\end{minipage}\end{figure}')
        markdown, proof = convert(source, index='M', context='', graphics={
            'one': {'path': '../assets/one.svg', 'alt': 'First'},
            'two': {'path': '../assets/two.svg', 'alt': 'Second'}})
        self.assertLess(markdown.index('../assets/one.svg'), markdown.index('First caption'))
        self.assertLess(markdown.index('First caption'), markdown.index('../assets/two.svg'))
        self.assertLess(markdown.index('../assets/two.svg'), markdown.index('$k=2$'))
        self.assertEqual(proof['graphic_placements'], {'one': 1, 'two': 1})

    def test_printed_corrections_keep_their_footnotes_and_old_values(self):
        source = unit(r'After $[20\,000]_{r}$\footnote{\textsc{Erratum!} limits changed (original text was: $10\,000$)} passages.')
        markdown, _ = convert(source, index='I', context='')
        self.assertIn('[^1]', markdown)
        self.assertIn('limits changed', markdown)
        self.assertIn(r'$10\,000$', markdown)
        self.assertIn('smallcaps', markdown)

    def test_literal_sample_spacing_survives_comment_removal(self):
        body = '\\Examples\n\\begin{example}\n\\exmp{\n  100  literal  \n}{\nYes\n}% comment\n\\end{example}'
        markdown, proof = convert(unit(body), index='A', context='')
        self.assertEqual(proof['sample_cases'], [{'input': '  100  literal  ', 'output': 'Yes'}])
        self.assertIn('100  literal', markdown)
        self.assertNotIn('comment', markdown)

    def test_tex_active_sample_characters_need_an_explicit_source_profile(self):
        for sample in ['~[3, 5', '100% literal', '$x$', 'a&b', '#1', 'a_b', 'a^b', '{group}']:
            with self.subTest(sample=sample), self.assertRaisesRegex(ValueError, 'macro-expanded sample'):
                convert(unit('\\Examples\\begin{example}\\exmp{1}{'+sample+'\n}\\end{example}'),
                        index='L', context='')

    def test_numbered_code_keeps_percent_operators_and_does_not_invent_return(self):
        body = '\\lstset{numbers=left, stepnumber=1}\n\\begin{lstlisting}\nr = r * a % n;\n} // original\n\\end{lstlisting}'
        markdown, proof = convert(unit(body), index='H', context='')
        self.assertIn('1  r = r * a % n;', markdown)
        self.assertNotIn('return', markdown)
        self.assertTrue(proof['code_listings'][0]['line_numbers_retained'])

    def test_every_graphic_needs_a_native_pdf_binding(self):
        source = unit(r'\begin{center}\includegraphics[width=0.5\textwidth]{pics/example.ps}\end{center}')
        with self.assertRaisesRegex(ValueError, 'Unbound native PDF graphic'):
            convert(source, index='A', context='')
        markdown, proof = convert(source, index='A', context='', graphics={
            'pics/example.ps': {'path': '../assets/native.svg', 'alt': 'Native source figure'}})
        self.assertIn('../assets/native.svg', markdown)
        self.assertEqual(proof['graphic_placements'], {'pics/example.ps': 1})

    def test_three_column_samples_keep_both_streams_and_the_illustration(self):
        source = unit(r'\Examples \begin{examplethree}\exmp{1}{2}{\includegraphics{pic}}\end{examplethree}')
        markdown, proof = convert(source, index='A', context='', graphics={
            'pic': {'path': '../assets/native.svg', 'alt': 'Diagram'}})
        self.assertEqual(proof['sample_cases'], [{'input': '1', 'output': '2'}])
        self.assertIn('illustration', markdown)
        self.assertIn('../assets/native.svg', markdown)

    def test_native_center_layout_command_keeps_its_bound_illustration(self):
        source = unit(r'\Example \begin{examplethree}\exmp{1}{2}{\center\includegraphics{pic}}\end{examplethree}')
        markdown, proof = convert(source, index='C', context='', graphics={
            'pic': {'path': '../assets/native.svg', 'alt': 'Directed example graph'}})
        self.assertIn('../assets/native.svg', markdown)
        self.assertEqual(proof['graphic_placements'], {'pic': 1})
        self.assertNotIn('\\center', markdown)
        self.assertIn('#### Example\n', markdown)
        self.assertNotIn('#### Examples\n', markdown)

    def test_unknown_raw_tex_and_file_reads_are_rejected(self):
        for body in [r'\input{/a/file}', r'\unreviewed{content}']:
            with self.assertRaises(ValueError):
                convert(unit(body), index='A', context='')

    def test_struck_text_and_math_inside_query_formats_are_retained(self):
        markdown, proof = convert(unit(r'\st{a cactus} a tree. Query \texttt{? $i$ $j$}.'), index='L', context='')
        self.assertIn('~~a cactus~~', markdown)
        self.assertIn('$i$', markdown)
        self.assertIn('$j$', markdown)
        self.assertEqual(proof['new_ready_roles'], 0)


if __name__ == '__main__':
    unittest.main()
