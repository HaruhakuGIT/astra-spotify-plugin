import unittest

from astra_plugin_sdk import BadArguments

from spotify_control import models


class ModelsTests(unittest.TestCase):
    def test_track(self):
        value = models.track({
            "uri": "spotify:track:1",
            "name": "Song",
            "artists": [{"name": "A"}, {"name": "B"}],
            "album": {"name": "Album"},
            "duration_ms": 1234,
            "type": "track",
        })
        self.assertEqual(value["artists"], "A, B")
        self.assertEqual(value["album"], "Album")
        self.assertEqual(value["duration_ms"], 1234)

    def test_episode_falls_back_to_show(self):
        value = models.track({
            "uri": "spotify:episode:1",
            "name": "Episode",
            "type": "episode",
            "show": {"name": "Show", "publisher": "Pub"},
            "duration_ms": 10,
        })
        self.assertEqual(value["artists"], "Show")
        self.assertEqual(value["album"], "Pub")
        self.assertEqual(value["type"], "episode")

    def test_device(self):
        value = models.device({
            "id": "dev",
            "name": "PC",
            "type": "Computer",
            "is_active": True,
            "is_restricted": True,
            "supports_volume": False,
        })
        self.assertTrue(value["active"])
        self.assertTrue(value["restricted"])
        self.assertFalse(value["supports_volume"])

    def test_parse_position(self):
        self.assertEqual(models.parse_position(1500, ""), 1500)
        self.assertEqual(models.parse_position(0, "1:30"), 90_000)
        self.assertEqual(models.parse_position(0, "1:02:03"), 3_723_000)
        self.assertEqual(models.parse_position("2500", ""), 2500)

    def test_parse_position_rejects_garbage(self):
        with self.assertRaises(BadArguments):
            models.parse_position(0, "abc")
        with self.assertRaises(BadArguments):
            models.parse_position(None, "")

    def test_uri_helpers(self):
        self.assertEqual(models.to_uri("abc"), "spotify:track:abc")
        self.assertEqual(models.to_uri("spotify:album:abc"), "spotify:album:abc")
        self.assertEqual(models.playlist_uri("abc"), "spotify:playlist:abc")
        self.assertEqual(models.item_id("spotify:track:abc"), "abc")

    def test_search_results(self):
        payload = {"tracks": {"items": [
            {"uri": "spotify:track:1", "name": "A", "artists": [], "album": {}, "duration_ms": 1}
        ]}}
        result = models.search_results(payload, "track")
        self.assertEqual(result[0]["type"], "track")
        self.assertEqual(result[0]["name"], "A")


if __name__ == "__main__":
    unittest.main()
