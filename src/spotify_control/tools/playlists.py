"""Playlist tools."""

from __future__ import annotations

from typing import Optional

from astra_plugin_sdk import BadArguments, NotConfigured, tool

from .. import refs
from .base import ToolBase, as_text, as_uris, to_bool, to_int


class ToolsPlaylists(ToolBase):
    @tool("Мои плейлисты Spotify: id, имя, число треков.")
    async def list_playlists(self, limit: int = 20, offset: int = 0) -> dict:
        size = to_int(limit, "limit", default=20, minimum=1, maximum=50)
        start = to_int(offset, "offset", default=0, minimum=0)
        items = await self._run(lambda api: api.playlists(size, start))
        return {"playlists": items, "count": len(items)}

    @tool("Треки плейлиста по порядку.")
    async def playlist_tracks(self, playlist_id: str, limit: int = 50, offset: int = 0) -> dict:
        target = as_text(playlist_id, "playlist_id")
        size = to_int(limit, "limit", default=50, minimum=1, maximum=100)
        start = to_int(offset, "offset", default=0, minimum=0)
        items = await self._run(lambda api: api.playlist_tracks(target, size, start))
        return {"playlist_id": refs.playlist_id(target), "tracks": items, "count": len(items)}

    @tool("Создать плейлист. public — виден ли он другим; без параметра берётся из настроек.")
    async def playlist_create(
        self, name: str, description: str = "", public: Optional[bool] = None
    ) -> dict:
        title = as_text(name, "name")
        visible = self._settings().public_playlists if public is None else to_bool(public, "public")
        created = await self._run(
            lambda api: api.playlist_create(title, description or "", visible)
        )
        return {"status": "ok", "playlist": created}

    @tool("Переименовать плейлист или поменять описание. Пустое описание очищает его.")
    async def playlist_update(
        self,
        playlist_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> dict:
        target = as_text(playlist_id, "playlist_id")
        if name is not None and not str(name).strip():
            raise BadArguments("Имя плейлиста не может быть пустым")
        await self._run(
            lambda api: api.playlist_update(
                target,
                None if name is None else str(name).strip(),
                description,
            )
        )
        return {"status": "ok", "playlist_id": refs.playlist_id(target)}

    @tool(
        "Добавить треки в плейлист. uris — ссылки или id; без них добавляется текущий трек. "
        "Без playlist_id — в плейлист из настроек. position — место в списке, с нуля; -1 — в конец."
    )
    async def playlist_add_tracks(
        self, playlist_id: str = "", uris: Optional[list[str]] = None, position: int = -1
    ) -> dict:
        target = (playlist_id or "").strip() or self._settings().default_playlist_id
        if not target:
            raise NotConfigured(
                "default_playlist_id",
                "Укажи плейлист или заполни плейлист по умолчанию в настройках",
            )
        values = as_uris(uris) if uris else []
        at = to_int(position, "position", default=-1, minimum=-1)

        def _do(api):
            tracks = values or [api.current_uri()]
            api.playlist_add_tracks(target, tracks, at)
            return tracks

        added = await self._run(_do)
        return {"status": "ok", "playlist_id": refs.playlist_id(target), "added": added, "count": len(added)}

    @tool("Убрать треки из плейлиста.")
    async def playlist_remove_tracks(self, playlist_id: str, uris: list[str]) -> dict:
        target = as_text(playlist_id, "playlist_id")
        values = as_uris(uris)
        await self._run(lambda api: api.playlist_remove_tracks(target, values))
        return {"status": "ok", "playlist_id": refs.playlist_id(target), "removed": len(values)}

    @tool("Переставить треки в плейлисте: range_start — откуда, insert_before — куда, length — сколько.")
    async def playlist_reorder(
        self, playlist_id: str, range_start: int, insert_before: int, length: int = 1
    ) -> dict:
        target = as_text(playlist_id, "playlist_id")
        start = to_int(range_start, "range_start", minimum=0)
        before = to_int(insert_before, "insert_before", minimum=0)
        size = to_int(length, "length", default=1, minimum=1)
        await self._run(lambda api: api.playlist_reorder(target, start, before, size))
        return {"status": "ok", "playlist_id": refs.playlist_id(target)}
