import unittest
from unittest import mock

from astra_plugin_sdk import BadArguments, Unauthorized

from spotify_control.client import SpotifyClient
from spotify_control.settings import Settings


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.content = b"x" if payload is not None else b""

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)


class FakeTokens:
    def __init__(self):
        self.refreshes = 0

    def access_token(self, client_id):
        return "access"

    def force_refresh(self, client_id):
        self.refreshes += 1
        return "new-access"


class ClientTests(unittest.TestCase):
    def make(self, responses, tokens=None, **config):
        settings = {"client_id": "cid", "auto_transfer": False, **config}
        client = SpotifyClient(lambda: Settings(settings), tokens or FakeTokens())
        client._session = FakeSession(responses)
        return client

    def test_playlist_tracks_uses_items_and_item_field(self):
        client = self.make([FakeResponse(200, {"items": [
            {"item": {"uri": "spotify:track:1", "name": "New", "artists": [], "album": {}}},
            {"track": {"uri": "spotify:track:2", "name": "Old", "artists": [], "album": {}}},
        ]})])
        tracks = client.playlist_tracks("pid")
        self.assertEqual([t["name"] for t in tracks], ["New", "Old"])
        self.assertIn("/playlists/pid/items", client._session.calls[0][1])
        self.assertNotIn("/tracks", client._session.calls[0][1])

    def test_add_tracks_batches_by_100_with_offsets(self):
        client = self.make([FakeResponse(201, {"snapshot_id": "a"})] * 3)
        uris = [f"spotify:track:{index}" for index in range(250)]
        client.playlist_add_tracks("pid", uris, position=5)
        bodies = [call[2]["json"] for call in client._session.calls]
        self.assertEqual([len(body["uris"]) for body in bodies], [100, 100, 50])
        self.assertEqual([body["position"] for body in bodies], [5, 105, 205])
        self.assertTrue(all("/playlists/pid/items" in call[1] for call in client._session.calls))

    def test_remove_tracks_uses_items_key(self):
        client = self.make([FakeResponse(200, {"snapshot_id": "a"})])
        client.playlist_remove_tracks("pid", ["abc", "def"])
        body = client._session.calls[0][2]["json"]
        self.assertEqual(body["items"], [
            {"uri": "spotify:track:abc"},
            {"uri": "spotify:track:def"},
        ])
        self.assertIn("/playlists/pid/items", client._session.calls[0][1])

    def test_like_uses_library_with_full_uri(self):
        client = self.make([FakeResponse(200, {})])
        client.like("spotify:track:abc")
        method, url, kwargs = client._session.calls[0]
        self.assertEqual(method, "PUT")
        self.assertTrue(url.endswith("/me/library"))
        self.assertEqual(kwargs["params"], {"uris": "spotify:track:abc"})

    def test_is_liked(self):
        client = self.make([FakeResponse(200, [True])])
        self.assertTrue(client.is_liked("abc"))
        self.assertIn("/me/library/contains", client._session.calls[0][1])

    def test_401_refreshes_and_retries_once(self):
        tokens = FakeTokens()
        client = self.make(
            [FakeResponse(401), FakeResponse(200, {"display_name": "Me"})],
            tokens=tokens,
        )
        self.assertEqual(client.me()["display_name"], "Me")
        self.assertEqual(tokens.refreshes, 1)
        self.assertEqual(len(client._session.calls), 2)

    def test_second_401_is_unauthorized(self):
        tokens = FakeTokens()
        client = self.make([FakeResponse(401), FakeResponse(401)], tokens=tokens)
        with self.assertRaises(Unauthorized):
            client.me()
        self.assertEqual(tokens.refreshes, 1)

    def test_403_premium(self):
        client = self.make([FakeResponse(403, {"error": {"reason": "PREMIUM_REQUIRED"}})])
        with self.assertRaises(BadArguments) as caught:
            client.pause()
        self.assertIn("Premium", str(caught.exception))

    def test_transfer_omits_play_when_not_set(self):
        client = self.make([FakeResponse(204)])
        client.transfer("dev")
        self.assertEqual(client._session.calls[0][2]["json"], {"device_ids": ["dev"]})

    def test_transfer_can_pause(self):
        client = self.make([FakeResponse(204)])
        client.transfer("dev", play=False)
        self.assertEqual(
            client._session.calls[0][2]["json"],
            {"device_ids": ["dev"], "play": False},
        )

    def test_auto_device_matches_windows_hostname(self):
        client = self.make([])
        devices = [
            {"id": "phone", "name": "Phone", "type": "Smartphone", "active": False},
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.client.socket.gethostname", return_value="DESKTOP-X"):
            target = client.configured_device(devices)
        self.assertEqual(target["id"], "pc")

    def test_auto_device_prefers_single_computer(self):
        client = self.make([])
        devices = [
            {"id": "phone", "name": "Phone", "type": "Smartphone", "active": True},
            {"id": "pc", "name": "Other-PC", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.client.socket.gethostname", return_value="DESKTOP-X"):
            target = client.configured_device(devices)
        self.assertEqual(target["id"], "pc")

    def test_auto_device_prefers_active_computer(self):
        client = self.make([])
        devices = [
            {"id": "pc1", "name": "One", "type": "Computer", "active": False},
            {"id": "pc2", "name": "Two", "type": "Computer", "active": True},
        ]
        with mock.patch("spotify_control.client.socket.gethostname", return_value="DESKTOP-X"):
            target = client.configured_device(devices)
        self.assertEqual(target["id"], "pc2")

    def test_configured_name_wins_over_auto(self):
        client = self.make([], device_name="Studio")
        devices = [
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "active": True},
            {"id": "studio", "name": "Studio", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.client.socket.gethostname", return_value="DESKTOP-X"):
            target = client.configured_device(devices)
        self.assertEqual(target["id"], "studio")

    def test_stale_name_falls_back_to_auto(self):
        client = self.make([], device_name="Astra")
        devices = [
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.client.socket.gethostname", return_value="DESKTOP-X"):
            target = client.configured_device(devices)
        self.assertEqual(target["id"], "pc")

    def test_ensure_device_transfers_detected_computer(self):
        client = self.make(
            [
                FakeResponse(200, {"devices": [
                    {"id": "phone", "name": "Phone", "type": "Smartphone", "is_active": False},
                    {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "is_active": False},
                ]}),
                FakeResponse(204),
            ],
            auto_transfer=True,
        )
        with mock.patch("spotify_control.client.socket.gethostname", return_value="DESKTOP-X"):
            self.assertTrue(client.ensure_device())
        self.assertEqual(
            client._session.calls[1][2]["json"],
            {"device_ids": ["pc"], "play": False},
        )

    def test_auto_device_skips_restricted(self):
        client = self.make([])
        devices = [
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "restricted": True},
            {"id": "pc2", "name": "Other", "type": "Computer", "restricted": False},
        ]
        with mock.patch("spotify_control.client.socket.gethostname", return_value="DESKTOP-X"):
            target = client.configured_device(devices)
        self.assertEqual(target["id"], "pc2")


if __name__ == "__main__":
    unittest.main()
