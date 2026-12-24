"""Process-wide token cache with one refresh lock.

Spotify rotates refresh tokens, so two concurrent refreshes can invalidate
each other: the second request uses a token the first one already replaced.
Every client shares one :class:`TokenManager`, and the lock is held across
load, refresh and save.

Tokens are erased only when Spotify says they are dead (``invalid_grant``).
A lost connection, an outage or an unreadable store leaves them alone.
"""

from __future__ import annotations

import logging
import threading
import time

from astra_plugin_sdk import NotConfigured, Unauthorized, Unavailable

from . import auth
from .storage import StorageBusy, TokenStore

_REFRESH_SKEW = 60.0
_LOGIN_AGAIN = "Нужно войти в Spotify заново"

log = logging.getLogger(__name__)


class TokenManager:
    def __init__(self, store: TokenStore | None = None) -> None:
        self._store = store or TokenStore()
        self._lock = threading.RLock()
        self._access = ""
        self._expires = 0.0
        # Tokens that could not be written: the rotated refresh token exists
        # nowhere else, so it must survive a failed save.
        self._unsaved: dict | None = None

    # ── public ──

    def access_token(self, client_id: str) -> str:
        with self._lock:
            now = time.time()
            if self._access and self._expires > now + _REFRESH_SKEW:
                return self._access
            data = self._require()
            if data.get("access_token") and float(data.get("expires_at") or 0) > now + _REFRESH_SKEW:
                return self._cache(data)
            return self._refresh(client_id, data)

    def force_refresh(self, client_id: str, rejected: str = "") -> str:
        """Refresh after a 401.

        ``rejected`` is the token Spotify refused: when another thread has
        already replaced it, the new one is returned without a second refresh.
        """
        with self._lock:
            if rejected and self._access and self._access != rejected:
                return self._access
            return self._refresh(client_id, self._require())

    def save(self, data: dict) -> None:
        with self._lock:
            try:
                self._store.save(data)
            except OSError as exc:
                raise Unavailable("Windows не дал сохранить вход в Spotify — попробуй ещё раз") from exc
            self._unsaved = None
            self._cache(data)

    def has_tokens(self) -> bool:
        with self._lock:
            data = self._load()
            return bool(data and data.get("refresh_token"))

    def scopes(self) -> list[str]:
        with self._lock:
            data = self._load() or {}
            return list(data.get("scopes") or [])

    def clear(self) -> None:
        with self._lock:
            self._reset()
            try:
                self._store.clear()
            except OSError as exc:
                raise Unavailable("Windows не дал стереть вход в Spotify — попробуй ещё раз") from exc

    # ── internals ──

    def _load(self) -> dict | None:
        if self._unsaved is not None:
            return dict(self._unsaved)
        try:
            return self._store.load()
        except StorageBusy as exc:
            raise Unavailable("Не удалось прочитать сохранённый вход в Spotify — повтори чуть позже") from exc

    def _require(self) -> dict:
        data = self._load()
        if not data or not data.get("refresh_token"):
            self._reset()
            raise Unauthorized(_LOGIN_AGAIN)
        return data

    def _cache(self, data: dict) -> str:
        self._access = str(data.get("access_token") or "")
        self._expires = float(data.get("expires_at") or 0.0)
        return self._access

    def _refresh(self, client_id: str, data: dict) -> str:
        if not client_id:
            raise NotConfigured("client_id", "Впиши Client ID в настройках плагина")
        try:
            tokens = auth.refresh_tokens(client_id, data["refresh_token"])
        except auth.AuthRejected as exc:
            try:
                self.clear()
            except Unavailable:
                log.warning("could not erase the rejected sign-in")
            raise Unauthorized(_LOGIN_AGAIN) from exc
        except auth.AuthClientInvalid as exc:
            raise NotConfigured("client_id", str(exc)) from exc
        except auth.AuthError as exc:
            raise Unavailable(str(exc)) from exc
        data["access_token"] = str(tokens.get("access_token") or "")
        data["expires_at"] = time.time() + float(tokens.get("expires_in") or 3600)
        if tokens.get("refresh_token"):
            data["refresh_token"] = tokens["refresh_token"]
        if tokens.get("scope"):
            data["scopes"] = str(tokens["scope"]).split()
        try:
            self._store.save(data)
            self._unsaved = None
        except OSError as exc:
            log.warning("could not save refreshed tokens, keeping them in memory: %s", exc)
            self._unsaved = dict(data)
        return self._cache(data)

    def _reset(self) -> None:
        self._access = ""
        self._expires = 0.0
        self._unsaved = None


_manager: TokenManager | None = None
_manager_lock = threading.Lock()


def get_token_manager() -> TokenManager:
    global _manager
    if _manager is None:
        with _manager_lock:
            if _manager is None:
                _manager = TokenManager()
    return _manager
