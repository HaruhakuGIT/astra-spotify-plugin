"""Device and queue tools."""

from __future__ import annotations

from astra_plugin_sdk import BadArguments, tool

from .. import models, refs
from .base import ToolBase


class ToolsDevices(ToolBase):
    @tool("Список устройств Spotify: id, имя, тип, активное.")
    async def list_devices(self) -> dict:
        devices = await self._run(lambda api: api.devices.list())
        return {"devices": devices, "count": len(devices), **self._idle_note(devices)}

    @tool(
        "Перевести воспроизведение на другое устройство Spotify — по имени или id. "
        "Без параметра — на устройство из настроек."
    )
    async def transfer(self, device: str = "") -> dict:
        def _do(api):
            target = api.devices.find(device)
            api.devices.transfer(target["id"])
            return target

        target = await self._command(_do)
        return {"status": "ok", "device": target.get("name", ""), "device_id": target.get("id", "")}

    @tool(
        "Открыть Spotify на этом компьютере и дождаться, пока он будет готов (до минуты). Музыку не включает. "
        "Чтобы включить музыку, сразу вызывай play: он сам откроет Spotify и дождётся."
    )
    async def launch_spotify(self) -> dict:
        return await self._command(lambda api: api.launch_spotify())

    @tool("Очередь Spotify: что играет сейчас и что будет дальше.")
    async def get_queue(self) -> dict:
        return await self._run(lambda api: api.queue())

    @tool("Добавить трек в очередь воспроизведения. query — название словами, либо uri — ссылка или id.")
    async def queue_add(self, query: str = "", uri: str = "") -> dict:
        words, link = (query or "").strip(), (uri or "").strip()
        if not words and not link:
            raise BadArguments("Укажи query или uri")

        def _do(api):
            if link:
                queued = {"uri": refs.item_uri(link)}
            else:
                queued = models.summary(api.resolve(words, "track"), "track")
            api.queue_add(queued["uri"])
            return queued

        return {"status": "ok", "queued": await self._command(_do)}
