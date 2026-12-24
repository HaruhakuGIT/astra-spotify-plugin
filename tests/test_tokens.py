import threading
import time
import unittest
from unittest import mock

from astra_plugin_sdk import NotConfigured, Unauthorized, Unavailable

from spotify_control.auth import AuthClientInvalid, AuthRejected, AuthUnavailable
from spotify_control.storage import StorageBusy
from spotify_control.tokens import TokenManager


class FakeStore:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.cleared = False

    def load(self):
        return None if self.cleared or not self.data else dict(self.data)

    def save(self, data):
        self.data = dict(data)

    def clear(self):
        self.data = {}
        self.cleared = True


def expired(**overrides):
    data = {
        "v": 1,
        "access_token": "old-access",
        "refresh_token": "old-refresh",
        "expires_at": time.time() - 10,
        "scopes": ["user-read-private"],
    }
    data.update(overrides)
    return data


class TokenManagerTests(unittest.TestCase):
    def test_cached_access_token(self):
        store = FakeStore(expired(expires_at=time.time() + 3600, access_token="fresh"))
        manager = TokenManager(store)
        self.assertEqual(manager.access_token("client"), "fresh")

    def test_refresh_rotates_and_saves(self):
        store = FakeStore(expired())
        manager = TokenManager(store)
        with mock.patch(
            "spotify_control.tokens.auth.refresh_tokens",
            return_value={"access_token": "new", "expires_in": 3600, "refresh_token": "rotated"},
        ):
            self.assertEqual(manager.access_token("client"), "new")
        self.assertEqual(store.data["access_token"], "new")
        self.assertEqual(store.data["refresh_token"], "rotated")
        self.assertGreater(store.data["expires_at"], time.time())

    def test_missing_refresh_token(self):
        manager = TokenManager(FakeStore({}))
        with self.assertRaises(Unauthorized):
            manager.access_token("client")

    def test_failed_refresh_clears_store(self):
        store = FakeStore(expired())
        manager = TokenManager(store)
        with mock.patch(
            "spotify_control.tokens.auth.refresh_tokens",
            side_effect=AuthRejected("no"),
        ):
            with self.assertRaises(Unauthorized):
                manager.access_token("client")
        self.assertTrue(store.cleared)

    def test_outage_keeps_the_sign_in(self):
        store = FakeStore(expired())
        manager = TokenManager(store)
        with mock.patch("spotify_control.tokens.auth.refresh_tokens", side_effect=AuthUnavailable("offline")):
            with self.assertRaises(Unavailable):
                manager.access_token("client")
        self.assertFalse(store.cleared)
        self.assertTrue(manager.has_tokens())

    def test_wrong_client_id_keeps_the_sign_in(self):
        store = FakeStore(expired())
        with mock.patch("spotify_control.tokens.auth.refresh_tokens", side_effect=AuthClientInvalid("no")):
            with self.assertRaises(NotConfigured):
                TokenManager(store).access_token("client")
        self.assertFalse(store.cleared)

    def test_busy_file_is_not_a_sign_out(self):
        store = FakeStore(expired())
        store.load = mock.Mock(side_effect=StorageBusy("locked"))
        with self.assertRaises(Unavailable):
            TokenManager(store).access_token("client")
        self.assertFalse(store.cleared)

    def test_rotated_token_survives_a_failed_save(self):
        store = FakeStore(expired())
        store.save = mock.Mock(side_effect=OSError("disk full"))
        manager = TokenManager(store)
        answer = {"access_token": "new", "expires_in": 0.001, "refresh_token": "rotated"}
        with mock.patch("spotify_control.tokens.auth.refresh_tokens", return_value=answer) as refresh, \
                self.assertLogs("spotify_control.tokens", "WARNING"):
            manager.access_token("client")
            manager.access_token("client")
        self.assertEqual([call.args[1] for call in refresh.call_args_list], ["old-refresh", "rotated"])

    def test_late_401_does_not_refresh_twice(self):
        manager = TokenManager(FakeStore(expired(expires_at=time.time() + 3600, access_token="fresh")))
        manager.access_token("client")
        with mock.patch("spotify_control.tokens.auth.refresh_tokens") as refresh:
            self.assertEqual(manager.force_refresh("client", "older"), "fresh")
        refresh.assert_not_called()

    def test_concurrent_refresh_happens_once(self):
        store = FakeStore(expired())
        manager = TokenManager(store)
        calls = []

        def refresh(client_id, token):
            calls.append(token)
            time.sleep(0.05)
            return {"access_token": "new", "expires_in": 3600}

        results = []
        with mock.patch("spotify_control.tokens.auth.refresh_tokens", side_effect=refresh):
            threads = [
                threading.Thread(target=lambda: results.append(manager.access_token("client")))
                for _ in range(6)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(calls, ["old-refresh"])
        self.assertEqual(results, ["new"] * 6)

    def test_force_refresh_ignores_valid_access(self):
        store = FakeStore(expired(expires_at=time.time() + 3600))
        manager = TokenManager(store)
        with mock.patch(
            "spotify_control.tokens.auth.refresh_tokens",
            return_value={"access_token": "new", "expires_in": 3600},
        ) as refresh:
            self.assertEqual(manager.force_refresh("client"), "new")
        refresh.assert_called_once()

    def test_clear_resets_cache(self):
        store = FakeStore(expired(expires_at=time.time() + 3600, access_token="fresh"))
        manager = TokenManager(store)
        self.assertEqual(manager.access_token("client"), "fresh")
        manager.clear()
        self.assertFalse(manager.has_tokens())


if __name__ == "__main__":
    unittest.main()
