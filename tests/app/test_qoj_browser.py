"""Browser TLS keeps QOJ cookie rotation, redirect guards and byte limits."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.request import Request

from crawler.qoj import QojAccessError, QojClient, _BrowserHttpsHandler
from test_qoj_access import CONTEST_URL, FixtureTransport, PAGE


class BrowserTransportTests(unittest.TestCase):
    def setUp(self):
        self.fixture = FixtureTransport()
        self.client = QojClient('fixture-user', 'fixture-password', browser_fallback=True)
        self.calls = []

    def request(self, method, url, **options):
        self.calls.append(url)
        self.assertFalse(options['allow_redirects'])
        native = self.fixture.https_open(Request(url, data=options['data'], headers=options['headers']))
        chunks = [native.read()]
        return SimpleNamespace(status_code=native.status,
            headers=SimpleNamespace(multi_items=lambda: list(native.headers.raw_items())),
            iter_content=lambda **_: iter(chunks), close=native.close)

    def test_login_session_reuse_and_expiry_keep_real_cookie_processing(self):
        with patch('curl_cffi.requests.request', side_effect=self.request):
            self.assertTrue(self.client._enable_browser())
            self.assertEqual(self.client.fetch_page(CONTEST_URL).html, PAGE)
            self.assertEqual(self.client.fetch_page(CONTEST_URL).html, PAGE)
            self.assertEqual(self.fixture.login_count, 1)
            self.fixture.expired = True
            self.assertEqual(self.client.fetch_page(CONTEST_URL).html, PAGE)
            self.assertEqual(self.fixture.login_count, 2)
            self.assertTrue(any(url.endswith('/login?locale=en') for url in self.calls))

    def test_redirect_is_validated_before_browser_can_send_credentials_elsewhere(self):
        with patch('curl_cffi.requests.request', side_effect=self.request):
            self.client._enable_browser()
            self.client.fetch_page(CONTEST_URL)
            self.fixture.redirect = 'https://example.com/'
            with self.assertRaises(QojAccessError) as result:
                self.client.fetch_page(CONTEST_URL)
            self.assertEqual(result.exception.code, 'INVALID_URL')
            self.assertTrue(all(url.startswith('https://qoj.ac/') for url in self.calls))

    def test_response_limit_stops_stream_and_closes_connection(self):
        closed = []
        response = SimpleNamespace(iter_content=lambda **_: iter([b'first', b'too much']),
                                   close=lambda: closed.append(True))
        self.client._response_limit = 6
        request = Request(CONTEST_URL)
        request.timeout = 5
        with patch('curl_cffi.requests.request', return_value=response):
            with self.assertRaises(QojAccessError) as result:
                _BrowserHttpsHandler(self.client).https_open(request)
        self.assertEqual(result.exception.code, 'RESOURCE_TOO_LARGE')
        self.assertEqual(closed, [True])

    def test_plain_permission_denial_is_not_treated_as_a_tls_challenge(self):
        with patch('curl_cffi.requests.request', side_effect=self.request):
            self.client._enable_browser()
            self.client.fetch_page(CONTEST_URL)
            self.fixture.page_status = 403
            with self.assertRaises(QojAccessError) as result:
                self.client.fetch_page(CONTEST_URL)
            self.assertEqual(result.exception.code, 'UPSTREAM_FORBIDDEN')
            self.assertEqual(self.fixture.login_count, 1)
