"""Astra's own player on top of Spotify: the ``music_provider`` capability.

A background loop reports what Spotify plays; the hooks below carry out what
the music widget, the Dynamic Island and the assistant's media tools ask for.
"""

from __future__ import annotations

import asyncio
import logging

from astra_plugin_sdk import (
    BadArguments,
    NotConfigured,
    NotFound,
    PluginError,
    RateLimited,
    Unauthorized,
)
from astra_plugin_sdk.music import (
    MusicErrorCode,
    MusicItem,
    MusicPlayed,
    MusicQueue,
    MusicRefusal,
    MusicService,
    MusicSession,
)

from . import models, refs
from .errors import NO_ACTIVE_DEVICE, PREMIUM_REQUIRED, reason_of
from .tokens import get_token_manager
from .tools.base import ToolBase

SERVICE_ID = "spotify"
SESSION_KEY = "spotify"

POLL_PLAYING_SECS = 5.0
POLL_IDLE_SECS = 30.0
#: Spotify's player state lags a moment behind an accepted command.
SETTLE_SECS = 0.7
#: One lost request must not make the player blink out of the widget.
FAILURES_BEFORE_ERROR = 3

_KINDS = ("track", "album", "artist", "playlist")
_CONTROLS = [
    "play", "pause", "next", "previous", "seek", "like", "unlike", "shuffle", "repeat", "queue", "play_into",
]

log = logging.getLogger(__name__)


def refusal(exc: PluginError) -> MusicRefusal:
    """A client error as the answer Astra shows to the person."""
    reason = reason_of(exc)
    if reason == PREMIUM_REQUIRED:
        code = MusicErrorCode.PREMIUM_REQUIRED
    elif reason == NO_ACTIVE_DEVICE:
        code = MusicErrorCode.NO_ACTIVE_DEVICE
    elif isinstance(exc, NotConfigured):
        code = MusicErrorCode.NOT_CONFIGURED
    elif isinstance(exc, Unauthorized):
        code = MusicErrorCode.AUTH
    elif isinstance(exc, RateLimited):
        code = MusicErrorCode.RATE_LIMITED
    elif isinstance(exc, NotFound):
        code = MusicErrorCode.NOT_FOUND
    elif isinstance(exc, BadArguments):
        code = MusicErrorCode.NOT_SUPPORTED
    else:
        code = MusicErrorCode.UNAVAILABLE
    return MusicRefusal(code, exc.message, int(exc.retry_after or 0))


def to_item(raw: dict, kind: str = "") -> MusicItem:
    """A raw Spotify object as an item of Astra's catalogue."""
    kind = kind or "track"
    short = models.summary(raw, kind)
    return MusicItem(
        item_ref=str(raw.get("uri") or ""),
        kind=kind,
        title=short.get("name") or "",
        subtitle=short.get("artists") or short.get("owner") or "",
        album=short.get("album") or "",
        artwork_url=models.artwork(raw),
        duration_seconds=(raw.get("duration_ms") or 0) / 1000,
        service_id=SERVICE_ID,
    )


