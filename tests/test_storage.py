import json
import os
import shutil
import tempfile
import unittest

from spotify_control import storage


@unittest.skipUnless(os.name == "nt", "DPAPI is Windows-only")
class StorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.path = os.path.join(self.directory, "tokens.bin")
        self.store = storage.TokenStore(self.path)

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_roundtrip(self):
        payload = {"v": 1, "refresh_token": "secret", "scopes": ["a"]}
        self.store.save(payload)
        self.assertTrue(self.store.exists())
        self.assertEqual(self.store.load(), payload)

    def test_file_is_encrypted(self):
        self.store.save({"refresh_token": "very-secret-token"})
        with open(self.path, "rb") as handle:
            raw = handle.read()
        self.assertNotIn(b"very-secret-token", raw)
        with self.assertRaises(ValueError):
            json.loads(raw.decode("utf-8"))

    def test_clear_removes_file(self):
        self.store.save({"refresh_token": "x"})
        self.store.clear()
        self.assertFalse(self.store.exists())
        self.assertIsNone(self.store.load())

    def test_corrupt_blob_is_dropped(self):
        with open(self.path, "wb") as handle:
            handle.write(b"not a dpapi blob")
        self.assertIsNone(self.store.load())
        self.assertFalse(os.path.exists(self.path))

    def test_tampered_blob_is_dropped(self):
        self.store.save({"refresh_token": "x"})
        with open(self.path, "rb") as handle:
            raw = bytearray(handle.read())
        raw[-1] ^= 0xFF
        with open(self.path, "wb") as handle:
            handle.write(raw)
        self.assertIsNone(self.store.load())


if __name__ == "__main__":
    unittest.main()
