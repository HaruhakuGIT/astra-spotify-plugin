"""Normalize Spotify API objects into short dicts."""

from __future__ import annotations

from astra_plugin_sdk import BadArguments


def _names(items) -> str:
    return ", ".join(str(a.get("name", "")) for a in (items or []) if a)


def track(data) -> dict | None:
    if not data:
        return None
    show = data.get("show") or {}
    return {
        "uri": data.get("uri", ""),
        "name": data.get("name", ""),
        "artists": _names(data.get("artists")) or show.get("name", ""),
        "album": (data.get("album") or {}).get("name", "")
        or show.get("publisher", "")
        or show.get("name", ""),
        "duration_ms": data.get("duration_ms", 0),
        "type": data.get("type", "track"),
    }


def album(data) -> dict | None:
    if not data:
        return None
    return {
        "uri": data.get("uri", ""),
        "name": data.get("name", ""),
        "artists": _names(data.get("artists")),
        "release_date": data.get("release_date", ""),
        "total_tracks": data.get("total_tracks", 0),
    }


def artist(data) -> dict | None:
    if not data:
        return None
    return {
        "uri": data.get("uri", ""),
        "name": data.get("name", ""),
        "followers": (data.get("followers") or {}).get("total", 0),
    }


def playlist(data) -> dict | None:
    if not data:
        return None
    tracks = data.get("tracks") or data.get("items") or {}
    return {
        "id": data.get("id", ""),
        "uri": data.get("uri", ""),
        "name": data.get("name", ""),
        "tracks": tracks.get("total", 0),
        "public": data.get("public"),
        "owner": (data.get("owner") or {}).get("display_name", ""),
    }


def device(data) -> dict | None:
    if not data:
        return None
    return {
        "id": data.get("id", ""),
        "name": data.get("name", ""),
        "type": data.get("type", ""),
        "active": bool(data.get("is_active")),
        "restricted": bool(data.get("is_restricted")),
        "supports_volume": bool(data.get("supports_volume")),
        "volume_percent": data.get("volume_percent"),
    }


def search_results(data, kind: str) -> list[dict]:
    section = (data or {}).get(kind + "s") or {}
    out: list[dict] = []
    for item in section.get("items", []) or []:
        if not item:
            continue
        if kind == "track":
            out.append({"type": "track", **(track(item) or {})})
        elif kind == "album":
            out.append({"type": "album", **(album(item) or {})})
        elif kind == "artist":
            out.append({"type": "artist", **(artist(item) or {})})
        elif kind == "playlist":
            out.append({"type": "playlist", **(playlist(item) or {})})
    return out


def to_uri(value: str) -> str:
    """A track URI from a full URI or a bare id."""
    value = (value or "").strip()
    if value.startswith("spotify:"):
        return value
    return f"spotify:track:{value}"


def playlist_uri(value: str) -> str:
    value = (value or "").strip()
    if value.startswith("spotify:"):
        return value
    return f"spotify:playlist:{value}"


def context_uri(value: str) -> str:
    value = (value or "").strip()
    if value.startswith("spotify:"):
        return value
    return f"spotify:playlist:{value}"


def item_id(value: str) -> str:
    return (value or "").strip().rsplit(":", 1)[-1]


def parse_position(position_ms, position: str) -> int:
    """Milliseconds from either an integer or a 1:30 / 1:02:03 string."""
    if position_ms not in (None, ""):
        try:
            milliseconds = int(position_ms)
        except (TypeError, ValueError) as exc:
            raise BadArguments("position_ms должно быть числом") from exc
        if milliseconds > 0:
            return milliseconds
    text = (position or "").strip()
    if not text:
        raise BadArguments("Укажи position_ms или position вида 1:30")
    parts = text.split(":")
    try:
        nums = [int(part) for part in parts]
    except ValueError as exc:
        raise BadArguments("Не поняла позицию — нужен формат 1:30") from exc
    if len(nums) == 1:
        return nums[0] * 1000
    if len(nums) == 2:
        return (nums[0] * 60 + nums[1]) * 1000
    if len(nums) == 3:
        return (nums[0] * 3600 + nums[1] * 60 + nums[2]) * 1000
    raise BadArguments("Не поняла позицию — нужен формат 1:30")
