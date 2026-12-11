"""Spotify Web API client: one session, one error vocabulary, batching."""

from __future__ import annotations

import socket
import time
from collections.abc import Callable

import requests
from astra_plugin_sdk import BadArguments, NotFound, Unavailable

from . import models
from .errors import from_response, is_no_active_device
from .launcher import SpotifyLauncher
from .settings import Settings
from .tokens import TokenManager, get_token_manager

API_BASE = "https://api.spotify.com/v1"
TIMEOUT = 10
PLAYLIST_BATCH = 100
LIBRARY_BATCH = 40
PREMIUM_CACHE_SECS = 120.0
TRANSFER_VERIFY_SECS = 6.0
TRANSFER_POLL_SECS = 0.5


def _payload(response) -> object:
    try:
        return response.json()
    except ValueError:
        return None


def _retry_after(response, *, clamp: bool = True) -> float:
    try:
        wait = float(response.headers.get("Retry-After", "1"))
    except (TypeError, ValueError):
        wait = 1.0
    if clamp:
        return min(max(wait, 0.5), 5.0)
    return max(wait, 0.0)


class SpotifyClient:
    """Thin, synchronous wrapper around the Spotify Web API."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        tokens: TokenManager | None = None,
        launcher: SpotifyLauncher | None = None,
    ) -> None:
        self._settings_factory = settings
        self._tokens = tokens or get_token_manager()
        self._launcher = launcher or SpotifyLauncher()
        self._session = requests.Session()
        self._session.headers["User-Agent"] = "AstraSpotifyControl/0.2"
        self._premium_cache: tuple[float, str, bool] | None = None

    @property
    def settings(self) -> Settings:
        return self._settings_factory()

    # ── transport ──

    def request(self, method: str, path: str, params=None, body=None, *,
                retry: bool = True, auth_retry: bool = True):
        settings = self.settings
        token = self._tokens.access_token(settings.client_id)
        try:
            response = self._session.request(
                method,
                API_BASE + path,
                params=params,
                json=body,
                headers={"Authorization": f"Bearer {token}"},
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise Unavailable("Spotify не отвечает — проверь интернет") from exc

        if response.status_code == 401 and auth_retry:
            self._tokens.force_refresh(settings.client_id)
            return self.request(method, path, params, body, retry=retry, auth_retry=False)
        if response.status_code == 429 and retry:
            time.sleep(_retry_after(response))
            return self.request(method, path, params, body, retry=False, auth_retry=auth_retry)
        if response.status_code >= 500 and retry:
            time.sleep(1.0)
            return self.request(method, path, params, body, retry=False, auth_retry=auth_retry)
        if response.status_code >= 400:
            raise from_response(
                response.status_code,
                _payload(response),
                _retry_after(response, clamp=False),
            )
        if response.status_code == 204 or not response.content:
            return None
        return _payload(response)

    # ── account ──

    def me(self) -> dict:
        return self.request("GET", "/me") or {}

    def premium(self, me: dict | None = None) -> bool | None:
        """Whether the account has Premium; ``None`` when it cannot be told.

        Spotify stopped returning ``product`` from ``/me`` (seen in 2026), so
        the fallback is a no-op probe: set the active device's volume to its
        current value.  Premium-only command accepted means Premium; a
        ``PREMIUM_REQUIRED`` answer means it is not.
        """
        account = me if me is not None else self.me()
        account_id = str(account.get("id") or "")
        now = time.monotonic()
        cached = self._premium_cache
        if cached and cached[1] == account_id and now - cached[0] < PREMIUM_CACHE_SECS:
            return cached[2]

        product = str(account.get("product") or "").strip().lower()
        value = product == "premium" if product else self._probe_premium()
        if value is not None:
            self._premium_cache = (now, account_id, value)
        return value

    def _probe_premium(self) -> bool | None:
        try:
            player = self.request("GET", "/me/player") or {}
        except Exception:
            return None
        volume = (player.get("device") or {}).get("volume_percent")
        if volume is None:
            return None
        try:
            self.volume(int(volume))
        except BadArguments as exc:
            if "premium" in str(exc).lower():
                return False
            return None
        except Exception:
            return None
        return True

    # ── device targeting ──

    def configured_device(self, devices: list[dict] | None = None) -> dict | None:
        """Find the desktop: explicit id/name first, then auto-detect."""
        if devices is None:
            devices = self.devices()
        wanted_id = self.settings.device_id
        if wanted_id:
            for item in devices:
                if item.get("id") == wanted_id:
                    return item
        name = self.settings.device_name.lower()
        if name:
            for item in devices:
                if (item.get("name") or "").lower() == name:
                    return item
            for item in devices:
                if name in (item.get("name") or "").lower():
                    return item
            # An old "Astra" default that no longer matches must not disable
            # the plugin: fall through to auto-detection.
        return self._auto_device(devices)

    def _auto_device(self, devices: list[dict]) -> dict | None:
        host = socket.gethostname().strip().lower()

        def available(item: dict) -> bool:
            return bool(item.get("id")) and not item.get("restricted")

        if host:
            for item in devices:
                if available(item) and (item.get("name") or "").strip().lower() == host:
                    return item
            for item in devices:
                if available(item) and host in (item.get("name") or "").strip().lower():
                    return item

        computers = [
            item
            for item in devices
            if available(item) and (item.get("type") or "").strip().lower() == "computer"
        ]
        active_computer = next((item for item in computers if item.get("active")), None)
        if active_computer is not None:
            return active_computer
        if computers:
            return computers[0]

        active = next((item for item in devices if available(item) and item.get("active")), None)
        if active is not None:
            return active
        usable = [item for item in devices if available(item)]
        # A lone phone or home audio device is not a substitute for the local computer
        # when auto-launch is on: choosing it would silently skip the launch
        # and play somewhere the user did not ask for.  An explicit
        # device_name/device_id still wins above this point.
        if len(usable) == 1 and not self.settings.auto_launch_spotify:
            return usable[0]
        return None

    def ensure_device(self, *, allow_launch: bool = False) -> bool:
        """Move playback to the configured device when nothing is active.

        With ``allow_launch``, a closed local Spotify is started and awaited
        before giving up.  An active phone or home audio device is never interrupted.

        Spotify keeps stale entries in ``/me/player/devices`` for a while after
        the client closes, and ``PUT /me/player`` accepts a transfer to them
        with ``204`` even though nothing is listening.  So a transfer is only
        considered successful once the device actually becomes active; a stale
        entry falls through to launching the local client.
        """
        settings = self.settings
        if not settings.auto_transfer:
            return False
        try:
            devices = self.devices()
        except Exception:
            return False
        if any(item.get("active") for item in devices):
            return False

        may_launch = allow_launch and settings.auto_launch_spotify
        target = self.configured_device(devices)
        if target and target.get("id") and not target.get("restricted"):
            if self._transfer_to(target["id"]):
                return True
            if not may_launch:
                return False
        elif not may_launch:
            return False

        target = self._launcher.ensure_ready(
            self.devices,
            self.configured_device,
            exe_path=settings.spotify_path,
            timeout=settings.launch_timeout,
        )
        if not target or not target.get("id") or target.get("restricted"):
            return False
        return self._transfer_to(target["id"])

    def _transfer_to(self, device_id: str) -> bool:
        try:
            self.transfer(device_id, play=False)
        except Exception:
            return False
        return self._wait_until_active(device_id)

    def _wait_until_active(self, device_id: str) -> bool:
        """Wait until ``device_id`` is the player's active device.

        A ``204`` from the transfer endpoint is not proof: Spotify returns it
        for devices that have already gone away.
        """
        deadline = time.monotonic() + TRANSFER_VERIFY_SECS
        while True:
            try:
                player = self.request("GET", "/me/player")
            except Exception:
                player = None
            device = (player or {}).get("device") or {}
            if device.get("id") == device_id:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(TRANSFER_POLL_SECS)

    def launch_spotify(self) -> dict:
        """Explicitly start the local client (the ``launch_spotify`` tool)."""
        result = self._launcher.launch_now(self.settings.spotify_path)
        if result["already_running"]:
            return {"status": "ok", "already_running": True, "message": "Spotify уже запущен"}
        target = result["target"]
        return {
            "status": "ok",
            "already_running": False,
            "message": "Запускаю Spotify",
            "path": target.label,
            "kind": target.kind,
        }

    def _apply_start_defaults(self) -> None:
        settings = self.settings
        if settings.volume is not None:
            try:
                self.volume(settings.volume)
            except Exception:
                pass
        if settings.shuffle:
            try:
                self.shuffle(True)
            except Exception:
                pass
        if settings.repeat:
            try:
                self.repeat(settings.repeat)
            except Exception:
                pass

    # ── player ──

    def now_playing(self) -> dict:
        data = self.request("GET", "/me/player")
        if not data:
            return {"playing": False, "message": "Ничего не играет"}
        device = data.get("device") or {}
        return {
            "playing": bool(data.get("is_playing")),
            "track": models.track(data.get("item")),
            "progress_ms": data.get("progress_ms") or 0,
            "device": models.device(device),
            "volume_percent": device.get("volume_percent"),
            "shuffle": bool(data.get("shuffle_state")),
            "repeat": data.get("repeat_state") or "off",
        }

    def play(self, uri: str = "", context_uri: str = "") -> None:
        body = None
        if context_uri:
            body = {"context_uri": models.context_uri(context_uri)}
        elif uri:
            body = {"uris": [models.to_uri(uri)]}
        self.ensure_device(allow_launch=True)
        try:
            self.request("PUT", "/me/player/play", body=body)
        except (BadArguments, NotFound) as exc:
            if not is_no_active_device(exc) or not self.ensure_device(allow_launch=True):
                raise
            self.request("PUT", "/me/player/play", body=body)
        self._apply_start_defaults()

    def pause(self) -> None:
        self.request("PUT", "/me/player/pause")

    def next_track(self) -> None:
        self.request("POST", "/me/player/next")

    def previous_track(self) -> None:
        self.request("POST", "/me/player/previous")

    def seek(self, position_ms: int) -> None:
        self.request("PUT", "/me/player/seek", params={"position_ms": int(position_ms)})

    def volume(self, percent: int) -> None:
        self.request("PUT", "/me/player/volume", params={"volume_percent": int(percent)})

    def shuffle(self, on: bool) -> None:
        self.request("PUT", "/me/player/shuffle", params={"state": "true" if on else "false"})

    def repeat(self, mode: str) -> None:
        self.request("PUT", "/me/player/repeat", params={"state": mode})

    def transfer(self, device_id: str, play: bool | None = None) -> None:
        body: dict = {"device_ids": [device_id]}
        if play is not None:
            body["play"] = bool(play)
        self.request("PUT", "/me/player", body=body)

    def devices(self) -> list[dict]:
        data = self.request("GET", "/me/player/devices") or {}
        return [models.device(d) for d in data.get("devices", []) if d]

    def queue(self) -> dict:
        data = self.request("GET", "/me/player/queue") or {}
        return {
            "playing": models.track(data.get("currently_playing")),
            "next": [models.track(t) for t in (data.get("queue") or []) if t],
        }

    def queue_add(self, uri: str) -> None:
        self.request("POST", "/me/player/queue", params={"uri": models.to_uri(uri)})

    # ── search ──

    def search(self, query: str, kind: str = "track", limit: int = 10) -> list[dict]:
        query = (query or "").strip()
        if not query:
            raise BadArguments("Укажи поисковый запрос")
        params: dict = {"q": query, "type": kind, "limit": int(limit)}
        market = self.settings.market
        if market:
            params["market"] = market
        data = self.request("GET", "/search", params=params) or {}
        return models.search_results(data, kind)

    # ── playlists ──

    def playlists(self, limit: int = 20) -> list[dict]:
        data = self.request("GET", "/me/playlists", params={"limit": int(limit)}) or {}
        return [models.playlist(p) for p in data.get("items", []) if p]

    def playlist_tracks(self, playlist_id: str, limit: int = 50, offset: int = 0) -> list[dict]:
        data = self.request(
            "GET",
            f"/playlists/{models.item_id(playlist_id)}/items",
            params={"limit": int(limit), "offset": int(offset)},
        ) or {}
        out = []
        for entry in data.get("items", []) or []:
            item = (entry or {}).get("item") or (entry or {}).get("track")
            if item:
                out.append(models.track(item))
        return out

    def playlist_create(self, name: str, description: str = "", public: bool = False) -> dict:
        body: dict = {"name": name, "public": bool(public)}
        if description:
            body["description"] = description
        data = self.request("POST", "/me/playlists", body=body) or {}
        return models.playlist(data) or {}

    def playlist_update(
        self, playlist_id: str, name: str | None = None, description: str | None = None
    ) -> None:
        body: dict = {}
        if name is not None:
            body["name"] = name
        if description is not None:
            body["description"] = description
        if not body:
            raise BadArguments("Нужно указать name или description")
        self.request("PUT", f"/playlists/{models.item_id(playlist_id)}", body=body)

    def playlist_add_tracks(
        self, playlist_id: str, uris: list[str], position: int = -1
    ) -> None:
        encoded = [models.to_uri(uri) for uri in uris]
        start = int(position) if position is not None and int(position) >= 0 else None
        path = f"/playlists/{models.item_id(playlist_id)}/items"
        for offset in range(0, len(encoded), PLAYLIST_BATCH):
            chunk = encoded[offset:offset + PLAYLIST_BATCH]
            body: dict = {"uris": chunk}
            if start is not None:
                body["position"] = start + offset
            self.request("POST", path, body=body)

    def playlist_remove_tracks(self, playlist_id: str, uris: list[str]) -> None:
        encoded = [models.to_uri(uri) for uri in uris]
        path = f"/playlists/{models.item_id(playlist_id)}/items"
        for offset in range(0, len(encoded), PLAYLIST_BATCH):
            chunk = encoded[offset:offset + PLAYLIST_BATCH]
            body = {"items": [{"uri": uri} for uri in chunk]}
            self.request("DELETE", path, body=body)

    def playlist_reorder(
        self, playlist_id: str, range_start: int, insert_before: int, length: int = 1
    ) -> None:
        self.request(
            "PUT",
            f"/playlists/{models.item_id(playlist_id)}/items",
            body={
                "range_start": int(range_start),
                "insert_before": int(insert_before),
                "range_length": int(length),
            },
        )

    def playlist_play(self, playlist_id: str, offset: int = 0) -> None:
        self.ensure_device(allow_launch=True)
        body = {
            "context_uri": models.playlist_uri(playlist_id),
            "offset": {"position": int(offset)},
        }
        try:
            self.request("PUT", "/me/player/play", body=body)
        except (BadArguments, NotFound) as exc:
            if not is_no_active_device(exc) or not self.ensure_device(allow_launch=True):
                raise
            self.request("PUT", "/me/player/play", body=body)
        self._apply_start_defaults()

    # ── library ──

    def like(self, uri: str) -> None:
        self.request("PUT", "/me/library", params={"uris": models.to_uri(uri)})

    def unlike(self, uri: str) -> None:
        self.request("DELETE", "/me/library", params={"uris": models.to_uri(uri)})

    def is_liked(self, uri: str) -> bool:
        data = self.request(
            "GET", "/me/library/contains", params={"uris": models.to_uri(uri)}
        )
        return bool(data and data[0])

    def liked_tracks(self, limit: int = 20, offset: int = 0) -> list[dict]:
        data = self.request(
            "GET", "/me/tracks", params={"limit": int(limit), "offset": int(offset)}
        ) or {}
        out = []
        for entry in data.get("items", []) or []:
            track = (entry or {}).get("track")
            if track:
                out.append(models.track(track))
        return out

    def saved_albums(self, limit: int = 20) -> list[dict]:
        data = self.request("GET", "/me/albums", params={"limit": int(limit)}) or {}
        out = []
        for entry in data.get("items", []) or []:
            album = (entry or {}).get("album")
            if album:
                out.append(models.album(album))
        return out
