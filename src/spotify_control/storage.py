"""Spotify tokens in Windows Credential Manager.

Windows encrypts the entry for the current user, keeps it on this computer and
leaves nothing on disk for the plugin to look after.  Versions up to 0.3.1
kept an encrypted file instead; :mod:`legacy_storage` reads it, and the first
load moves it here, so nobody has to sign in again.
"""

from __future__ import annotations

import ctypes
import json
import logging
import sys
import threading
from ctypes import wintypes

from .legacy_storage import LegacyTokenFile, StorageBusy

__all__ = ["CredentialVault", "StorageBusy", "TokenStore"]

TARGET = "astra-music-control/spotify"

_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2  # stays on this computer, does not roam
_ERROR_NOT_FOUND = 1168
#: CRED_MAX_CREDENTIAL_BLOB_SIZE
MAX_BYTES = 5 * 512

log = logging.getLogger(__name__)


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


if sys.platform == "win32":
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _advapi32.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
    _advapi32.CredWriteW.restype = wintypes.BOOL
    _advapi32.CredReadW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_Credential)),
    ]
    _advapi32.CredReadW.restype = wintypes.BOOL
    _advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    _advapi32.CredDeleteW.restype = wintypes.BOOL
    _advapi32.CredFree.argtypes = [ctypes.c_void_p]
    _advapi32.CredFree.restype = None
else:
    _advapi32 = None


class CredentialVault:
    """One generic credential: bytes in, bytes out."""

    def __init__(self, target: str = TARGET) -> None:
        self.target = target

    def read(self) -> bytes | None:
        """The stored bytes, ``None`` when there are none."""
        found = ctypes.POINTER(_Credential)()
        if not self._api().CredReadW(self.target, _CRED_TYPE_GENERIC, 0, ctypes.byref(found)):
            code = ctypes.get_last_error()
            if code == _ERROR_NOT_FOUND:
                return None
            raise StorageBusy(code, "CredReadW failed")
        try:
            entry = found.contents
            return ctypes.string_at(entry.CredentialBlob, entry.CredentialBlobSize)
        finally:
            _advapi32.CredFree(found)

    def write(self, data: bytes) -> None:
        buffer = ctypes.create_string_buffer(data, len(data))
        entry = _Credential(
            Type=_CRED_TYPE_GENERIC,
            TargetName=self.target,
            Comment="Music Control for Astra: Spotify sign-in",
            CredentialBlobSize=len(data),
            CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)),
            Persist=_CRED_PERSIST_LOCAL_MACHINE,
            UserName="spotify",
        )
        if not self._api().CredWriteW(ctypes.byref(entry), 0):
            raise OSError(ctypes.get_last_error(), "CredWriteW failed")

    def delete(self) -> None:
        if not self._api().CredDeleteW(self.target, _CRED_TYPE_GENERIC, 0):
            code = ctypes.get_last_error()
            if code != _ERROR_NOT_FOUND:
                raise OSError(code, "CredDeleteW failed")

    @staticmethod
    def _api():
        if _advapi32 is None:
            raise OSError("Windows Credential Manager is only available on Windows")
        return _advapi32


def _encode(data: dict) -> bytes:
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_BYTES:
        # Windows caps an entry. The access token lives for an hour and is
        # bought again with the refresh token, so it is the part to leave out.
        slim = {**data, "access_token": "", "expires_at": 0}
        raw = json.dumps(slim, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return raw


def _decode(raw: bytes) -> dict | None:
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _expires(data: dict) -> float:
    try:
        return float(data.get("expires_at") or 0)
    except (TypeError, ValueError):
        return 0.0


class TokenStore:
    """The saved sign-in, wherever an earlier version left it."""

    def __init__(self, vault: CredentialVault | None = None, legacy: LegacyTokenFile | None = None) -> None:
        self._vault = vault or CredentialVault()
        self._legacy = legacy or LegacyTokenFile()
        self._lock = threading.RLock()

    def load(self) -> dict | None:
        with self._lock:
            raw = self._vault.read()
            data = _decode(raw) if raw else None
            if raw and data is None:
                self._vault.delete()
            return self._migrate(data) if self._legacy.exists() else data

    def save(self, data: dict) -> None:
        with self._lock:
            self._vault.write(_encode(data))
            self._drop_legacy()

    def clear(self) -> None:
        """Erase both copies: a file left behind would sign the user back in."""
        with self._lock:
            try:
                self._legacy.delete()
            finally:
                self._vault.delete()

    # ── migration ──

    def _migrate(self, current: dict | None) -> dict | None:
        """Move the old file here.

        The file goes only after the new entry has been read back.  Any
        failure leaves it in place, and the next load tries again.
        """
        try:
            old = self._legacy.load()
        except StorageBusy:
            if current is None:
                raise
            return current
        if old is None:
            return current
        # Both exist after an interrupted migration, or when an older version
        # was used in between: Spotify rotates tokens, so the newer one counts.
        if current is not None and _expires(current) >= _expires(old):
            self._drop_legacy()
            return current
        try:
            raw = _encode(old)
            self._vault.write(raw)
            if self._vault.read() != raw:
                raise OSError("the entry did not read back")
        except OSError as exc:
            log.warning("could not move the Spotify sign-in to Credential Manager, keeping the file: %s", exc)
            return old
        self._drop_legacy()
        log.info("moved the Spotify sign-in to Windows Credential Manager")
        return old

    def _drop_legacy(self) -> None:
        try:
            self._legacy.delete()
        except OSError as exc:
            log.warning("could not remove the old token file: %s", exc)
