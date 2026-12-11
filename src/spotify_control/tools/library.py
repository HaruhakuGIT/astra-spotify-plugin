"""Library tools: likes and saved items."""

from __future__ import annotations

from astra_plugin_sdk import BadArguments, tool

from .. import models
from .base import ToolBase, to_int


class ToolsLibrary(ToolBase):
    async def _target_uri(self, uri: str) -> str:
        value = (uri or "").strip()
        if value:
            return models.to_uri(value)
        state = await self._run(lambda api: api.now_playing())
        track = state.get("track") or {}
        if not track.get("uri"):
            raise BadArguments("Сейчас ничего не играет — укажи uri трека")
        return track["uri"]

    @tool("Поставить лайк. Без uri — лайк текущему треку.")
    async def like_track(self, uri: str = "") -> dict:
        target = await self._target_uri(uri)
        await self._run(lambda api: api.like(target))
        return {"status": "ok", "liked": target}

    @tool("Убрать лайк. Без uri — с текущего трека.")
    async def unlike_track(self, uri: str = "") -> dict:
        target = await self._target_uri(uri)
        await self._run(lambda api: api.unlike(target))
        return {"status": "ok", "unliked": target}

    @tool("Проверить, стоит ли лайк на треке. Без uri — на текущем.")
    async def is_liked(self, uri: str = "") -> dict:
        target = await self._target_uri(uri)
        liked = await self._run(lambda api: api.is_liked(target))
        return {"uri": target, "liked": liked}

    @tool("Сохранённые треки из библиотеки Spotify.")
    async def list_liked_tracks(self, limit: int = 20, offset: int = 0) -> dict:
        size = to_int(limit, "limit", default=20, minimum=1, maximum=50)
        start = to_int(offset, "offset", default=0, minimum=0)
        items = await self._run(lambda api: api.liked_tracks(size, start))
        return {"tracks": items, "count": len(items)}

    @tool("Сохранённые альбомы из библиотеки Spotify.")
    async def list_saved_albums(self, limit: int = 20) -> dict:
        size = to_int(limit, "limit", default=20, minimum=1, maximum=50)
        items = await self._run(lambda api: api.saved_albums(size))
        return {"albums": items, "count": len(items)}
