"""Search tool."""

from __future__ import annotations

from astra_plugin_sdk import tool

from ..settings import SEARCH_LIMIT_MAX
from .base import ToolBase, as_text, to_int
from .playback import PlayKind, check_kind


class ToolsSearch(ToolBase):
    @tool(
        "Поиск в Spotify, когда нужен список вариантов; чтобы сразу включить, используй play. "
        "type: track, album, artist или playlist. limit — до 10, без него — из настроек."
    )
    async def search(self, query: str, type: PlayKind = "track", limit: int = 0) -> dict:
        text = as_text(query, "query")
        kind = check_kind(type)
        wanted = to_int(limit, "limit", default=0, minimum=0) or self._settings().search_limit
        wanted = min(wanted, SEARCH_LIMIT_MAX)
        results = await self._run(lambda api: api.search(text, kind, wanted))
        return {"query": text, "type": kind, "results": results, "count": len(results)}
