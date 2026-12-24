"""The ``music_provider`` capability: reports and answers to Astra's player."""

import asyncio
import unittest
from unittest import mock

import requests
from support import FakeResponse, plugin

from spotify_control import devices

TRACK = {
    "uri": "spotify:track:T", "name": "Song", "artists": [{"name": "Band"}], "duration_ms": 200_000, "type": "track",
    "album": {"name": "Album", "images": [{"url": "https://i.scdn.co/image/x"}]},
    "external_urls": {"spotify": "https://open.spotify.com/track/T"},
}
STATE = {
    "is_playing": True, "item": TRACK, "progress_ms": 42_000, "shuffle_state": True, "repeat_state": "context",
    "device": {"id": "pc", "name": "MY-PC", "type": "Computer", "volume_percent": 60, "supports_volume": True},
}
PLAYER = ("GET", "/me/player")
LIKED = ("GET", "/me/library/contains")


class MusicTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(devices.socket, "gethostname", return_value="MY-PC")
        patcher.start()
        self.addCleanup(patcher.stop)

    def report(self, harness):
        return harness.run(harness.plugin.report()), harness.music_snapshot()

    def test_reports_what_plays(self):
        with plugin({PLAYER: STATE, LIKED: [[True]]}) as (harness, _):
            pause, snapshot = self.report(harness)
            session = snapshot.sessions[0]
            self.assertEqual((session.title, session.artist, session.status), ("Song", "Band", "playing"))
            self.assertEqual((session.position_seconds, session.duration_seconds), (42, 200))
            self.assertEqual((session.repeat, session.volume_percent), ("context", 60))
            self.assertTrue(session.this_device and session.shuffle)
            self.assertIn("volume", session.controls)
            self.assertEqual(snapshot.services[0].status, "ready")
            self.assertLess(pause, 10)

    def test_phone_is_a_remote_session(self):
        state = {**STATE, "device": {"id": "p", "name": "Phone", "type": "Smartphone"}}
        with plugin({PLAYER: state}) as (harness, _):
            session = self.report(harness)[1].sessions[0]
            self.assertFalse(session.this_device)
            self.assertNotIn("volume", session.controls)

    def test_signed_out_makes_no_requests(self):
        with plugin(signed_in=False) as (harness, spotify):
            snapshot = self.report(harness)[1]
            self.assertEqual(snapshot.services[0].status, "signed_out")
            self.assertEqual(spotify.calls, [])

    def test_switched_off_in_settings(self):
        with plugin({PLAYER: STATE}, report_playback=False) as (harness, spotify):
            snapshot = self.report(harness)[1]
            self.assertEqual((snapshot.services[0].status, len(snapshot.sessions)), ("disabled", 0))
            self.assertEqual(spotify.calls, [])

    def test_one_lost_request_keeps_the_session(self):
        with plugin({PLAYER: STATE}) as (harness, spotify):
            self.report(harness)
            spotify.routes[PLAYER] = requests.ConnectionError()
            harness.plugin._failures = 0
            self.assertEqual(len(self.report(harness)[1].sessions), 1)
            for _ in range(3):
                snapshot = self.report(harness)[1]
            self.assertEqual((snapshot.services[0].status, len(snapshot.sessions)), ("error", 0))

    def test_controls(self):
        with plugin({PLAYER: STATE}) as (harness, spotify):
            self.report(harness)
            for action, value in (("seek", "12.5"), ("volume", "35"), ("shuffle", "off"), ("repeat", "track"), ("like", "")):
                self.assertEqual(harness.music_control("spotify", action, value).error_code, "")
            puts = {call[1]: call[2] for call in spotify.sent("PUT")}
            self.assertEqual(puts["/me/player/seek"], {"position_ms": 12500})
            self.assertEqual(puts["/me/player/volume"], {"volume_percent": 35})
            self.assertEqual(puts["/me/player/shuffle"], {"state": "false"})
            self.assertEqual(puts["/me/player/repeat"], {"state": "track"})
            self.assertEqual(puts["/me/library"], {"uris": "spotify:track:T"})

    def test_refusals_are_answers(self):
        premium = FakeResponse(403, {"error": {"reason": "PREMIUM_REQUIRED"}})
        with plugin({PLAYER: STATE, ("POST", "/me/player/next"): premium}) as (harness, _):
            self.report(harness)
            self.assertEqual(harness.music_control("spotify", "next").error_code, "premium_required")
            self.assertEqual(harness.music_control("spotify", "seek", "abc").error_code, "not_supported")
            self.assertEqual(harness.music_control("nobody", "next").error_code, "not_found")
            self.assertEqual(harness.music_play(item_ref="other-1").error_code, "not_found")
            self.assertEqual(harness.music_search("x", service_id="other").error_code, "not_found")

    def test_queue_search_and_play(self):
        routes = {
            PLAYER: STATE,
            ("GET", "/me/player/queue"): {"currently_playing": TRACK, "queue": [TRACK, None, TRACK]},
            ("GET", "/search"): {"tracks": {"items": [TRACK]}},
        }
        with plugin(routes) as (harness, spotify):
            self.report(harness)
            queue = harness.music_queue("spotify")
            self.assertEqual((len(queue.items), queue.current_index), (3, 0))
            found = harness.music_search("song").items[0]
            self.assertEqual((found.item_ref, found.artwork_url), ("spotify:track:T", "https://i.scdn.co/image/x"))
            played = harness.music_play(query="song")
            self.assertEqual((played.played.title, played.session_key), ("Song", "spotify"))
            self.assertEqual(spotify.sent("PUT", "/me/player/play")[0][3], {"uris": ["spotify:track:T"]})
            harness.music_play(item_ref="spotify:track:T", mode="next")
            self.assertEqual(spotify.sent("POST", "/me/player/queue")[0][2], {"uri": "spotify:track:T"})

    def test_watcher_follows_a_command(self):
        with plugin({PLAYER: STATE}) as (harness, spotify), mock.patch("spotify_control.music.SETTLE_SECS", 0):
            async def scenario():
                control = harness.plugin
                await control.on_shutdown()
                await control.on_start()
                await asyncio.sleep(0.2)
                before = len(spotify.sent(*PLAYER))
                control.playback_changed()
                await asyncio.sleep(0.2)
                await control.on_shutdown()
                return before, len(spotify.sent(*PLAYER))

            before, after = harness.run(scenario())
            self.assertGreaterEqual(before, 1)
            self.assertEqual(after, before + 1)


if __name__ == "__main__":
    unittest.main()
