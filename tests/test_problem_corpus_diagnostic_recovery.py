"""Only an exact reproduced new native-font warning may supplement raw diagnostics."""
import copy
import unittest
from scripts.problem_corpus_diagnostic_recovery import MESSAGE,reviewed_diagnostics

def report(messages):
    return {'pdf_diagnostics':[{'id':'same','sha256':'a'*64,'operation':'verify_pdf','messages':messages}]}

class NativeFontDiagnosticTests(unittest.TestCase):
    def test_reproduced_warning_retains_both_raw_reports_and_existing_message_order(self):
        before=report(['old one','old two']);after=report(['old one',MESSAGE,'old two','... repeated 8 times...'])
        originals=copy.deepcopy((before,after));result=reviewed_diagnostics(before,after,{MESSAGE})
        self.assertEqual(result['status'],'passed-after-reproduced-native-font-diagnostic-review')
        self.assertEqual((before,after),originals)
        self.assertFalse(result['unrecognized_diagnostics_accepted'])

    def test_unknown_or_unreproduced_warning_is_rejected(self):
        for messages,reproduced in [(['old',MESSAGE],set()),(['old','different font warning'],{MESSAGE})]:
            with self.subTest(messages=messages),self.assertRaises(ValueError):
                reviewed_diagnostics(report(['old']),report(messages),reproduced)

    def test_removed_or_reordered_previous_warning_is_rejected(self):
        for messages in (['old one',MESSAGE],['old two',MESSAGE,'old one']):
            with self.subTest(messages=messages),self.assertRaises(ValueError):
                reviewed_diagnostics(report(['old one','old two']),report(messages),{MESSAGE})

    def test_changed_diagnostic_identity_is_rejected(self):
        after=report(['old',MESSAGE]);after['pdf_diagnostics'][0]['sha256']='b'*64
        with self.assertRaises(ValueError):reviewed_diagnostics(report(['old']),after,{MESSAGE})

if __name__=='__main__':unittest.main()
