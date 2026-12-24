import http.server
import socket
import threading
import time
import unittest
from unittest import mock

import requests
from support import FakeResponse

from spotify_control import auth


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class TokenRequestTests(unittest.TestCase):
    def refresh(self, answer):
        with mock.patch.object(auth.requests, "post", side_effect=[answer]):
            return auth.refresh_tokens("cid", "token")

    def test_errors_are_told_apart(self):
        cases = [
            (requests.ConnectionError(), auth.AuthUnavailable),
            (FakeResponse(503), auth.AuthUnavailable),
            (FakeResponse(429, {}), auth.AuthUnavailable),
            (FakeResponse(200), auth.AuthUnavailable),
            (FakeResponse(400, {"error": "invalid_grant"}), auth.AuthRejected),
            (FakeResponse(400, {"error": "invalid_client"}), auth.AuthClientInvalid),
        ]
        for answer, expected in cases:
            with self.subTest(expected=expected), self.assertRaises(expected):
                self.refresh(answer)

    def test_other_refusals_do_not_mean_dead_tokens(self):
        with self.assertRaises(auth.AuthError) as caught:
            self.refresh(FakeResponse(400, {"error": "invalid_request"}))
        self.assertNotIsInstance(caught.exception, auth.AuthRejected)


class LoopbackTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.uri = f"http://127.0.0.1:{self.port}/callback"

    def test_returns_query_and_ignores_foreign_state(self):
        seen = []

        def browser():
            seen.append(requests.get(self.uri, params={"code": "evil", "state": "no"}, timeout=5).status_code)
            seen.append(requests.get(self.uri, params={"code": "good", "state": "yes"}, timeout=5).status_code)

        result = auth.run_loopback(self.uri, 5, browser, state="yes")
        self.assertEqual(result["code"], "good")
        self.assertEqual(seen, [400, 200])

    def test_times_out(self):
        started = time.monotonic()
        with self.assertRaises(TimeoutError):
            auth.run_loopback(self.uri, 0.2)
        self.assertLess(time.monotonic() - started, 3)

    def test_busy_port_is_noticed_at_once(self):
        # HTTPServer itself allows address reuse: the exact clash that used to
        # leave sign-in waiting while the other program got the redirect.
        other = http.server.HTTPServer(("127.0.0.1", self.port), http.server.BaseHTTPRequestHandler)
        thread = threading.Thread(target=other.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        opened = mock.Mock()
        try:
            with self.assertRaises(auth.PortBusy):
                auth.run_loopback(self.uri, 5, opened)
        finally:
            other.shutdown()
            other.server_close()
        opened.assert_not_called()


if __name__ == "__main__":
    unittest.main()
