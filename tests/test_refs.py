import unittest

from astra_plugin_sdk import BadArguments

from spotify_control import refs


class RefTests(unittest.TestCase):
    def test_accepted_shapes(self):
        cases = {
            "https://open.spotify.com/track/abc?si=x": "spotify:track:abc",
            "https://open.spotify.com/intl-ru/album/AL1?si=x": "spotify:album:AL1",
            "open.spotify.com/artist/AR": "spotify:artist:AR",
            "https://open.spotify.com/user/me/playlist/PL": "spotify:playlist:PL",
            "spotify:user:me:playlist:PL": "spotify:playlist:PL",
            "spotify:episode:E1": "spotify:episode:E1",
            "spotify:local:Artist:Album:Song:120": "spotify:local:Artist:Album:Song:120",
            "  abc ": "spotify:track:abc",
        }
        for value, uri in cases.items():
            with self.subTest(value):
                self.assertEqual(refs.parse(value).uri, uri)

    def test_rejected_shapes(self):
        for value in ("", "Daft Punk", "https://evil.example/open.spotify.com/track/abc",
                      "https://open.spotify.com/", "spotify:", "spotify:track:", "spotify:wave:1"):
            with self.subTest(value), self.assertRaises(BadArguments):
                refs.parse(value)

    def test_playlist_id(self):
        self.assertEqual(refs.playlist_id("https://open.spotify.com/playlist/PL?si=x"), "PL")
        self.assertEqual(refs.playlist_id("PL"), "PL")
        with self.assertRaises(BadArguments):
            refs.playlist_id("https://open.spotify.com/album/AL")

    def test_item_uri_refuses_contexts(self):
        self.assertEqual(refs.item_uri("https://open.spotify.com/track/abc"), "spotify:track:abc")
        with self.assertRaises(BadArguments):
            refs.item_uri("spotify:album:AL")


if __name__ == "__main__":
    unittest.main()
