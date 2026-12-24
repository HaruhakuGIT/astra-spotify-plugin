import unittest
from types import SimpleNamespace
from unittest import mock

from astra_plugin_sdk import BadArguments, NotFound, Unauthorized, Unavailable

from spotify_control.client import SpotifyClient
from spotify_control.settings import Settings


class FakeLauncher:
    def __init__(self, device=None, error=None):
        self.device = device
        self.error = error
        self.ensure_calls = 0
        self.settings_seen = []

    def ensure_ready(self, devices, configured, *, activate=None, exe_path="", timeout=25):
        self.ensure_calls += 1
        self.settings_seen.append((exe_path, timeout))
        if self.error is not None:
            raise self.error
        if activate is not None:
            assert activate(self.device)
        return self.device

    def launch_now(self, exe_path=""):
        if self.error is not None:
            raise self.error
        return {
            "already_running": False,
            "target": SimpleNamespace(label="Spotify", kind="exe"),
        }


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

    def force_refresh(self, client_id, rejected=""):
        self.refreshes += 1
        return "new-access"


class ClientTests(unittest.TestCase):
    def make(self, responses, tokens=None, launcher=None, **config):
        settings = {"client_id": "cid", "auto_transfer": False, **config}
        client = SpotifyClient(
            lambda: Settings(settings),
            tokens or FakeTokens(),
            launcher or FakeLauncher(),
        )
        client.transport.session = FakeSession(responses)
        return client

    def test_playlist_tracks_uses_items_and_item_field(self):
        client = self.make([FakeResponse(200, {"items": [
            {"item": {"uri": "spotify:track:1", "name": "New", "artists": [], "album": {}}},
            {"track": {"uri": "spotify:track:2", "name": "Old", "artists": [], "album": {}}},
        ]})])
        tracks = client.playlist_tracks("pid")
        self.assertEqual([t["name"] for t in tracks], ["New", "Old"])
        self.assertIn("/playlists/pid/items", client.transport.session.calls[0][1])
        self.assertNotIn("/tracks", client.transport.session.calls[0][1])

    def test_add_tracks_batches_by_100_with_offsets(self):
        client = self.make([FakeResponse(201, {"snapshot_id": "a"})] * 3)
        uris = [f"spotify:track:{index}" for index in range(250)]
        client.playlist_add_tracks("pid", uris, position=5)
        bodies = [call[2]["json"] for call in client.transport.session.calls]
        self.assertEqual([len(body["uris"]) for body in bodies], [100, 100, 50])
        self.assertEqual([body["position"] for body in bodies], [5, 105, 205])
        self.assertTrue(all("/playlists/pid/items" in call[1] for call in client.transport.session.calls))

    def test_remove_tracks_uses_items_key(self):
        client = self.make([FakeResponse(200, {"snapshot_id": "a"})])
        client.playlist_remove_tracks("pid", ["abc", "def"])
        body = client.transport.session.calls[0][2]["json"]
        self.assertEqual(body["items"], [
            {"uri": "spotify:track:abc"},
            {"uri": "spotify:track:def"},
        ])
        self.assertIn("/playlists/pid/items", client.transport.session.calls[0][1])

    def test_like_uses_library_with_full_uri(self):
        client = self.make([FakeResponse(200, {})])
        client.like("spotify:track:abc")
        method, url, kwargs = client.transport.session.calls[0]
        self.assertEqual(method, "PUT")
        self.assertTrue(url.endswith("/me/library"))
        self.assertEqual(kwargs["params"], {"uris": "spotify:track:abc"})

    def test_is_liked(self):
        client = self.make([FakeResponse(200, [True])])
        self.assertTrue(client.is_liked("abc"))
        self.assertIn("/me/library/contains", client.transport.session.calls[0][1])

    def test_401_refreshes_and_retries_once(self):
        tokens = FakeTokens()
        client = self.make(
            [FakeResponse(401), FakeResponse(200, {"display_name": "Me"})],
            tokens=tokens,
        )
        self.assertEqual(client.me()["display_name"], "Me")
        self.assertEqual(tokens.refreshes, 1)
        self.assertEqual(len(client.transport.session.calls), 2)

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
        client.devices.transfer("dev")
        self.assertEqual(client.transport.session.calls[0][2]["json"], {"device_ids": ["dev"]})

    def test_transfer_can_pause(self):
        client = self.make([FakeResponse(204)])
        client.devices.transfer("dev", play=False)
        self.assertEqual(
            client.transport.session.calls[0][2]["json"],
            {"device_ids": ["dev"], "play": False},
        )

    def test_auto_device_matches_windows_hostname(self):
        client = self.make([])
        devices = [
            {"id": "phone", "name": "Phone", "type": "Smartphone", "active": False},
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            target = client.devices.configured(devices)
        self.assertEqual(target["id"], "pc")

    def test_auto_device_prefers_single_computer(self):
        client = self.make([])
        devices = [
            {"id": "phone", "name": "Phone", "type": "Smartphone", "active": True},
            {"id": "pc", "name": "Other-PC", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            target = client.devices.configured(devices)
        self.assertEqual(target["id"], "pc")

    def test_auto_device_prefers_active_computer(self):
        client = self.make([])
        devices = [
            {"id": "pc1", "name": "One", "type": "Computer", "active": False},
            {"id": "pc2", "name": "Two", "type": "Computer", "active": True},
        ]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            target = client.devices.configured(devices)
        self.assertEqual(target["id"], "pc2")

    def test_configured_name_wins_over_auto(self):
        client = self.make([], device_name="Studio")
        devices = [
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "active": True},
            {"id": "studio", "name": "Studio", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            target = client.devices.configured(devices)
        self.assertEqual(target["id"], "studio")

    def test_stale_name_falls_back_to_auto(self):
        client = self.make([], device_name="Astra")
        devices = [
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "active": False},
        ]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            target = client.devices.configured(devices)
        self.assertEqual(target["id"], "pc")

    def test_ensure_device_transfers_detected_computer(self):
        client = self.make(
            [
                FakeResponse(200, {"devices": [
                    {"id": "phone", "name": "Phone", "type": "Smartphone", "is_active": False},
                    {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "is_active": False},
                ]}),
                FakeResponse(204),
                FakeResponse(200, {"device": {"id": "pc"}}),
            ],
            auto_transfer=True,
        )
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            self.assertTrue(client.devices.ensure())
        self.assertEqual(
            client.transport.session.calls[1][2]["json"],
            {"device_ids": ["pc"], "play": False},
        )

    def test_auto_device_skips_restricted(self):
        client = self.make([])
        devices = [
            {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "restricted": True},
            {"id": "pc2", "name": "Other", "type": "Computer", "restricted": False},
        ]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            target = client.devices.configured(devices)
        self.assertEqual(target["id"], "pc2")

    def test_auto_device_skips_lone_phone_when_launch_enabled(self):
        client = self.make([])
        devices = [{"id": "phone", "name": "Phone", "type": "Smartphone", "active": False}]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            self.assertIsNone(client.devices.configured(devices))

    def test_auto_device_uses_lone_phone_when_launch_disabled(self):
        client = self.make([], auto_launch_spotify=False)
        devices = [{"id": "phone", "name": "Phone", "type": "Smartphone", "active": False}]
        with mock.patch("spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"):
            target = client.devices.configured(devices)
        self.assertEqual(target["id"], "phone")

    # ── auto-launch ──

    def test_ensure_device_does_not_launch_by_default(self):
        launcher = FakeLauncher(device={"id": "pc"})
        client = self.make(
            [FakeResponse(200, {"devices": []})],
            launcher=launcher,
            auto_transfer=True,
        )
        self.assertFalse(client.devices.ensure())
        self.assertEqual(launcher.ensure_calls, 0)

    def test_ensure_device_launches_and_transfers(self):
        launcher = FakeLauncher(device={"id": "pc", "name": "PC", "type": "Computer"})
        client = self.make(
            [
                FakeResponse(200, {"devices": []}),
                FakeResponse(204),
                FakeResponse(200, {"device": {"id": "pc"}}),
            ],
            launcher=launcher,
            auto_transfer=True,
        )
        self.assertTrue(client.devices.ensure(allow_launch=True))
        self.assertEqual(launcher.ensure_calls, 1)
        self.assertEqual(
            client.transport.session.calls[1][2]["json"],
            {"device_ids": ["pc"], "play": False},
        )

    def test_ensure_device_ignores_stale_transfer_and_launches(self):
        launcher = FakeLauncher(device={"id": "pc2", "name": "PC", "type": "Computer"})
        client = self.make(
            [
                FakeResponse(200, {"devices": [
                    {"id": "pc", "name": "DESKTOP-X", "type": "Computer", "is_active": False},
                ]}),
                FakeResponse(204),                        # accepted, but stale
                FakeResponse(200, {}),                    # player: nothing active
                FakeResponse(204),                        # transfer after launch
                FakeResponse(200, {"device": {"id": "pc2"}}),
            ],
            launcher=launcher,
            auto_transfer=True,
        )
        with mock.patch("spotify_control.devices.TRANSFER_VERIFY_SECS", 0.0), mock.patch(
            "spotify_control.devices.socket.gethostname", return_value="DESKTOP-X"
        ):
            self.assertTrue(client.devices.ensure(allow_launch=True))
        self.assertEqual(launcher.ensure_calls, 1)

    def test_transfer_to_rejects_accepted_but_inactive_device(self):
        client = self.make([FakeResponse(204), FakeResponse(200, {})])
        with mock.patch("spotify_control.devices.TRANSFER_VERIFY_SECS", 0.0):
            self.assertFalse(client.devices.activate({"id": "pc"}))

    def test_play_retries_after_404_no_active_device(self):
        client = self.make(
            [
                FakeResponse(404, {"error": {"reason": "NO_ACTIVE_DEVICE", "message": "Player command failed"}}),
                FakeResponse(204),
            ],
            auto_transfer=True,
        )
        client.devices.ensure = mock.Mock(side_effect=[False, True])
        client.play("spotify:track:1")
        self.assertEqual(client.devices.ensure.call_count, 2)

    def test_play_does_not_retry_plain_404(self):
        client = self.make([FakeResponse(404, {"error": {"message": "Not found"}})])
        client.devices.ensure = mock.Mock(return_value=False)
        with self.assertRaises(NotFound):
            client.play("spotify:track:1")
        self.assertEqual(client.devices.ensure.call_count, 1)

    def test_play_starts_spotify_and_retries(self):
        launcher = FakeLauncher(device={"id": "pc", "name": "PC", "type": "Computer"})
        client = self.make(
            [
                FakeResponse(200, {"devices": []}),   # ensure_device: no devices
                FakeResponse(204),                    # transfer to PC
                FakeResponse(200, {"device": {"id": "pc"}}),  # transfer verified
                FakeResponse(204),                    # play
            ],
            launcher=launcher,
            auto_transfer=True,
        )
        client.play("spotify:track:1")
        self.assertEqual(launcher.ensure_calls, 1)
        self.assertEqual(client.transport.session.calls[1][0], "PUT")
        self.assertEqual(client.transport.session.calls[1][2]["json"], {"device_ids": ["pc"], "play": False})
        self.assertEqual(client.transport.session.calls[3][0], "PUT")
        self.assertTrue(client.transport.session.calls[3][1].endswith("/me/player/play"))

    def test_play_does_not_launch_when_disabled(self):
        launcher = FakeLauncher(device={"id": "pc"})
        client = self.make(
            [
                FakeResponse(200, {"devices": []}),
                FakeResponse(204),
            ],
            launcher=launcher,
            auto_transfer=True,
            auto_launch_spotify=False,
        )
        client.play("spotify:track:1")
        self.assertEqual(launcher.ensure_calls, 0)
        self.assertEqual(len(client.transport.session.calls), 2)

    def test_playlist_play_starts_spotify(self):
        launcher = FakeLauncher(device={"id": "pc", "name": "PC", "type": "Computer"})
        client = self.make(
            [
                FakeResponse(200, {"devices": []}),
                FakeResponse(204),
                FakeResponse(200, {"device": {"id": "pc"}}),
                FakeResponse(204),
            ],
            launcher=launcher,
            auto_transfer=True,
        )
        client.play("spotify:playlist:pid", offset=2)
        self.assertEqual(launcher.ensure_calls, 1)
        body = client.transport.session.calls[3][2]["json"]
        self.assertEqual(body["context_uri"], "spotify:playlist:pid")
        self.assertEqual(body["offset"], {"position": 2})

    def test_play_propagates_launch_error(self):
        launcher = FakeLauncher(error=Unavailable("Не удалось запустить Spotify."))
        client = self.make(
            [FakeResponse(200, {"devices": []})],
            launcher=launcher,
            auto_transfer=True,
        )
        with self.assertRaises(Unavailable):
            client.play("spotify:track:1")
        self.assertEqual(len(client.transport.session.calls), 1)

    def test_launch_spotify_reports_result(self):
        client = self.make([])
        result = client.launch_spotify()
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["already_running"])
        self.assertEqual(result["kind"], "exe")

    # ── premium detection ──

    def test_premium_uses_product_when_present(self):
        client = self.make([])
        self.assertTrue(client.premium({"id": "u", "product": "premium"}))
        self.assertFalse(client.premium({"id": "u2", "product": "free"}))
        self.assertEqual(client.transport.session.calls, [])

    def test_premium_probes_volume_when_product_missing(self):
        client = self.make([
            FakeResponse(200, {"device": {"volume_percent": 42}}),
            FakeResponse(204),
        ])
        self.assertTrue(client.premium({"id": "u"}))
        method, url, kwargs = client.transport.session.calls[1]
        self.assertEqual(method, "PUT")
        self.assertTrue(url.endswith("/me/player/volume"))
        self.assertEqual(kwargs["params"], {"volume_percent": 42})

    def test_premium_result_is_cached(self):
        client = self.make([
            FakeResponse(200, {"device": {"volume_percent": 42}}),
            FakeResponse(204),
        ])
        self.assertTrue(client.premium({"id": "u"}))
        self.assertTrue(client.premium({"id": "u"}))
        self.assertEqual(len(client.transport.session.calls), 2)

    def test_premium_false_when_probe_is_refused(self):
        client = self.make([
            FakeResponse(200, {"device": {"volume_percent": 42}}),
            FakeResponse(403, {"error": {"reason": "PREMIUM_REQUIRED"}}),
        ])
        self.assertFalse(client.premium({"id": "u"}))

    def test_premium_unknown_without_active_device(self):
        client = self.make([FakeResponse(200, {})])
        self.assertIsNone(client.premium({"id": "u"}))

    def test_premium_unknown_on_probe_error(self):
        client = self.make([
            FakeResponse(200, {"device": {"volume_percent": 42}}),
            FakeResponse(400, {"error": {"message": "bad"}}),
        ])
        self.assertIsNone(client.premium({"id": "u"}))


if __name__ == "__main__":
    unittest.main()
