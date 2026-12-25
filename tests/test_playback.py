"""Player behaviour of the client: what is sent to Spotify and when."""

import unittest
from unittest import mock

from astra_plugin_sdk import BadArguments, NotFound, Unavailable
from support import FakeResponse, make_client

from spotify_control import client as client_module
from spotify_control import devices as devices_module
from spotify_control.launcher import LaunchTarget, SpotifyLauncher

PLAY = "/me/player/play"
VOLUME = "/me/player/volume"


class PlayTests(unittest.TestCase):
    def body(self, uri, **kwargs):
        client = make_client()
        client.play(uri, **kwargs)
        return client.transport.session.sent("PUT", PLAY)[0][3]

    def test_body_follows_the_kind(self):
        self.assertEqual(self.body("https://open.spotify.com/track/T?si=1"), {"uris": ["spotify:track:T"]})
        self.assertEqual(self.body("spotify:album:A"), {"context_uri": "spotify:album:A"})
        self.assertEqual(self.body("https://open.spotify.com/artist/R"), {"context_uri": "spotify:artist:R"})
        self.assertEqual(
            self.body("spotify:playlist:P", offset=4),
            {"context_uri": "spotify:playlist:P", "offset": {"position": 4}},
        )
        self.assertIsNone(self.body(""))

    def test_artist_has_no_offset(self):
        with self.assertRaises(BadArguments):
            self.body("spotify:artist:R", offset=1)

    def test_start_volume_only_for_new_playback(self):
        client = make_client(default_volume=30)
        client.play()
        self.assertEqual(client.transport.session.sent("PUT", VOLUME), [])
        client.play("spotify:track:T")
        self.assertEqual(client.transport.session.sent("PUT", VOLUME)[0][2], {"volume_percent": 30})

    def test_pause_of_silence_is_fine(self):
        refused = FakeResponse(403, {"error": {"message": "Restriction violated"}})
        client = make_client({("PUT", "/me/player/pause"): refused, ("GET", "/me/player"): {"is_playing": False}})
        client.pause()
        client = make_client({("PUT", "/me/player/pause"): refused, ("GET", "/me/player"): {"is_playing": True}})
        with self.assertRaises(BadArguments):
            client.pause()

    def test_change_volume_is_clamped(self):
        client = make_client({("GET", "/me/player"): {"device": {"volume_percent": 95}}})
        self.assertEqual(client.change_volume(10), 100)
        self.assertEqual(client.change_volume(-20), 75)


class StaleDeviceTests(unittest.TestCase):
    """Spotify is closed but still listed, and takes 40 s to start."""

    def setUp(self):
        self.now = 0.0
        self.launched = []
        self.active = False
        self.listed = True
        self.others = []
        for module in (client_module, devices_module):
            for name, fake in (("monotonic", lambda: self.now), ("sleep", self.sleep)):
                patcher = mock.patch.object(module.time, name, fake)
                patcher.start()
                self.addCleanup(patcher.stop)
        self.client = make_client(launcher=self.new_launcher())
        self.client.transport.request = self.spotify
        self.requests = 0

    def new_launcher(self):
        launcher = SpotifyLauncher(
            platform="win32", clock=lambda: self.now, sleep=self.sleep,
            run=lambda *a, **k: mock.Mock(stdout="Spotify.exe" if self.launched else ""),
            popen=lambda *a, **k: self.launched.append(self.now),
        )
        launcher.find_target = lambda *_: LaunchTarget("exe", "C:\\x\\Spotify.exe", "x")
        return launcher

    def sleep(self, seconds):
        self.now += seconds

    def spotify(self, method, path, params=None, body=None, **_):
        self.now += 0.2
        self.requests += 1
        ready = bool(self.launched) and self.now - self.launched[0] >= 40
        if path == "/me/player/devices":
            pc = {"id": "pc", "name": "PC", "type": "Computer", "is_active": self.active}
            return {"devices": [*self.others, *([pc] if self.listed or ready else [])]}
        if path == "/me/player" and method == "PUT":
            self.active = self.active or ready
        if path == "/me/player" and method == "GET":
            return {"device": {"id": "pc"}} if self.active else None
        if path == PLAY:
            self.assertTrue(self.active, "play was sent to a device that is not there")
        return None

    def test_play_waits_for_the_real_client(self):
        self.client.play("spotify:track:T")
        self.assertEqual(len(self.launched), 1)
        self.assertGreaterEqual(self.now, 40)
        self.assertLess(self.now, 60)
        self.assertLess(self.requests, 100)

    def test_launch_answers_only_when_spotify_can_play(self):
        """Answering at once made the assistant see no device and give up."""
        for listed in (True, False):  # a stale entry, or none until it starts
            with self.subTest(listed=listed):
                self.now, self.active, self.listed = 0.0, False, listed
                self.launched.clear()
                self.client = make_client(launcher=self.new_launcher())
                self.client.transport.request = self.spotify
                result = self.client.launch_spotify()
                self.assertFalse(result["already_running"])
                self.assertEqual(result["device"], "PC")
                self.assertTrue(self.active)
                self.assertGreaterEqual(self.now, 40)
                self.assertLess(self.now, 60)
                self.client.play()  # and the next step works at once
                self.assertEqual(len(self.launched), 1)

    def test_launch_leaves_a_playing_phone_alone(self):
        self.listed = False
        self.others = [{"id": "phone", "name": "Phone", "type": "Smartphone", "is_active": True}]
        self.assertEqual(self.client.launch_spotify()["device"], "PC")
        self.assertFalse(self.active)

    def test_launch_says_so_when_spotify_never_appears(self):
        self.listed = False
        self.client.devices._local = lambda devices: None
        with self.assertRaises(Unavailable):
            self.client.launch_spotify()


class ResolveTests(unittest.TestCase):
    MINE = {("GET", "/me/playlists"): {"items": [
        None, {"name": "Бег 2025", "uri": "spotify:playlist:old"}, {"name": "Бег", "uri": "spotify:playlist:run"},
    ]}}

    def test_own_playlist_wins_and_exact_name_beats_partial(self):
        client = make_client(self.MINE)
        self.assertEqual(client.resolve("бег", "playlist")["uri"], "spotify:playlist:run")
        self.assertEqual(client.transport.session.sent("GET", "/search"), [])

    def test_unknown_playlist_goes_to_the_catalogue(self):
        found = {"playlists": {"items": [None, {"name": "Jazz", "uri": "spotify:playlist:jazz"}]}}
        client = make_client({**self.MINE, ("GET", "/search"): found})
        self.assertEqual(client.resolve("jazz", "playlist")["uri"], "spotify:playlist:jazz")

    def test_nothing_found(self):
        client = make_client({("GET", "/search"): {"tracks": {"items": []}}})
        with self.assertRaises(NotFound):
            client.resolve("qwerty")

    def test_search_never_asks_for_more_than_ten(self):
        client = make_client({("GET", "/search"): {}})
        client.search("x", "track", 50)
        self.assertEqual(client.transport.session.sent("GET", "/search")[0][2]["limit"], 10)


if __name__ == "__main__":
    unittest.main()
