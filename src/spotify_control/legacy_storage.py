"""The DPAPI-encrypted token file of versions up to 0.3.1: read it, remove it.

Nothing writes this file any more.  The module can go once nobody upgrades
from those versions; such a user would then only have to sign in again.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import wintypes

ENTROPY = b"astra-spotify-control/v1"
TOKEN_FILE = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "astra-spotify-control", "tokens.bin"
)

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_READ_ATTEMPTS = 4
_READ_PAUSE_SECS = 0.1


class StorageBusy(OSError):
    """The sign-in is saved but cannot be read right now."""


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


if sys.platform == "win32":
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
else:
    _crypt32 = _kernel32 = None


def _blob(data: bytes) -> _DataBlob:
    # The cast pointer keeps the buffer alive for as long as the blob lives.
    buffer = ctypes.create_string_buffer(data, len(data) or 1)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))


def unprotect(blob: bytes) -> bytes:
    """Decrypt what the old versions wrote for this Windows user."""
    if _crypt32 is None:
        raise OSError("DPAPI is only available on Windows")
    source, entropy, out = _blob(blob), _blob(ENTROPY), _DataBlob()
    if not _crypt32.CryptUnprotectData(
        ctypes.byref(source), None, ctypes.byref(entropy), None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out),
    ):
        raise OSError(ctypes.get_last_error(), "CryptUnprotectData failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _kernel32.LocalFree(out.pbData)


class LegacyTokenFile:
    def __init__(self, path: str = TOKEN_FILE) -> None:
        self.path = path

    def exists(self) -> bool:
        return os.path.exists(self.path)

    def load(self) -> dict | None:
        """The saved tokens; a file that does not decrypt is removed."""
        raw = self._read()
        if raw is None:
            return None
        try:
            data = json.loads(unprotect(raw).decode("utf-8"))
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict):
            return data
        try:
            self.delete()
        except OSError:
            pass  # it holds nothing usable, so leaving it is harmless
        return None

    def _read(self) -> bytes | None:
        """The file's bytes; an antivirus or backup may hold it for a moment."""
        for attempt in range(_READ_ATTEMPTS):
            if attempt:
                time.sleep(_READ_PAUSE_SECS)
            try:
                with open(self.path, "rb") as handle:
                    return handle.read()
            except FileNotFoundError:
                return None
            except OSError as exc:
                error = exc
        raise StorageBusy(f"token file is not readable: {error}") from error

    def delete(self) -> None:
        """Overwrite and remove the file, then its folder if nothing else is there."""
        if not self.exists():
            return
        try:
            with open(self.path, "r+b") as handle:
                handle.write(b"\x00" * os.path.getsize(self.path))
                handle.flush()
                os.fsync(handle.fileno())
        except OSError:
            pass
        os.remove(self.path)
        try:
            os.rmdir(os.path.dirname(self.path))
        except OSError:
            pass
