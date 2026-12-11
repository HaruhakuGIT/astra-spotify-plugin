import unittest

from astra_plugin_sdk import NotConfigured

from spotify_control.settings import DEFAULT_REDIRECT_URI, Settings


class SettingsTests(unittest.TestCase):
    def test_defaults(self):
        settings = Settings({})
        self.assertEqual(settings.redirect_uri, DEFAULT_REDIRECT_URI)
        self.assertEqual(settings.device_name, "")
        self.assertEqual(settings.search_limit, 10)
        self.assertTrue(settings.auto_transfer)
        self.assertIsNone(settings.volume)
        self.assertEqual(settings.repeat, "")

    def test_client_id_is_required(self):
        with self.assertRaises(NotConfigured):
            _ = Settings({}).client_id
        with self.assertRaises(NotConfigured):
            _ = Settings({"client_id": "   "}).client_id

    def test_client_id_is_trimmed(self):
        self.assertEqual(Settings({"client_id": "  abc "}).client_id, "abc")

    def test_integer_is_clamped_and_typed(self):
        self.assertEqual(Settings({"search_limit": "999"}).search_limit, 50)
        self.assertEqual(Settings({"search_limit": "0"}).search_limit, 1)
        self.assertEqual(Settings({"search_limit": "oops"}).search_limit, 10)
        self.assertEqual(Settings({"search_limit": 7}).search_limit, 7)

    def test_flags(self):
        self.assertFalse(Settings({"default_shuffle": "false"}).shuffle)
        self.assertTrue(Settings({"default_shuffle": "yes"}).shuffle)
        self.assertFalse(Settings({"auto_transfer": 0}).auto_transfer)

    def test_volume(self):
        self.assertEqual(Settings({"default_volume": "55"}).volume, 55)
        self.assertEqual(Settings({"default_volume": 150}).volume, 100)
        self.assertIsNone(Settings({"default_volume": "bad"}).volume)

    def test_repeat_whitelist(self):
        self.assertEqual(Settings({"default_repeat": "TRACK"}).repeat, "track")
        self.assertEqual(Settings({"default_repeat": "context"}).repeat, "context")
        self.assertEqual(Settings({"default_repeat": "off"}).repeat, "off")
        self.assertEqual(Settings({"default_repeat": "loop"}).repeat, "")

    def test_market_is_upper(self):
        self.assertEqual(Settings({"market": "ru"}).market, "RU")

    def test_launch_defaults(self):
        settings = Settings({})
        self.assertTrue(settings.auto_launch_spotify)
        self.assertEqual(settings.spotify_path, "")
        self.assertEqual(settings.launch_timeout, 60)

    def test_launch_settings_are_typed(self):
        self.assertFalse(Settings({"auto_launch_spotify": "no"}).auto_launch_spotify)
        self.assertTrue(Settings({"auto_launch_spotify": "yes"}).auto_launch_spotify)
        self.assertEqual(Settings({"spotify_path": "  C:\\Spotify  "}).spotify_path, "C:\\Spotify")
        self.assertEqual(Settings({"launch_timeout_secs": 999}).launch_timeout, 90)
        self.assertEqual(Settings({"launch_timeout_secs": 1}).launch_timeout, 5)
        self.assertEqual(Settings({"launch_timeout_secs": "bad"}).launch_timeout, 60)


if __name__ == "__main__":
    unittest.main()
