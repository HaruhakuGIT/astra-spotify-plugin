"""Shared tool plumbing: settings, one client per plugin, async offload."""

from __future__ import annotations

import asyncio
import threading

from astra_plugin_sdk import BadArguments

from ..client import SpotifyClient
from ..settings import Settings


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


class ToolBase:
    """Base for every tool mixin. It is also the plugin's super().__init__ path."""

    _client_lock = threading.Lock()

    def __init__(self) -> None:
        super().__init__()
        self._spotify_client: SpotifyClient | None = None

    def _settings(self) -> Settings:
        return Settings(self.config or {})

    def _spotify(self) -> SpotifyClient:
        client = self._spotify_client
        if client is None:
            with ToolBase._client_lock:
                client = self._spotify_client
                if client is None:
                    client = SpotifyClient(lambda: Settings(self.config or {}))
                    self._spotify_client = client
        return client

    async def _run(self, fn):
        return await asyncio.to_thread(fn, self._spotify())
