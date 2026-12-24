"""Normalize Spotify API objects into short dicts."""

from __future__ import annotations

from astra_plugin_sdk import BadArguments

_BAD_POSITION = "Не удалось понять позицию — нужен формат 1:30"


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


_BY_KIND = {"track": track, "episode": track, "album": album, "artist": artist, "playlist": playlist}


def search_items(data, kind: str) -> list[dict]:
    """The raw hits of a search; Spotify pads playlist results with nulls."""
    section = (data or {}).get(kind + "s") or {}
    return [item for item in section.get("items") or [] if item]


def summary(item: dict, kind: str) -> dict:
    """One search hit as a short dict."""
    return {"type": kind, **(_BY_KIND[kind](item) or {})}


def artwork(item) -> str:
    """The widest cover of a track, album, artist or playlist."""
    item = item or {}
    images = item.get("images") or (item.get("album") or {}).get("images") or (item.get("show") or {}).get("images")
    return next((str(image["url"]) for image in images or [] if image and image.get("url")), "")


def parse_position(position_ms, position: str = "") -> int:
    """Milliseconds from either an integer or a 1:30 / 1:02:03 string.

    The string wins when both are given.
    """
    text = str(position or "").strip()
    if text:
        try:
            nums = [int(part) for part in text.split(":")]
        except ValueError as exc:
            raise BadArguments(_BAD_POSITION) from exc
        if len(nums) > 3 or min(nums) < 0:
            raise BadArguments(_BAD_POSITION)
        seconds = 0
        for number in nums:
            seconds = seconds * 60 + number
        return seconds * 1000
    if position_ms in (None, ""):
        raise BadArguments("Укажи position вида 1:30 или position_ms")
    try:
        milliseconds = int(position_ms)
    except (TypeError, ValueError) as exc:
        raise BadArguments("position_ms должно быть числом") from exc
    if milliseconds < 0:
        raise BadArguments("Позиция не может быть отрицательной")
    return milliseconds
