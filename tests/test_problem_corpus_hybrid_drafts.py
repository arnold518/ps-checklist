"""Native structure restoration must retain data and keep uncertain math partial."""
import json
import unittest
from scripts.import_usaco_corpus_html import MARKDOWN,pandoc,expand_html_blocks
from scripts.problem_corpus_hybrid_drafts import restore
from scripts.problem_corpus_pipeline import find_nodes

HEADER='### Example Task\n\nInput file: *`standard input`*  \nOutput file: *`standard output`*  \nTime limit: 1 second  \nMemory limit: 1024 mebibytes\n'
TABLE='| standard input | standard output |\n|---|---|\n| 1 | 5 |\n'
SAMPLES='*`standard input`*\n\n``` text\n1\n```\n\n*`standard output`*\n\n``` text\n5\n```\n'
parse=lambda value:json.loads(pandoc(value,MARKDOWN,'json'))


class HybridDraftTests(unittest.TestCase):
    def test_native_samples_replace_table_without_changing_body_math(self):
        raw=parse('## Example Task\n\nKeep $10^9$ unchanged.\n\n'+TABLE)
        result,_=restore(raw,parse(HEADER+'\n'+SAMPLES),{'native_header_markdown':HEADER,'assets':[]},set())
        ast=expand_html_blocks(parse(result))
        self.assertTrue(result.startswith(HEADER))
        self.assertEqual([node[1] for node in find_nodes(ast,'CodeBlock')],['1','5'])
        self.assertEqual(find_nodes(ast,'Math'),find_nodes(raw,'Math'))

    def test_interactive_leading_blank_and_alternation_survive(self):
        samples='<table><thead><tr><th>standard input</th><th>standard output</th></tr></thead><tbody><tr><td><pre>&#10;1</pre></td><td><pre>? 1&#10;&#10;! 1</pre></td></tr></tbody></table>'
        result,_=restore(parse(TABLE),parse(HEADER+'\n'+samples),{'native_header_markdown':HEADER,'assets':[]},set())
        self.assertEqual([node[1] for node in find_nodes(expand_html_blocks(parse(result)),'CodeBlock')],['\n1','? 1\n\n! 1'])

    def test_absent_or_duplicate_sample_anchors_are_rejected(self):
        for value in ['No table.',TABLE+'\n\n'+TABLE]:
            with self.subTest(value=value),self.assertRaises(ValueError):
                restore(parse(value),parse(HEADER+'\n'+SAMPLES),{'native_header_markdown':HEADER,'assets':[]},set())

    def test_unbound_figure_is_rejected_and_bound_labels_remain_in_svg(self):
        fragment=parse(HEADER+'\n'+SAMPLES+'\n![native](../assets/native.svg)\n')
        native={'native_header_markdown':HEADER,'assets':[{'path':'../assets/native.svg'}]}
        with self.assertRaises(ValueError):restore(parse(TABLE),fragment,native,{'1.25'})
        result,removed=restore(parse(TABLE+'\nNote\n\n1.25\n\nCaption text.'),fragment,native,{'1.25'})
        self.assertIn('Caption text.',result)
        self.assertEqual(len(find_nodes(parse(result),'Image')),1)
        self.assertTrue(any(row['reason']=='native-figure-labels-retained-inside-SVG' for row in removed))


if __name__=='__main__':unittest.main()
