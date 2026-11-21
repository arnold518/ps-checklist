"""AtCoder Problems response and cursor regressions."""

import json
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from crawler.contracts import FetchContext, FetchError
from crawler.judge_sync import atcoder_batch
from crawler.transport import Page


class AtCoderBatchTests(unittest.TestCase):
    def setUp(self):
        self.base = {'contest_id': 'abc001', 'problem_id': 'abc001_1', 'user_id': 'owner',
                     'language': 'C++', 'result': 'WA', 'point': 20.0}
        self.transport = Mock()

    def row(self, number, epoch, **fields):
        return dict(self.base, id=number, epoch_second=epoch, **fields)

    def reply(self, *rows):
        self.transport.get.return_value = Page('', json.dumps(rows), '')

    def batch(self, cursor=None):
        return atcoder_batch(self.transport, 'Owner', cursor or {}, FetchContext(5))

    def test_inclusive_page_boundary_keeps_attempts_with_equal_timestamps(self):
        self.reply(self.row(1, 10), self.row(2, 20), self.row(3, 20))
        with patch('crawler.judge_sync.ATCODER_PAGE_SIZE', 3):
            rows, cursor, done = self.batch()
            self.assertFalse(done)
            self.assertEqual([(r['id'], r['verdict'], r['points']) for r in rows],
                             [(1, 'WA', 20), (2, 'WA', 20), (3, 'WA', 20)])
            self.reply(self.row(2, 20), self.row(3, 20))
            rows, cursor, done = self.batch(cursor)
            url = self.transport.get.call_args.args[0]
            self.assertEqual(parse_qs(urlsplit(url).query)['from_second'], ['20'])
            self.assertTrue(done)
            self.assertEqual(cursor, {'watermark': 20})

    def test_refuses_saturated_timestamp_and_mismatched_handle(self):
        self.reply(self.row(2, 20), self.row(3, 20))
        with patch('crawler.judge_sync.ATCODER_PAGE_SIZE', 2):
            with self.assertRaisesRegex(FetchError, 'could not advance'):
                self.batch({'page': 20, 'watermark': 20})
        self.reply(self.row(4, 22, user_id='another'))
        with self.assertRaisesRegex(FetchError, 'invalid submission'):
            self.batch()
