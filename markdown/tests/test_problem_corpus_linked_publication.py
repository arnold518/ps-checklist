import copy
import unittest

from corpus.batches.problem_corpus_linked_publication import verified_contest_counters


class LinkedPublicationCounterTests(unittest.TestCase):
    def fixture(self):
        before={'contests':{cid:{'materials':{role:{'order_status':status,'coverage_status':status}
            for role,status in [('statement','verified'),('editorial','unverified')]}}
            for cid in ('one','two','other')}}
        after=copy.deepcopy(before)
        for cid in ('one','two'):
            after['contests'][cid]['materials']['editorial'].update(order_status='verified',coverage_status='verified')
        old={key:{'verified':3,'unverified':3,'missing':0} for key in ('contest_pdf_order','contest_pdf_coverage')}
        fresh={key:{'verified':5,'unverified':1,'missing':0} for key in old}
        return before,after,old,fresh

    def test_exact_two_editorial_upgrades_match_both_authoritative_histograms(self):
        args=self.fixture();result=verified_contest_counters(*args,['one','two'])
        self.assertEqual(result['contest_pdf_order']['changed_editorial_contest_ids'],['one','two'])

    def test_an_unrelated_status_change_is_rejected_even_with_adjusted_totals(self):
        before,after,old,fresh=self.fixture()
        after['contests']['other']['materials']['editorial'].update(order_status='verified',coverage_status='verified')
        fresh={key:{'verified':6,'unverified':0,'missing':0} for key in old}
        with self.assertRaises(ValueError):verified_contest_counters(before,after,old,fresh,['one','two'])

    def test_a_stale_predecessor_or_fresh_report_is_rejected(self):
        before,after,old,fresh=self.fixture()
        for label in ('old','fresh'):
            a,b=copy.deepcopy(old),copy.deepcopy(fresh)
            (a if label=='old' else b)['contest_pdf_order']['verified']+=1
            with self.assertRaises(ValueError):verified_contest_counters(before,after,a,b,['one','two'])


if __name__=='__main__':unittest.main()
