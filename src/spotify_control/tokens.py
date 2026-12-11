"""Process-wide token cache with one refresh lock.

Spotify rotates refresh tokens, so two concurrent refreshes can invalidate
each other: the second request uses a token the first one already replaced.
Every client shares one :class:`TokenManager`, and the lock is held across
load, refresh and save.
"""

from __future__ import annotations

import threading
import time

from astra_plugin_sdk import NotConfigured, Unauthorized

from . import auth
from .storage import TokenStore

_REFRESH_SKEW = 60.0


class TokenManager:
    def __init__(self, store: TokenStore | None = None) -> None:
        self._store = store or TokenStore()
        self._lock = threading.RLock()
        self._access = ""
        self._expires = 0.0

    # ── public ──

    def access_token(self, client_id: str) -> str:
        with self._lock:
            now = time.time()
            if self._access and self._expires > now + _REFRESH_SKEW:
                return self._access
            data = self._store.load()
            if not data or not data.get("refresh_token"):
                self._reset()
                raise Unauthorized("Нужно войти в Spotify заново")
            if data.get("access_token") and float(data.get("expires_at") or 0) > now + _REFRESH_SKEW:
                return self._cache(data)
            return self._refresh(client_id, data)

    def force_refresh(self, client_id: str) -> str:
        with self._lock:
            data = self._store.load()
            if not data or not data.get("refresh_token"):
                self._reset()
                raise Unauthorized("Нужно войти в Spotify заново")
            return self._refresh(client_id, data)

    def save(self, data: dict) -> None:
        with self._lock:
            self._store.save(data)
            self._cache(data)

    def has_tokens(self) -> bool:
        with self._lock:
            data = self._store.load()
            return bool(data and data.get("refresh_token"))

    def scopes(self) -> list[str]:
        with self._lock:
            data = self._store.load() or {}
            return list(data.get("scopes") or [])

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._reset()

    # ── internals ──

    def _cache(self, data: dict) -> str:
        self._access = str(data.get("access_token") or "")
        self._expires = float(data.get("expires_at") or 0.0)
        return self._access

    def _refresh(self, client_id: str, data: dict) -> str:
        if not client_id:
            raise NotConfigured("client_id", "Впиши Client ID в настройках плагина")
        try:
            tokens = auth.refresh_tokens(client_id, data["refresh_token"])
        except auth.AuthError as exc:
            self._store.clear()
            self._reset()
            raise Unauthorized("Нужно войти в Spotify заново") from exc
        data["access_token"] = str(tokens.get("access_token") or "")
        data["expires_at"] = time.time() + float(tokens.get("expires_in") or 3600)
        if tokens.get("refresh_token"):
            data["refresh_token"] = tokens["refresh_token"]
        if tokens.get("scope"):
            data["scopes"] = str(tokens["scope"]).split()
        self._store.save(data)
        return self._cache(data)

    def _reset(self) -> None:
        self._access = ""
        self._expires = 0.0


_manager: TokenManager | None = None
_manager_lock = threading.Lock()


def get_token_manager() -> TokenManager:
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                _manager = TokenManager()
    return _manager
