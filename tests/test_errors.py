import unittest

from astra_plugin_sdk import (
    BadArguments,
    NotFound,
    RateLimited,
    Unauthorized,
    Unavailable,
)

from spotify_control.errors import from_response, is_no_active_device


class ErrorMappingTests(unittest.TestCase):
    def test_unauthorized(self):
        self.assertIsInstance(from_response(401, None), Unauthorized)

    def test_premium(self):
        error = from_response(403, {"error": {"reason": "PREMIUM_REQUIRED"}})
        self.assertIsInstance(error, BadArguments)
        self.assertIn("Premium", str(error))

    def test_no_active_device(self):
        payload = {"error": {"message": "Player command failed: No active device found"}}
        error = from_response(403, payload)
        self.assertIn("Spotify не запущен", str(error))
        self.assertTrue(is_no_active_device(error))

    def test_no_active_device_by_reason(self):
        payload = {"error": {"reason": "NO_ACTIVE_DEVICE", "message": "Player command failed"}}
        error = from_response(403, payload)
        self.assertTrue(is_no_active_device(error))
        self.assertEqual(getattr(error, "spotify_reason", ""), "NO_ACTIVE_DEVICE")

    def test_no_active_device_on_404(self):
        payload = {"error": {"reason": "NO_ACTIVE_DEVICE", "message": "Player command failed"}}
        error = from_response(404, payload)
        self.assertIsInstance(error, BadArguments)
        self.assertTrue(is_no_active_device(error))

    def test_generic_403_is_russian(self):
        error = from_response(403, {"error": {"message": "Something went wrong"}})
        self.assertNotIn("Something", str(error))
        self.assertIn("Spotify отказал", str(error))

    def test_not_found(self):
        self.assertIsInstance(from_response(404, None), NotFound)

    def test_rate_limited(self):
        error = from_response(429, None, retry_after=3.5)
        self.assertIsInstance(error, RateLimited)
        self.assertEqual(error.retry_after, 3.5)

    def test_server_error(self):
        self.assertIsInstance(from_response(503, None), Unavailable)

    def test_other_error(self):
        error = from_response(400, {"error": {"message": "bad"}})
        self.assertIsInstance(error, BadArguments)


if __name__ == "__main__":
    unittest.main()
