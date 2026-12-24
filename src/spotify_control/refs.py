"""Spotify references: links, URIs and bare ids brought to one shape."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

from astra_plugin_sdk import BadArguments

KINDS = ("track", "episode", "album", "artist", "playlist", "show")
CONTEXT_KINDS = ("album", "artist", "playlist", "show")
_LINK_HOSTS = ("open.spotify.com", "play.spotify.com")
_ID = re.compile(r"[A-Za-z0-9]+")


@dataclass(frozen=True)
class Ref:
    """One Spotify object: what it is and its id."""

    kind: str
    id: str

    @property
    def uri(self) -> str:
        return f"spotify:{self.kind}:{self.id}"

    @property
    def is_context(self) -> bool:
        """Played as a whole (``context_uri``) rather than as a single item."""
        return self.kind in CONTEXT_KINDS


def parse(value: str, default_kind: str = "track") -> Ref:
    """Read a share link, a ``spotify:`` URI or a bare id.

    A bare id does not say what it names, so it gets ``default_kind``.
    """
    text = (value or "").strip()
    low = text.lower()
    if low.startswith("spotify:"):
        parts = text.split(":")[1:]
        if len(parts) >= 2 and parts[0].lower() == "local":
            return Ref("local", ":".join(parts[1:]))
    elif "spotify.com/" in low:
        parsed = urllib.parse.urlparse(text if "://" in text else "https://" + text)
        if (parsed.hostname or "") not in _LINK_HOSTS:
            raise _bad(text)
        parts = [part for part in parsed.path.split("/") if part]
    elif _ID.fullmatch(text):
        return Ref(default_kind, text)
    else:
        raise _bad(text)
    # The last pair names the object: links may start with a locale
    # (/intl-ru/track/…), old URIs with an owner (spotify:user:me:playlist:…).
    if len(parts) >= 2 and parts[-2].lower() in KINDS and _ID.fullmatch(parts[-1]):
        return Ref(parts[-2].lower(), parts[-1])
    raise _bad(text)


def playlist_id(value: str) -> str:
    """The id of a playlist; a link to anything else is refused."""
    ref = parse(value, "playlist")
    if ref.kind != "playlist":
        raise BadArguments("Это ссылка не на плейлист")
    return ref.id


def item_uri(value: str) -> str:
    """The URI of something that fits a queue or a playlist."""
    ref = parse(value, "track")
    if ref.is_context:
        raise BadArguments("Нужна ссылка на трек, а не на альбом, исполнителя или плейлист")
    return ref.uri


def _bad(text: str) -> BadArguments:
    return BadArguments(f"Не похоже на ссылку Spotify: {text[:80] or 'пусто'}")
