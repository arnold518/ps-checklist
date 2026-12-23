import unittest

from scripts.nwerc2024_native_markdown import convert, verify_markdown

ASSET = {'path':'../assets/native.svg', 'alt':'Native source chart'}


class NativeEditorialTests(unittest.TestCase):
    def convert(self, body):
        return convert(r'\begin{frame}\frametitle{\problemtitle}'+body+r'\end{frame}',
            index='A',title='Example',author='Native Author',context_blocks=[],charts=[ASSET],
            graphics={},tikz_assets=[],statistics={})

    def test_literal_bytes_protected_before_comments_and_layout(self):
        body,ast,proof = self.convert(r'\begin{verbatim}'+'\n'+r'x = "$%"; // \pause is literal'+'\n'+r'\end{verbatim}')
        self.assertIn('x = "$%"; // \\pause is literal',body)
        self.assertTrue(proof['literal_protection_before_layout'])
        self.assertEqual(len(proof['code_listings']),1)
        with self.assertRaises(ValueError):
            verify_markdown(body.replace('$%','$',1),ast)

    def test_math_and_nested_list_semantic_faults_rejected(self):
        body,ast,_=self.convert(r'\begin{block}{Solution}\begin{itemize}\item Use $k+1$.\begin{itemize}\item Keep $n$.\end{itemize}\end{itemize}\end{block}')
        with self.assertRaises(ValueError):verify_markdown(body.replace('k+1','k-1'),ast)
        with self.assertRaises(ValueError):verify_markdown(body.replace('Keep','Drop'),ast)

    def test_unknown_commands_and_unbound_graphics_rejected(self):
        for tex in [r'\silentlydrop{Important proof}',r'\input{remote.tex}',r'\includegraphics{unknown.pdf}']:
            with self.subTest(tex=tex), self.assertRaises(ValueError):self.convert(tex)

    def test_unreviewed_overlay_and_preamble_rejected(self):
        with self.assertRaises(ValueError):
            self.convert(r'\begin{itemize}\item<1-2> Visible claim.\end{itemize}')
        with self.assertRaises(ValueError):
            convert(r'Lost preamble.\begin{frame}\frametitle{\problemtitle}Body\end{frame}',
                index='A',title='Test',author='Test',context_blocks=[],charts=[ASSET],graphics={},tikz_assets=[],statistics={})

    def test_printed_quotes_remain_content_invariant(self):
        body,ast,_=self.convert(r"Print ``\texttt{infinity}''.")
        self.assertIn('infinity',body)
        with self.assertRaises(ValueError):verify_markdown(body.replace('“',''),ast)


if __name__=='__main__':unittest.main()
