"""Typed, defensive access to the plugin ``[config]``."""

from __future__ import annotations

from astra_plugin_sdk import NotConfigured

#: Spotify caps ``GET /search`` at 10 results since February 2026.
SEARCH_LIMIT_MAX = 10
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
_REPEAT_MODES = ("off", "track", "context")


class Settings:
    """Read settings without trusting the type the config UI sent."""

    def __init__(self, config: dict | None = None) -> None:
        self._config = config or {}

    # ── primitives ──

    def raw(self, key: str, default=None):
        value = self._config.get(key)
        if value is None or value == "":
            return default
        return value

    def text(self, key: str, default: str = "") -> str:
        return str(self.raw(key, default) or "").strip()

    def integer(self, key: str, default: int, *, minimum=None, maximum=None) -> int:
        try:
            value = int(self.raw(key, default))
        except (TypeError, ValueError):
            return default
        if minimum is not None:
            value = max(minimum, value)
        if maximum is not None:
            value = min(maximum, value)
        return value

    def flag(self, key: str, default: bool = False) -> bool:
        value = self.raw(key, default)
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    # ── named settings ──

    @property
    def client_id(self) -> str:
        value = self.text("client_id")
        if not value:
            raise NotConfigured("client_id", "Впиши Client ID в настройках плагина")
        return value

    @property
    def redirect_uri(self) -> str:
        return self.text("redirect_uri", DEFAULT_REDIRECT_URI)

    @property
    def device_name(self) -> str:
        return self.text("device_name")

    @property
    def device_id(self) -> str:
        return self.text("device_id")

    @property
    def default_playlist_id(self) -> str:
        return self.text("default_playlist_id")

    @property
    def market(self) -> str:
        return self.text("market").upper()

    @property
    def login_timeout(self) -> float:
        return float(self.integer("login_timeout_secs", 90, minimum=30, maximum=300))

    @property
    def search_limit(self) -> int:
        return self.integer("search_limit", SEARCH_LIMIT_MAX, minimum=1, maximum=SEARCH_LIMIT_MAX)

    @property
    def volume(self) -> int | None:
        value = self.raw("default_volume")
        if value is None:
            return None
        try:
            return max(0, min(100, int(value)))
        except (TypeError, ValueError):
            return None

    @property
    def auto_transfer(self) -> bool:
        return self.flag("auto_transfer", True)

    @property
    def auto_launch_spotify(self) -> bool:
        return self.flag("auto_launch_spotify", True)

    @property
    def spotify_path(self) -> str:
        return self.text("spotify_path")

    @property
    def launch_timeout(self) -> float:
        return float(self.integer("launch_timeout_secs", 60, minimum=5, maximum=90))

    @property
    def shuffle(self) -> bool:
        return self.flag("default_shuffle", False)

    @property
    def repeat(self) -> str:
        mode = self.text("default_repeat").lower()
        return mode if mode in _REPEAT_MODES else ""

    @property
    def public_playlists(self) -> bool:
        return self.flag("playlist_public_default", False)

    @property
    def report_playback(self) -> bool:
        return self.flag("report_playback", True)