class MusicProvider(ToolBase):
    """Reports Spotify's playback to Astra and answers its media controls."""

    def __init__(self) -> None:
        super().__init__()
        self._wake: asyncio.Event | None = None
        self._watcher: asyncio.Task | None = None
        self._failures = 0
        self._liked: tuple[str, bool] = ("", False)

    # ── reporting ──

    async def on_start(self) -> None:
        self._wake = asyncio.Event()
        self._watcher = asyncio.create_task(self._watch())

    async def on_shutdown(self) -> None:
        if self._watcher is not None:
            self._watcher.cancel()

    async def on_config_changed(self, config: dict) -> None:
        self.playback_changed()

    def playback_changed(self) -> None:
        self._liked = ("", False)  # the change may have been a like
        if self._wake is not None:
            self._wake.set()

    async def _watch(self) -> None:
        while True:
            self._wake.clear()
            try:
                pause = await self.report()
            except Exception:
                log.exception("could not report playback")
                pause = POLL_IDLE_SECS
            try:
                await asyncio.wait_for(self._wake.wait(), pause)
            except TimeoutError:
                continue
            await asyncio.sleep(SETTLE_SECS)

    async def report(self) -> float:
        """Publish the current state once; return how long to wait after it."""
        if not self._settings().report_playback:
            self.music.publish([self._service("disabled")])
            return POLL_IDLE_SECS
        try:
            if not await asyncio.to_thread(get_token_manager().has_tokens):
                self.music.publish([self._service("signed_out")])
                return POLL_IDLE_SECS
            session = await self._run(self._session)
        except (NotConfigured, Unauthorized) as exc:
            self.music.publish([self._service("signed_out", exc.message)])
            return POLL_IDLE_SECS
        except PluginError as exc:
            self._failures += 1
            if self._failures >= FAILURES_BEFORE_ERROR:
                self.music.publish([self._service("error", exc.message)])
            return max(POLL_IDLE_SECS, exc.retry_after or 0.0)
        self._failures = 0
        self.music.publish([self._service("ready")], [session] if session else [])
        return POLL_PLAYING_SECS if session and session.status == "playing" else POLL_IDLE_SECS

    @staticmethod
    def _service(status: str, message: str = "") -> MusicService:
        ready = status == "ready"
        return MusicService(
            SERVICE_ID, "Spotify", status=status, status_message=message, can_search=ready, can_play=ready
        )

    def _session(self, api) -> MusicSession | None:
        state = api.playback()
        item = state.get("item")
        if not item:
            return None
        track = models.track(item)
        device = models.device(state.get("device")) or {}
        volume = device.get("volume_percent")
        adjustable = device.get("supports_volume") and volume is not None
        return MusicSession(
            session_key=SESSION_KEY,
            service_id=SERVICE_ID,
            this_device=api.devices.is_local(device),
            device_name=device.get("name") or "",
            exclusive_app_hints=["spotify", "spotify.exe"],
            status="playing" if state.get("is_playing") else "paused",
            title=track["name"],
            artist=track["artists"],
            album=track["album"],
            artwork_url=models.artwork(item),
            position_seconds=(state.get("progress_ms") or 0) / 1000,
            duration_seconds=(track["duration_ms"] or 0) / 1000,
            track_ref=track["uri"],
            track_url=(item.get("external_urls") or {}).get("spotify") or "",
            liked=self._is_liked(api, track["uri"]),
            shuffle=bool(state.get("shuffle_state")),
            repeat=state.get("repeat_state") or "off",
            volume_percent=int(volume) if volume is not None else -1,
            controls=[*_CONTROLS, "volume"] if adjustable else list(_CONTROLS),
        )

    def _is_liked(self, api, uri: str) -> bool:
        """Asked once per track; a like made elsewhere shows on the next one."""
        if self._liked[0] == uri:
            return self._liked[1]
        if not uri.startswith(("spotify:track:", "spotify:episode:")):
            return False
        try:
            self._liked = (uri, api.is_liked(uri))
        except PluginError:
            return False  # a heart is not worth losing the whole session
        return self._liked[1]

    # ── answering ──

    async def _answer(self, fn, *, changes: bool = False):
        try:
            return await (self._command(fn) if changes else self._run(fn))
        except PluginError as exc:
            raise refusal(exc) from exc

    async def music_control(self, request) -> None:
        action, value = request.action, (request.value or "").strip()

        def _do(api):
            if action == "play":
                api.play()
            elif action == "pause":
                api.pause()
            elif action == "next":
                api.next_track()
            elif action == "previous":
                api.previous_track()
            elif action == "seek":
                api.seek(round(_number(value) * 1000))
            elif action == "volume":
                api.volume(max(0, min(100, round(_number(value)))))
            elif action == "shuffle":
                api.shuffle(value == "on")
            elif action == "repeat" and value in ("off", "track", "context"):
                api.repeat(value)
            elif action in ("like", "unlike"):
                uri = api.current_uri()
                (api.like if action == "like" else api.unlike)(uri)
            else:
                raise BadArguments("Spotify не умеет такую команду")

        await self._answer(_do, changes=True)

    async def music_get_queue(self, request) -> MusicQueue:
        data = await self._answer(lambda api: api.queue_raw())
        current = data.get("currently_playing")
        upcoming = [item for item in data.get("queue") or [] if item]
        items = [to_item(item) for item in ([current] if current else []) + upcoming]
        return MusicQueue(items=items[: request.limit], current_index=0 if current else -1)

    async def music_search(self, request) -> list[MusicItem]:
        kind = _kind(request)
        found = await self._answer(lambda api: api.search_items(request.query, kind, request.limit))
        return [to_item(item, kind) for item in found]

    async def music_play(self, request) -> MusicPlayed:
        kind = _kind(request)
        if request.item_ref and not request.item_ref.startswith("spotify:"):
            raise MusicRefusal(MusicErrorCode.NOT_FOUND, "Это не из Spotify")

        def _do(api):
            item = None
            if request.item_ref:
                ref = refs.parse(request.item_ref)
            else:
                raw = api.resolve(request.query, kind)
                ref, item = refs.parse(raw["uri"]), to_item(raw, kind)
            if request.mode == "now":
                api.play(ref.uri)
            else:
                # Spotify has one queue, played before the rest of the album
                # or playlist, so "next" and "end" both land at its end.
                api.queue_add(ref.uri)
            return MusicPlayed(item=item, session_key=SESSION_KEY)

        return await self._answer(_do, changes=True)


def _kind(request) -> str:
    if request.service_id not in ("", SERVICE_ID):
        raise MusicRefusal(MusicErrorCode.NOT_FOUND, "Этот плагин работает только со Spotify")
    kind = request.kind or "track"
    if kind not in _KINDS:
        raise MusicRefusal(MusicErrorCode.NOT_SUPPORTED, "Spotify такое не включает")
    return kind


def _number(value: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise BadArguments("Нужно число") from exc
