import unittest
from unittest import mock

import requests
from astra_plugin_sdk import RateLimited, Unavailable
from support import FakeResponse, make_client


class RetryTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("spotify_control.transport.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_next_is_not_repeated_after_a_server_error(self):
        client = make_client({("POST", "/me/player/next"): FakeResponse(502)})
        with self.assertRaises(Unavailable):
            client.next_track()
        self.assertEqual(len(client.transport.session.sent("POST")), 1)

    def test_reorder_is_not_repeated_after_a_server_error(self):
        client = make_client({("PUT", "/playlists/PL/items"): FakeResponse(500)})
        with self.assertRaises(Unavailable):
            client.playlist_reorder("PL", 0, 3)
        self.assertEqual(len(client.transport.session.sent("PUT")), 1)

    def test_reading_is_repeated_once(self):
        client = make_client({("GET", "/me"): [FakeResponse(502), FakeResponse(200, {"id": "u"})]})
        self.assertEqual(client.me(), {"id": "u"})

    def test_short_rate_limit_is_waited_out_even_for_post(self):
        client = make_client({("POST", "/me/player/next"): [FakeResponse(429, {}, {"Retry-After": "2"}), FakeResponse(204)]})
        client.next_track()
        self.sleep.assert_called_once_with(2.0)

    def test_long_rate_limit_is_reported_at_once(self):
        client = make_client({("GET", "/me"): FakeResponse(429, {}, {"Retry-After": "90"})})
        with self.assertRaises(RateLimited) as caught:
            client.me()
        self.assertEqual(caught.exception.retry_after, 90)
        self.sleep.assert_not_called()

    def test_exhausted_quota_is_not_retried(self):
        body = {"error": {"reason": "QUOTA_EXCEEDED"}}
        client = make_client({("GET", "/me"): FakeResponse(429, body, {"Retry-After": "1"})})
        with self.assertRaises(RateLimited) as caught:
            client.me()
        self.assertIn("квота", str(caught.exception))
        self.sleep.assert_not_called()

    def test_network_failure(self):
        client = make_client({("GET", "/me"): requests.ConnectionError()})
        with self.assertRaises(Unavailable):
            client.me()


if __name__ == "__main__":
    unittest.main()
