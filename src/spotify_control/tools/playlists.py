"""Playlist tools — the bulk of the plugin."""

from __future__ import annotations

from typing import Optional

from astra_plugin_sdk import BadArguments, NotConfigured, tool

from .. import models
from .base import ToolBase, as_text, as_uris, to_int


class ToolsPlaylists(ToolBase):
    @tool("Мои плейлисты Spotify: id, имя, число треков.")
    async def list_playlists(self, limit: int = 20) -> dict:
        size = to_int(limit, "limit", default=20, minimum=1, maximum=50)
        items = await self._run(lambda api: api.playlists(size))
        return {"playlists": items, "count": len(items)}

    @tool("Треки плейлиста по порядку.")
    async def playlist_tracks(self, playlist_id: str, limit: int = 50, offset: int = 0) -> dict:
        target = as_text(playlist_id, "playlist_id")
        size = to_int(limit, "limit", default=50, minimum=1, maximum=100)
        start = to_int(offset, "offset", default=0, minimum=0)
        items = await self._run(lambda api: api.playlist_tracks(target, size, start))
        return {"playlist_id": models.item_id(target), "tracks": items, "count": len(items)}

    @tool("Создать плейлист. public — виден ли он другим; без параметра берётся из настроек.")
    async def playlist_create(
        self, name: str, description: str = "", public: Optional[bool] = None
    ) -> dict:
        title = as_text(name, "name")
        visible = self._settings().public_playlists if public is None else bool(public)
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
        return {"status": "ok", "playlist_id": models.item_id(target)}

    @tool("Добавить треки в плейлист. uris — список ссылок или id; position — место в списке.")
    async def playlist_add_tracks(
        self, playlist_id: str, uris: list[str], position: int = -1
    ) -> dict:
        target = as_text(playlist_id, "playlist_id")
        values = as_uris(uris)
        at = to_int(position, "position", default=-1, minimum=-1)
        await self._run(lambda api: api.playlist_add_tracks(target, values, at))
        return {"status": "ok", "playlist_id": models.item_id(target), "added": len(values)}

    @tool("Убрать треки из плейлиста.")
    async def playlist_remove_tracks(self, playlist_id: str, uris: list[str]) -> dict:
        target = as_text(playlist_id, "playlist_id")
        values = as_uris(uris)
        await self._run(lambda api: api.playlist_remove_tracks(target, values))
        return {"status": "ok", "playlist_id": models.item_id(target), "removed": len(values)}

    @tool("Переставить треки в плейлисте: range_start — откуда, insert_before — куда, length — сколько.")
    async def playlist_reorder(
        self, playlist_id: str, range_start: int, insert_before: int, length: int = 1
    ) -> dict:
        target = as_text(playlist_id, "playlist_id")
        start = to_int(range_start, "range_start", minimum=0)
        before = to_int(insert_before, "insert_before", minimum=0)
        size = to_int(length, "length", default=1, minimum=1)
        await self._run(lambda api: api.playlist_reorder(target, start, before, size))
        return {"status": "ok", "playlist_id": models.item_id(target)}

    @tool("Добавить текущий играющий трек в плейлист. Без playlist_id — в плейлист из настроек.")
    async def playlist_add_current(self, playlist_id: str = "") -> dict:
        target = (playlist_id or "").strip() or self._settings().default_playlist_id
        if not target:
            raise NotConfigured(
                "default_playlist_id",
                "Укажи плейлист или заполни плейлист по умолчанию в настройках",
            )

        def _do(api):
            state = api.now_playing()
            track = state.get("track") or {}
            uri = track.get("uri")
            if not uri:
                raise BadArguments("Сейчас ничего не играет")
            api.playlist_add_tracks(target, [uri])
            return track.get("name", "")

        name = await self._run(_do)
        return {"status": "ok", "added": name, "playlist_id": models.item_id(target)}

    @tool("Включить плейлист. offset — номер трека, с которого начать.")
    async def playlist_play(self, playlist_id: str, offset: int = 0) -> dict:
        target = as_text(playlist_id, "playlist_id")
        at = to_int(offset, "offset", default=0, minimum=0)
        await self._run(lambda api: api.playlist_play(target, at))
        return {"status": "ok", "playlist_id": models.item_id(target)}
