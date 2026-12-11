"""Device and queue tools."""

from __future__ import annotations

from astra_plugin_sdk import tool

from .base import ToolBase, as_text


class ToolsDevices(ToolBase):
    @tool("Список устройств Spotify: id, имя, тип, активное.")
    async def list_devices(self) -> dict:
        devices = await self._run(lambda api: api.devices())
        return {"devices": devices, "count": len(devices)}

    @tool("Очередь Spotify: что играет сейчас и что будет дальше.")
    async def get_queue(self) -> dict:
        return await self._run(lambda api: api.queue())

    @tool("Добавить трек в очередь воспроизведения. uri — ссылка вида spotify:track:... или id.")
    async def queue_add(self, uri: str) -> dict:
        target = as_text(uri, "uri")
        await self._run(lambda api: api.queue_add(target))
        return {"status": "ok", "queued": target}
