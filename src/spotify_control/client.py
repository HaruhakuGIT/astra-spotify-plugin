"""Spotify Web API calls, grouped by area, on top of :mod:`transport`."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator

from astra_plugin_sdk import BadArguments, NotFound, PluginError

from . import models, refs
from .devices import Devices
from .errors import PREMIUM_REQUIRED, is_no_active_device, reason_of
from .launcher import SpotifyLauncher
from .settings import SEARCH_LIMIT_MAX, Settings
from .tokens import TokenManager, get_token_manager
from .transport import Transport

PLAYLIST_BATCH = 100
PAGE_SIZE = 50
#: How many of the user's playlists are looked through when one is named.
OWN_PLAYLISTS_MAX = 200
#: Search for one thing still asks for a few: some hits come back empty.
RESOLVE_LIMIT = 5
PREMIUM_CACHE_SECS = 120.0


class SpotifyClient:
    """Thin, synchronous wrapper around the Spotify Web API."""

    def __init__(
        self,
        settings: Callable[[], Settings],
        tokens: TokenManager | None = None,
        launcher: SpotifyLauncher | None = None,
    ) -> None:
        self._settings = settings
        self._launcher = launcher or SpotifyLauncher()
        self.transport = Transport(settings, tokens or get_token_manager())
        self.devices = Devices(self.transport, settings, self._launcher)
        self._premium_cache: tuple[float, str, bool] | None = None

    def request(self, method: str, path: str, params=None, body=None, **options):
        return self.transport.request(method, path, params, body, **options)

    # ── account ──

    def me(self) -> dict:
        return self.request("GET", "/me") or {}

    def premium(self, me: dict | None = None) -> bool | None:
        """Whether the account has Premium; ``None`` when it cannot be told.

        Spotify stopped returning ``product`` from ``/me`` in February 2026, so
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
            volume = (self.playback().get("device") or {}).get("volume_percent")
            if volume is None:
                return None
            self.volume(volume)
        except PluginError as exc:
            return False if reason_of(exc) == PREMIUM_REQUIRED else None
        return True

    # ── player state ──

    def playback(self) -> dict:
        """Spotify's raw player state; empty when nothing is active."""
        return self.request("GET", "/me/player") or {}

    def now_playing(self) -> dict:
        data = self.playback()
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

    def current_uri(self) -> str:
        """The URI of what is playing; an error when nothing is."""
        uri = (self.playback().get("item") or {}).get("uri")
        if not uri:
            raise BadArguments("Сейчас ничего не играет — укажи ссылку на трек")
        return uri

    def queue_raw(self) -> dict:
        return self.request("GET", "/me/player/queue") or {}

    def queue(self) -> dict:
        data = self.queue_raw()
        return {
            "current": models.track(data.get("currently_playing")),
            "next": [models.track(item) for item in data.get("queue") or [] if item],
        }

    # ── player commands ──

    def play(self, uri: str = "", offset: int = 0) -> refs.Ref | None:
        """Start something by link, URI or id, or resume when none is given.

        ``offset`` is the zero-based track to start an album or playlist from.
        """
        ref = refs.parse(uri) if uri else None
        body: dict | None = None
        if ref is not None and ref.is_context:
            body = {"context_uri": ref.uri}
            if offset:
                if ref.kind not in ("album", "playlist"):
                    raise BadArguments("Начать с нужного трека можно только в альбоме или плейлисте")
                body["offset"] = {"position": int(offset)}
        elif ref is not None:
            body = {"uris": [ref.uri]}

        activated = self.devices.ensure(allow_launch=True)
        try:
            self.request("PUT", "/me/player/play", body=body)
        except (BadArguments, NotFound) as exc:
            if not is_no_active_device(exc) or not self.devices.ensure(allow_launch=True):
                raise
            activated = True
            self.request("PUT", "/me/player/play", body=body)
        # "Continue" after a pause must not undo a volume changed by hand.
        if body is not None or activated:
            self._apply_start_defaults()
        return ref

    def _apply_start_defaults(self) -> None:
        settings = self._settings()
        steps: list[Callable[[], None]] = []
        if settings.volume is not None:
            steps.append(lambda: self.volume(settings.volume))
        if settings.shuffle:
            steps.append(lambda: self.shuffle(True))
        if settings.repeat:
            steps.append(lambda: self.repeat(settings.repeat))
        for step in steps:
            try:
                step()
            except PluginError:
                pass  # the music already plays; a preference is not worth an error

    def pause(self) -> None:
        try:
            self.request("PUT", "/me/player/pause")
        except (BadArguments, NotFound) as exc:
            # Spotify refuses to pause what is already silent.
            if reason_of(exc) == PREMIUM_REQUIRED or self.playback().get("is_playing"):
                raise

    def next_track(self) -> None:
        self.request("POST", "/me/player/next")

    def previous_track(self) -> None:
        self.request("POST", "/me/player/previous")

    def seek(self, position_ms: int) -> None:
        self.request("PUT", "/me/player/seek", params={"position_ms": int(position_ms)})

    def volume(self, percent: int) -> None:
        self.request("PUT", "/me/player/volume", params={"volume_percent": int(percent)})

    def change_volume(self, delta: int) -> int:
        """Shift the volume by ``delta`` percent and return the new value."""
        current = (self.playback().get("device") or {}).get("volume_percent")
        if current is None:
            raise BadArguments("Текущая громкость неизвестна — назови точное значение")
        value = max(0, min(100, int(current) + int(delta)))
        self.volume(value)
        return value

    def shuffle(self, on: bool) -> None:
        self.request("PUT", "/me/player/shuffle", params={"state": "true" if on else "false"})

    def repeat(self, mode: str) -> None:
        self.request("PUT", "/me/player/repeat", params={"state": mode})

    def queue_add(self, uri: str) -> None:
        self.request("POST", "/me/player/queue", params={"uri": refs.item_uri(uri)})

    def launch_spotify(self) -> dict:
        """Explicitly start the local client (the ``launch_spotify`` tool)."""
        result = self._launcher.launch_now(self._settings().spotify_path)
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

    # ── search ──

    def search_items(self, query: str, kind: str = "track", limit: int = SEARCH_LIMIT_MAX) -> list[dict]:
        """Raw catalogue hits."""
        text = (query or "").strip()
        if not text:
            raise BadArguments("Укажи поисковый запрос")
        params: dict = {"q": text, "type": kind, "limit": max(1, min(int(limit), SEARCH_LIMIT_MAX))}
        market = self._settings().market
        if market:
            params["market"] = market
        return models.search_items(self.request("GET", "/search", params=params), kind)

    def search(self, query: str, kind: str = "track", limit: int = SEARCH_LIMIT_MAX) -> list[dict]:
        return [models.summary(item, kind) for item in self.search_items(query, kind, limit)]

    def resolve(self, query: str, kind: str = "track") -> dict:
        """The one raw item meant by words; the user's own playlists win."""
        if kind == "playlist":
            own = self._own_playlist(query)
            if own is not None:
                return own
        hits = self.search_items(query, kind, RESOLVE_LIMIT)
        if not hits:
            raise NotFound(f"В Spotify ничего не нашлось: {query}")
        return hits[0]

    def _own_playlist(self, name: str) -> dict | None:
        wanted = (name or "").strip().casefold()
        if not wanted:
            return None
        partial = None
        for item in self._own_playlists():
            title = str(item.get("name") or "").strip().casefold()
            if title == wanted:
                return item
            if partial is None and wanted in title:
                partial = item
        return partial

    def _own_playlists(self) -> Iterator[dict]:
        for offset in range(0, OWN_PLAYLISTS_MAX, PAGE_SIZE):
            page = self._playlist_page(PAGE_SIZE, offset)
            yield from (item for item in page if item)
            if len(page) < PAGE_SIZE:
                return

    # ── playlists ──

    def _playlist_page(self, limit: int, offset: int) -> list:
        data = self.request("GET", "/me/playlists", params={"limit": int(limit), "offset": int(offset)}) or {}
        return data.get("items") or []

    def playlists(self, limit: int = 20, offset: int = 0) -> list[dict]:
        return [models.playlist(item) for item in self._playlist_page(limit, offset) if item]

    def playlist_tracks(self, playlist_id: str, limit: int = 50, offset: int = 0) -> list[dict]:
        data = self.request(
            "GET", self._items_path(playlist_id), params={"limit": int(limit), "offset": int(offset)}
        ) or {}
        entries = [entry for entry in data.get("items") or [] if entry]
        items = [entry.get("item") or entry.get("track") for entry in entries]
        return [models.track(item) for item in items if item]

    def playlist_create(self, name: str, description: str = "", public: bool = False) -> dict:
        body: dict = {"name": name, "public": bool(public)}
        if description:
            body["description"] = description
        return models.playlist(self.request("POST", "/me/playlists", body=body)) or {}

    def playlist_update(
        self, playlist_id: str, name: str | None = None, description: str | None = None
    ) -> None:
        body = {
            key: value for key, value in (("name", name), ("description", description)) if value is not None
        }
        if not body:
            raise BadArguments("Нужно указать name или description")
        self.request("PUT", f"/playlists/{refs.playlist_id(playlist_id)}", body=body)

    def playlist_add_tracks(self, playlist_id: str, uris: list[str], position: int = -1) -> None:
        encoded = [refs.item_uri(uri) for uri in uris]
        path = self._items_path(playlist_id)
        for start in range(0, len(encoded), PLAYLIST_BATCH):
            body: dict = {"uris": encoded[start:start + PLAYLIST_BATCH]}
            if position >= 0:
                body["position"] = position + start
            self.request("POST", path, body=body)

    def playlist_remove_tracks(self, playlist_id: str, uris: list[str]) -> None:
        encoded = [refs.item_uri(uri) for uri in uris]
        path = self._items_path(playlist_id)
        for start in range(0, len(encoded), PLAYLIST_BATCH):
            chunk = encoded[start:start + PLAYLIST_BATCH]
            self.request("DELETE", path, body={"items": [{"uri": uri} for uri in chunk]})

    def playlist_reorder(
        self, playlist_id: str, range_start: int, insert_before: int, length: int = 1
    ) -> None:
        self.request(
            "PUT",
            self._items_path(playlist_id),
            body={
                "range_start": int(range_start),
                "insert_before": int(insert_before),
                "range_length": int(length),
            },
            repeatable=False,
        )

    @staticmethod
    def _items_path(playlist_id: str) -> str:
        return f"/playlists/{refs.playlist_id(playlist_id)}/items"

    # ── library ──

    def like(self, uri: str) -> None:
        self.request("PUT", "/me/library", params={"uris": refs.parse(uri).uri})

    def unlike(self, uri: str) -> None:
        self.request("DELETE", "/me/library", params={"uris": refs.parse(uri).uri})

    def is_liked(self, uri: str) -> bool:
        data = self.request("GET", "/me/library/contains", params={"uris": refs.parse(uri).uri})
        return bool(data and data[0])

    def liked_tracks(self, limit: int = 20, offset: int = 0) -> list[dict]:
        return [models.track(item) for item in self._saved("track", limit, offset)]

    def saved_albums(self, limit: int = 20, offset: int = 0) -> list[dict]:
        return [models.album(item) for item in self._saved("album", limit, offset)]

    def _saved(self, kind: str, limit: int, offset: int) -> list[dict]:
        data = self.request("GET", f"/me/{kind}s", params={"limit": int(limit), "offset": int(offset)}) or {}
        items = [(entry or {}).get(kind) for entry in data.get("items") or []]
        return [item for item in items if item]
