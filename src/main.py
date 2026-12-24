"""Music Control для Астры — точка входа плагина."""

import json

from astra_plugin_sdk import Plugin

from spotify_control.music import MusicProvider
from spotify_control.tools.devices import ToolsDevices
from spotify_control.tools.library import ToolsLibrary
from spotify_control.tools.playback import ToolsPlayback
from spotify_control.tools.playlists import ToolsPlaylists
from spotify_control.tools.search import ToolsSearch
from spotify_control.tools.service import ToolsService


class MusicControl(
    MusicProvider,
    ToolsService,
    ToolsPlayback,
    ToolsDevices,
    ToolsSearch,
    ToolsPlaylists,
    ToolsLibrary,
    Plugin,
):
    """Every tool comes from a mixin; this class only assembles them."""

    async def call_tool(self, name: str, arguments_json: str) -> dict:
        """The SDK escapes Cyrillic as ``\\uXXXX``, which only costs the model tokens."""
        response = await super().call_tool(name, arguments_json)
        response["result"] = json.dumps(json.loads(response["result"]), ensure_ascii=False)
        return response


if __name__ == "__main__":
    MusicControl().run()
