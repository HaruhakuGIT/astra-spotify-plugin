"""Real Credential Manager and DPAPI, under a throwaway entry and folder."""

import ctypes
import json
import os
import tempfile
import unittest
import uuid
from unittest import mock

from astra_plugin_sdk import Unavailable

from spotify_control import legacy_storage, storage
from spotify_control.legacy_storage import LegacyTokenFile
from spotify_control.storage import CredentialVault, StorageBusy, TokenStore
from spotify_control.tokens import TokenManager

TOKENS = {"v": 1, "access_token": "a", "refresh_token": "секрет", "expires_at": 1000.0, "scopes": ["x"]}


def protect(data: bytes) -> bytes:
    """What versions up to 0.3.1 did before writing the file."""
    source, entropy, out = legacy_storage._blob(data), legacy_storage._blob(legacy_storage.ENTROPY), legacy_storage._DataBlob()
    if not ctypes.WinDLL("crypt32").CryptProtectData(
        ctypes.byref(source), None, ctypes.byref(entropy), None, None, 1, ctypes.byref(out)
    ):
        raise OSError("CryptProtectData failed")
    return ctypes.string_at(out.pbData, out.cbData)


@unittest.skipUnless(os.name == "nt", "Credential Manager is Windows-only")
class StorageCase(unittest.TestCase):
    def setUp(self):
        self.vault = CredentialVault(f"astra-music-control/test-{uuid.uuid4()}")
        self.addCleanup(self.vault.delete)
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = os.path.join(root.name, "astra-spotify-control", "tokens.bin")
        self.store = TokenStore(self.vault, LegacyTokenFile(self.path))

    def old_file(self, data=TOKENS):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "wb") as handle:
            handle.write(data if isinstance(data, bytes) else protect(json.dumps(data).encode("utf-8")))


class VaultTests(StorageCase):
    def test_roundtrip_and_clear(self):
        self.assertIsNone(self.store.load())
        self.store.save(TOKENS)
        self.assertEqual(self.store.load(), TOKENS)
        self.store.clear()
        self.assertIsNone(self.store.load())
        self.store.clear()  # nothing to erase is not an error

    def test_oversized_sign_in_keeps_the_refresh_token(self):
        self.store.save({**TOKENS, "access_token": "a" * 4000})
        saved = self.store.load()
        self.assertEqual((saved["access_token"], saved["refresh_token"]), ("", "секрет"))

    def test_garbage_entry_is_dropped(self):
        self.vault.write(b"\xff not json")
        self.assertIsNone(self.store.load())
        self.assertIsNone(self.vault.read())

    def test_unreadable_vault_is_not_a_sign_out(self):
        with mock.patch.object(self.vault, "read", side_effect=StorageBusy("no session")):
            with self.assertRaises(Unavailable):
                TokenManager(self.store).has_tokens()


class MigrationTests(StorageCase):
    def test_old_sign_in_moves_without_a_new_login(self):
        self.old_file()
        manager = TokenManager(self.store)
        self.assertTrue(manager.has_tokens())
        self.assertFalse(os.path.exists(os.path.dirname(self.path)))
        # A restarted plugin finds it in the new place.
        self.assertEqual(TokenStore(self.vault, LegacyTokenFile(self.path)).load(), TOKENS)

    def test_failed_write_keeps_the_file_and_the_sign_in(self):
        self.old_file()
        with mock.patch.object(self.vault, "write", side_effect=OSError("denied")), \
                self.assertLogs(storage.log, "WARNING"):
            self.assertEqual(self.store.load(), TOKENS)
        self.assertTrue(os.path.exists(self.path))
        self.assertEqual(self.store.load(), TOKENS)  # the next try succeeds
        self.assertFalse(os.path.exists(self.path))

    def test_entry_that_does_not_read_back_keeps_the_file(self):
        self.old_file()
        with mock.patch.object(self.vault, "read", return_value=None), self.assertLogs(storage.log, "WARNING"):
            self.assertEqual(self.store.load(), TOKENS)
        self.assertTrue(os.path.exists(self.path))

    def test_newer_of_two_copies_wins(self):
        for file_expires, expected in ((500.0, "vault"), (2000.0, "file")):
            with self.subTest(expected):
                self.store.save({**TOKENS, "refresh_token": "vault"})
                self.old_file({**TOKENS, "refresh_token": "file", "expires_at": file_expires})
                self.assertEqual(self.store.load()["refresh_token"], expected)
                self.assertFalse(os.path.exists(self.path))
                self.assertEqual(self.store.load()["refresh_token"], expected)

    def test_locked_file(self):
        self.old_file()
        with mock.patch("builtins.open", side_effect=PermissionError("locked")), \
                mock.patch.object(legacy_storage.time, "sleep"):
            with self.assertRaises(StorageBusy):
                self.store.load()
            self.vault.write(json.dumps(TOKENS).encode("utf-8"))
            self.assertEqual(self.store.load(), TOKENS)  # the new entry is enough

    def test_corrupt_file_is_dropped(self):
        self.old_file(b"not a dpapi blob")
        self.assertIsNone(self.store.load())
        self.assertFalse(os.path.exists(self.path))

    def test_sign_out_erases_both(self):
        self.vault.write(json.dumps(TOKENS).encode("utf-8"))
        self.old_file()
        TokenManager(self.store).clear()
        self.assertIsNone(self.store.load())

    def test_sign_out_reports_a_file_it_could_not_remove(self):
        self.old_file()
        with mock.patch.object(legacy_storage.os, "remove", side_effect=PermissionError("locked")):
            with self.assertRaises(Unavailable):
                TokenManager(self.store).clear()


if __name__ == "__main__":
    unittest.main()
