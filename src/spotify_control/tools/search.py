"""Search tool."""

from __future__ import annotations

from astra_plugin_sdk import BadArguments, tool

from .base import ToolBase, as_text, to_int

_KINDS = ("track", "album", "artist", "playlist")


class ToolsSearch(ToolBase):
    @tool("Поиск в Spotify. type: track, album, artist или playlist. Без limit — лимит из настроек.")
    async def search(self, query: str, type: str = "track", limit: int = 0) -> dict:
        text = as_text(query, "query")
        kind = (type or "track").strip().lower()
        if kind not in _KINDS:
            raise BadArguments("type: track, album, artist или playlist")
        wanted = to_int(limit, "limit", default=0, minimum=0, maximum=50)
        if not wanted:
            wanted = self._settings().search_limit
        results = await self._run(lambda api: api.search(text, kind, wanted))
        return {"query": text, "type": kind, "results": results, "count": len(results)}
