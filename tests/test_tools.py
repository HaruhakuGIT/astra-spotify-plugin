"""Tools as the assistant calls them, through the SDK harness."""

import tomllib
import unittest
from pathlib import Path
from unittest import mock

from support import plugin

from spotify_control import auth
from spotify_control.settings import Settings

ROOT = Path(__file__).resolve().parent.parent
TRACK = {"uri": "spotify:track:T", "name": "Песня", "artists": [{"name": "Группа"}], "album": {"name": "Альбом"}}


class ToolTests(unittest.TestCase):
    def test_choices_are_declared(self):
        with plugin() as (harness, _):
            self.assertEqual(
                harness.schema("play")["properties"]["type"]["enum"], ["track", "album", "artist", "playlist"]
            )
            self.assertEqual(harness.schema("set_play_mode")["properties"]["repeat"]["enum"], ["off", "track", "context"])

    def test_play_by_name_is_one_call(self):
        with plugin({("GET", "/search"): {"tracks": {"items": [TRACK]}}}) as (harness, spotify):
            result = harness.call_tool("play", query="песня")
            self.assertTrue(result.success, result.error)
            self.assertEqual(result.json["playing"]["name"], "Песня")
            self.assertIn("Песня", result.result)  # not \uXXXX
            self.assertEqual(spotify.sent("PUT", "/me/player/play")[0][3], {"uris": ["spotify:track:T"]})

    def test_play_without_arguments_resumes(self):
        with plugin() as (harness, spotify):
            self.assertTrue(harness.call_tool("play").success)
            self.assertIsNone(spotify.sent("PUT", "/me/player/play")[0][3])

    def test_string_false_keeps_a_playlist_private(self):
        with plugin() as (harness, spotify):
            harness.call_tool("playlist_create", name="x", public="false")
            self.assertIs(spotify.sent("POST", "/me/playlists")[0][3]["public"], False)
            self.assertEqual(harness.call_tool("playlist_create", name="x", public="maybe").code, "BAD_ARGUMENTS")

    def test_an_idle_device_list_points_at_play(self):
        idle = {("GET", "/me/player/devices"): {"devices": []}}
        with plugin(idle) as (harness, _):
            self.assertIn("play", harness.call_tool("list_devices").json["note"])
            self.assertIn("play", harness.call_tool("spotify_status").json["note"])
        with plugin() as (harness, _):  # something is active
            self.assertNotIn("note", harness.call_tool("list_devices").json)
        with plugin(idle, auto_launch_spotify=False) as (harness, _):  # play would not open it
            self.assertNotIn("note", harness.call_tool("list_devices").json)

    def test_seek_to_the_start(self):
        with plugin() as (harness, spotify):
            self.assertTrue(harness.call_tool("seek", position_ms=0).success)
            self.assertEqual(spotify.sent("PUT", "/me/player/seek")[0][2], {"position_ms": 0})
            self.assertEqual(harness.call_tool("seek").code, "BAD_ARGUMENTS")

    def test_volume_takes_exactly_one_argument(self):
        with plugin({("GET", "/me/player"): {"device": {"volume_percent": 40}}}) as (harness, _):
            self.assertEqual(harness.call_tool("set_volume", change=-10).json["volume_percent"], 30)
            self.assertEqual(harness.call_tool("set_volume", percent=0).json["volume_percent"], 0)
            self.assertFalse(harness.call_tool("set_volume").success)
            self.assertFalse(harness.call_tool("set_volume", percent=1, change=1).success)

    def test_current_track_goes_to_the_default_playlist(self):
        link = "https://open.spotify.com/playlist/PL?si=1"
        with plugin({("GET", "/me/player"): {"item": TRACK}}, default_playlist_id=link) as (harness, spotify):
            result = harness.call_tool("playlist_add_tracks")
            self.assertEqual(result.json["playlist_id"], "PL")
            self.assertEqual(spotify.sent("POST", "/playlists/PL/items")[0][3], {"uris": ["spotify:track:T"]})

    def test_missing_playlist_points_at_the_setting(self):
        with plugin() as (harness, _):
            self.assertEqual(harness.call_tool("playlist_add_tracks").config_field, "default_playlist_id")

    def test_like_and_unlike(self):
        with plugin() as (harness, spotify):
            harness.call_tool("like_track", uri="T")
            harness.call_tool("like_track", uri="T", liked="false")
            self.assertEqual([call[0] for call in spotify.calls if call[1] == "/me/library"], ["PUT", "DELETE"])

    def test_library_sections(self):
        with plugin({("GET", "/me/albums"): {"items": [{"album": {"name": "A"}}, None]}}) as (harness, _):
            self.assertEqual(harness.call_tool("list_library", kind="albums").json["count"], 1)
            self.assertFalse(harness.call_tool("list_library", kind="shows").success)

    def test_busy_port_offers_manual_sign_in(self):
        with plugin() as (harness, _), \
                mock.patch.object(auth, "run_loopback", side_effect=auth.PortBusy("порт 8888 занят")), \
                mock.patch("spotify_control.tools.service.webbrowser.open") as browser:
            result = harness.call_tool("spotify_login").json
            self.assertEqual(result["status"], "manual")
            self.assertIn("8888", result["message"])
            browser.assert_called_once_with(result["url"])

    def test_manual_sign_in_saves_tokens(self):
        with plugin() as (harness, _), \
                mock.patch.object(auth, "run_loopback", side_effect=TimeoutError), \
                mock.patch.object(auth, "exchange_code", return_value={"access_token": "a", "refresh_token": "r"}), \
                mock.patch("spotify_control.tools.service.get_token_manager") as manager:
            url = harness.call_tool("spotify_login").json["url"]
            state = url.split("state=")[1].split("&")[0]
            wrong = harness.call_tool("spotify_login", redirect_url="http://127.0.0.1:8888/callback?code=c&state=no")
            self.assertFalse(wrong.success)
            done = harness.call_tool("spotify_login", redirect_url=f"http://127.0.0.1:8888/callback?code=c&state={state}")
            self.assertTrue(done.json["logged_in"], done.error)
            self.assertEqual(manager().save.call_args.args[0]["refresh_token"], "r")


class ManifestTests(unittest.TestCase):
    def test_call_budget_covers_the_longest_sign_in(self):
        manifest = tomllib.loads((ROOT / "plugin.toml").read_text(encoding="utf-8"))
        longest = Settings({"login_timeout_secs": 10_000}).login_timeout
        self.assertGreater(manifest["plugin"]["call_timeout_secs"], longest + 15)  # + the code exchange


if __name__ == "__main__":
    unittest.main()
