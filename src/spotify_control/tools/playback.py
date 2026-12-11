"""Playback control tools."""

from __future__ import annotations

from astra_plugin_sdk import BadArguments, NotFound, tool

from ..models import parse_position
from .base import ToolBase, to_int


class ToolsPlayback(ToolBase):
    @tool("Что сейчас играет в Spotify: трек, исполнитель, альбом, позиция, устройство, громкость, шаффл, повтор.")
    async def now_playing(self) -> dict:
        return await self._run(lambda api: api.now_playing())

    @tool("Включить или продолжить воспроизведение. uri — конкретный трек, context_uri — плейлист или альбом.")
    async def play(self, uri: str = "", context_uri: str = "") -> dict:
        await self._run(lambda api: api.play(uri=uri, context_uri=context_uri))
        return {"status": "ok", "message": "Играю"}

    @tool("Поставить воспроизведение на паузу.")
    async def pause(self) -> dict:
        await self._run(lambda api: api.pause())
        return {"status": "ok", "message": "Пауза"}

    @tool("Следующий трек.")
    async def next_track(self) -> dict:
        await self._run(lambda api: api.next_track())
        return {"status": "ok"}

    @tool("Предыдущий трек.")
    async def prev_track(self) -> dict:
        await self._run(lambda api: api.previous_track())
        return {"status": "ok"}

    @tool("Перемотка трека. position_ms — миллисекунды, либо position строкой вида 1:30.")
    async def seek(self, position_ms: int = 0, position: str = "") -> dict:
        ms = parse_position(position_ms, position)
        await self._run(lambda api: api.seek(ms))
        return {"status": "ok", "position_ms": ms}

    @tool("Громкость плеера Spotify в процентах, от 0 до 100.")
    async def set_volume(self, percent: int) -> dict:
        value = to_int(percent, "Громкость", minimum=0, maximum=100)
        await self._run(lambda api: api.volume(value))
        return {"status": "ok", "volume_percent": value}

    @tool("Включить или выключить шаффл.")
    async def set_shuffle(self, on: bool) -> dict:
        if isinstance(on, str):
            on = on.strip().lower() in {"1", "true", "yes", "on"}
        await self._run(lambda api: api.shuffle(bool(on)))
        return {"status": "ok", "shuffle": bool(on)}

    @tool("Режим повтора: off, track или context.")
    async def set_repeat(self, mode: str) -> dict:
        value = (mode or "").strip().lower()
        if value not in ("off", "track", "context"):
            raise BadArguments("Режим повтора: off, track или context")
        await self._run(lambda api: api.repeat(value))
        return {"status": "ok", "repeat": value}

    @tool("Перевести воспроизведение на другое устройство Spotify — по имени или id. Без параметра — на устройство из настроек.")
    async def transfer(self, device: str = "") -> dict:
        query = (device or "").strip()

        def _do(api):
            devices = api.devices()
            if query:
                low = query.lower()
                target = None
                for item in devices:
                    if item.get("id") == query or (item.get("name") or "").lower() == low:
                        target = item
                        break
                if target is None:
                    for item in devices:
                        if low in (item.get("name") or "").lower():
                            target = item
                            break
            else:
                target = api.configured_device(devices)
            if target is None or not target.get("id"):
                raise NotFound("Не нашла такое устройство — открой Spotify и проверь вход")
            api.transfer(target["id"])
            return target

        target = await self._run(_do)
        return {"status": "ok", "device": target.get("name", ""), "device_id": target.get("id", "")}

    @tool("Запустить Spotify на этом компьютере, если он выключен.")
    async def launch_spotify(self) -> dict:
        return await self._run(lambda api: api.launch_spotify())
