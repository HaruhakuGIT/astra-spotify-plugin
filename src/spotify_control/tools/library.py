"""Library tools: likes and saved items."""

from __future__ import annotations

from typing import Literal

from astra_plugin_sdk import BadArguments, tool

from .. import refs
from .base import ToolBase, to_bool, to_int


def _target(api, uri: str) -> str:
    """The given track, or the one playing now."""
    text = (uri or "").strip()
    return refs.parse(text).uri if text else api.current_uri()


class ToolsLibrary(ToolBase):
    @tool("Поставить лайк треку или убрать его (liked = false). Без uri — текущему треку.")
    async def like_track(self, uri: str = "", liked: bool = True) -> dict:
        wanted = to_bool(liked, "liked")

        def _do(api):
            target = _target(api, uri)
            (api.like if wanted else api.unlike)(target)
            return target

        return {"status": "ok", "uri": await self._command(_do), "liked": wanted}

    @tool("Проверить, стоит ли лайк на треке. Без uri — на текущем.")
    async def is_liked(self, uri: str = "") -> dict:
        def _do(api):
            target = _target(api, uri)
            return {"uri": target, "liked": api.is_liked(target)}

        return await self._run(_do)

    @tool("Моя библиотека Spotify: kind = tracks — лайкнутые треки, albums — сохранённые альбомы.")
    async def list_library(
        self, kind: Literal["tracks", "albums"] = "tracks", limit: int = 20, offset: int = 0
    ) -> dict:
        section = str(kind or "tracks").strip().lower()
        if section not in ("tracks", "albums"):
            raise BadArguments("kind: tracks или albums")
        size = to_int(limit, "limit", default=20, minimum=1, maximum=50)
        start = to_int(offset, "offset", default=0, minimum=0)

        def _do(api):
            return (api.liked_tracks if section == "tracks" else api.saved_albums)(size, start)

        items = await self._run(_do)
        return {section: items, "count": len(items)}
