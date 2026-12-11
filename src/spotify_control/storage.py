"""DPAPI-encrypted token storage with restricted ACLs.

A token file in plain JSON is account access for anyone who gets the file.
DPAPI ties the key to the Windows account and adds plugin entropy, so the blob
does not open on another machine, under another user, or from another
application of the same user without our salt. Malware running as the same
user is out of scope for any local store.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
from ctypes import wintypes

ENTROPY = b"astra-spotify-control/v1"
APP_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
    "astra-spotify-control",
)
TOKEN_FILE = os.path.join(APP_DIR, "tokens.bin")

CRYPTPROTECT_UI_FORBIDDEN = 0x01
CREATE_NO_WINDOW = 0x08000000

_LOCK = threading.RLock()


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


if sys.platform == "win32":
    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), wintypes.LPCWSTR, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    _crypt32.CryptProtectData.restype = wintypes.BOOL
    _crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    _crypt32.CryptUnprotectData.restype = wintypes.BOOL
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
else:
    _crypt32 = None
    _kernel32 = None


def _blob(data: bytes):
    buffer = ctypes.create_string_buffer(data, len(data) or 1)
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def protect(data: bytes) -> bytes:
    """Encrypt bytes for the current Windows user."""
    if _crypt32 is None:
        raise OSError("DPAPI доступен только на Windows")
    in_blob, _keep_in = _blob(data)
    entropy_blob, _keep_entropy = _blob(ENTROPY)
    out_blob = _DataBlob()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob), "astra-spotify-control", ctypes.byref(entropy_blob),
        None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _kernel32.LocalFree(out_blob.pbData)


def unprotect(blob: bytes) -> bytes:
    """Decrypt bytes written by :func:`protect` for this user."""
    if _crypt32 is None:
        raise OSError("DPAPI доступен только на Windows")
    in_blob, _keep_in = _blob(blob)
    entropy_blob, _keep_entropy = _blob(ENTROPY)
    out_blob = _DataBlob()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, ctypes.byref(entropy_blob),
        None, None, CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _kernel32.LocalFree(out_blob.pbData)


def _restrict_acl(path: str) -> None:
    """Leave only the current user on the file: no inheritance, full control."""
    user = os.environ.get("USERNAME") or ""
    domain = os.environ.get("USERDOMAIN") or ""
    if not user:
        return
    who = f"{domain}\\{user}" if domain else user
    try:
        subprocess.run(
            ["icacls", path, "/inheritance:r", "/grant:r", f"{who}:F"],
            capture_output=True,
            check=False,
            timeout=15,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        pass


class TokenStore:
    """Versioned, atomically written, DPAPI-encrypted token blob."""

    def __init__(self, path: str = TOKEN_FILE):
        self.path = path

    def exists(self) -> bool:
        with _LOCK:
            return os.path.exists(self.path)

    def load(self) -> dict | None:
        with _LOCK:
            if not os.path.exists(self.path):
                return None
            try:
                with open(self.path, "rb") as handle:
                    raw = handle.read()
                data = json.loads(unprotect(raw).decode("utf-8"))
            except Exception:
                self._clear_locked()
                return None
            if not isinstance(data, dict):
                self._clear_locked()
                return None
            return data

    def save(self, data: dict) -> None:
        with _LOCK:
            directory = os.path.dirname(self.path) or "."
            os.makedirs(directory, exist_ok=True)
            payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
            blob = protect(payload)
            fd, temp = tempfile.mkstemp(prefix="tokens.", suffix=".tmp", dir=directory)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(blob)
                    handle.flush()
                    os.fsync(handle.fileno())
                _restrict_acl(temp)
                os.replace(temp, self.path)
            except BaseException:
                try:
                    os.remove(temp)
                except OSError:
                    pass
                raise

    def clear(self) -> None:
        with _LOCK:
            self._clear_locked()

    def _clear_locked(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            size = os.path.getsize(self.path)
            with open(self.path, "r+b") as handle:
                handle.write(b"\x00" * size)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            pass
        try:
            os.remove(self.path)
        except OSError:
            pass
