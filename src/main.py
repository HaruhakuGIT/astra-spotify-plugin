"""Music Control для Астры — точка входа плагина."""

from astra_plugin_sdk import Plugin

from spotify_control.tools.devices import ToolsDevices
from spotify_control.tools.library import ToolsLibrary
from spotify_control.tools.playback import ToolsPlayback
from spotify_control.tools.playlists import ToolsPlaylists
from spotify_control.tools.search import ToolsSearch
from spotify_control.tools.service import ToolsService


class SpotifyControl(
    ToolsService,
    ToolsPlayback,
    ToolsDevices,
    ToolsSearch,
    ToolsPlaylists,
    ToolsLibrary,
    Plugin,
):
    """Every tool comes from a mixin; this class only assembles them."""

    def __init__(self) -> None:
        super().__init__()
        self._pending: dict | None = None


if __name__ == "__main__":
    SpotifyControl().run()
