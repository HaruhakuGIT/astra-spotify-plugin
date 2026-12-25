"""Shared tool plumbing: settings, one client per plugin, async offload."""

from __future__ import annotations

import asyncio

from astra_plugin_sdk import BadArguments

from ..client import SpotifyClient
from ..settings import Settings

#: Told to the assistant next to an empty device list, which it used to read as
#: "cannot play" and give up while Spotify was only closed or still loading.
NOTHING_ACTIVE = (
    "Активного устройства нет — это не ошибка: Spotify закрыт или молчит. "
    "Чтобы включить музыку, вызови play: он сам подготовит устройство."
)

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


def to_int(value, name: str, *, minimum=None, maximum=None, default=None) -> int:
    if value is None or value == "":
        if default is None:
            raise BadArguments(f"Укажи {name}")
        value = default
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise BadArguments(f"{name} должно быть числом") from exc
    if minimum is not None and number < minimum:
        raise BadArguments(f"{name} должно быть не меньше {minimum}")
    if maximum is not None and number > maximum:
        raise BadArguments(f"{name} должно быть не больше {maximum}")
    return number


def as_text(value, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise BadArguments(f"Укажи {name}")
    return text


def as_uris(value) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)):
        raise BadArguments("uris должен быть списком ссылок или id")
    uris = [str(item).strip() for item in value if str(item).strip()]
    if not uris:
        raise BadArguments("Укажи хотя бы один трек")
    return uris


def to_bool(value, name: str) -> bool:
    """A real boolean: models sometimes send the string "false"."""
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise BadArguments(f"{name}: нужно true или false")
    return bool(value)


class ToolBase:
    """Base for every tool mixin. It is also the plugin's super().__init__ path."""

    def __init__(self) -> None:
        super().__init__()
        self._spotify = SpotifyClient(self._settings)

    def _settings(self) -> Settings:
        return Settings(self.config or {})

    async def _run(self, fn):
        """Run a blocking client call off the event loop."""
        return await asyncio.to_thread(fn, self._spotify)

    async def _command(self, fn):
        """``_run`` for a call that changes what plays; Astra's player follows."""
        try:
            return await self._run(fn)
        finally:
            self.playback_changed()

    def _idle_note(self, devices: list[dict]) -> dict:
        """The hint for an answer where nothing is active, if play can fix that."""
        settings = self._settings()
        if any(item.get("active") for item in devices) or not (settings.auto_transfer and settings.auto_launch_spotify):
            return {}
        return {"note": NOTHING_ACTIVE}

    def playback_changed(self) -> None:
        """Hook for :class:`~spotify_control.music.MusicProvider`."""
