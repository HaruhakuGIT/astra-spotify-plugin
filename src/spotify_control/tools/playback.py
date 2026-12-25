"""Playback control tools."""

from __future__ import annotations

from typing import Literal, Optional

from astra_plugin_sdk import BadArguments, tool

from .. import models
from .base import ToolBase, to_bool, to_int

PlayKind = Literal["track", "album", "artist", "playlist"]
RepeatMode = Literal["off", "track", "context"]


class ToolsPlayback(ToolBase):
    @tool("Что сейчас играет в Spotify: трек, исполнитель, альбом, позиция, устройство, громкость, шаффл, повтор.")
    async def now_playing(self) -> dict:
        return await self._run(lambda api: api.now_playing())

    @tool(
        "Включить музыку в Spotify. query — что включить словами («Daft Punk», «моя музыка для бега»), "
        "type — что это: track, album, artist или playlist (сначала ищется среди моих плейлистов). "
        "uri — вместо query, если есть ссылка или URI. offset — с какого трека начать альбом или плейлист, с нуля. "
        "Без параметров — продолжить то, что играло («включи музыку»). Если Spotify закрыт, откроет его и дождётся. "
        "Отдельные search, spotify_status и launch_spotify перед этим не нужны."
    )
    async def play(
        self, query: str = "", type: PlayKind = "track", uri: str = "", offset: int = 0
    ) -> dict:
        words, link = (query or "").strip(), (uri or "").strip()
        kind = check_kind(type)
        start = to_int(offset, "offset", default=0, minimum=0)

        def _do(api):
            if link or not words:
                ref = api.play(link, start)
                return {"uri": ref.uri} if ref else None
            item = api.resolve(words, kind)
            api.play(item["uri"], start)
            return models.summary(item, kind)

        started = await self._command(_do)
        if started is None:
            return {"status": "ok", "message": "Продолжаю"}
        return {"status": "ok", "playing": started}

    @tool("Поставить воспроизведение на паузу.")
    async def pause(self) -> dict:
        await self._command(lambda api: api.pause())
        return {"status": "ok", "message": "Пауза"}

    @tool("Следующий трек.")
    async def next_track(self) -> dict:
        await self._command(lambda api: api.next_track())
        return {"status": "ok"}

    @tool("Предыдущий трек.")
    async def prev_track(self) -> dict:
        await self._command(lambda api: api.previous_track())
        return {"status": "ok"}

    @tool("Перемотка трека. position — время вида 1:30, либо position_ms — миллисекунды; 0 — в начало.")
    async def seek(self, position: str = "", position_ms: Optional[int] = None) -> dict:
        ms = models.parse_position(position_ms, position)
        await self._command(lambda api: api.seek(ms))
        return {"status": "ok", "position_ms": ms}

    @tool(
        "Громкость Spotify. percent — точное значение от 0 до 100, "
        "либо change — на сколько изменить: 10 — громче, -10 — тише."
    )
    async def set_volume(self, percent: Optional[int] = None, change: Optional[int] = None) -> dict:
        if (percent is None) == (change is None):
            raise BadArguments("Укажи либо percent, либо change")
        if change is not None:
            delta = to_int(change, "change", minimum=-100, maximum=100)
            value = await self._command(lambda api: api.change_volume(delta))
        else:
            value = to_int(percent, "Громкость", minimum=0, maximum=100)
            await self._command(lambda api: api.volume(value))
        return {"status": "ok", "volume_percent": value}

    @tool(
        "Шаффл и повтор. shuffle — включить или выключить перемешивание; "
        "repeat — off, track (повтор трека) или context (повтор альбома или плейлиста)."
    )
    async def set_play_mode(
        self, shuffle: Optional[bool] = None, repeat: Optional[RepeatMode] = None
    ) -> dict:
        if shuffle is None and repeat is None:
            raise BadArguments("Укажи shuffle или repeat")
        result: dict = {"status": "ok"}
        if shuffle is not None:
            result["shuffle"] = to_bool(shuffle, "shuffle")
        if repeat is not None:
            result["repeat"] = str(repeat).strip().lower()
            if result["repeat"] not in ("off", "track", "context"):
                raise BadArguments("Режим повтора: off, track или context")

        def _do(api):
            if "shuffle" in result:
                api.shuffle(result["shuffle"])
            if "repeat" in result:
                api.repeat(result["repeat"])

        await self._command(_do)
        return result


def check_kind(value: str) -> str:
    kind = str(value or "track").strip().lower()
    if kind not in ("track", "album", "artist", "playlist"):
        raise BadArguments("type: track, album, artist или playlist")
    return kind
