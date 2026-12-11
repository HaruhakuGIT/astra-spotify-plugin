"""Turn Spotify Web API failures into the SDK error taxonomy, in Russian."""

from __future__ import annotations

from astra_plugin_sdk import (
    BadArguments,
    NotFound,
    RateLimited,
    Unauthorized,
    Unavailable,
)


def _details(payload) -> tuple[str, str]:
    if not isinstance(payload, dict):
        return "", ""
    error = payload.get("error")
    if isinstance(error, dict):
        return str(error.get("reason") or ""), str(error.get("message") or "")
    if isinstance(error, str):
        return "", error
    return "", ""


def from_response(
    status: int, payload=None, retry_after: float | None = None
) -> Exception:
    """Map an HTTP status and Spotify error body to a typed plugin error."""
    reason, message = _details(payload)
    error = _map_response(status, message, reason, retry_after)
    if reason:
        # Keep Spotify's machine-readable reason for callers that care
        # (for example NO_ACTIVE_DEVICE).  The user still sees Russian text.
        error.spotify_reason = reason
    return error


def _map_response(
    status: int, message: str, reason: str, retry_after: float | None
) -> Exception:
    low = message.lower()

    if status == 401:
        return Unauthorized("Нужно войти в Spotify заново")
    if status == 403:
        if reason == "PREMIUM_REQUIRED" or "premium" in low:
            return BadArguments("Это действие требует Premium")
        if reason == "NO_ACTIVE_DEVICE" or "no active device" in low:
            return BadArguments("Spotify не запущен — открой приложение")
        return BadArguments("Spotify отказал в этом действии")
    if status == 404:
        if reason == "NO_ACTIVE_DEVICE" or "no active device" in low:
            return BadArguments("Spotify не запущен — открой приложение")
        return NotFound("Не нашла такой плейлист, трек или устройство")
    if status == 429:
        return RateLimited("Слишком много запросов к Spotify", retry_after=retry_after or 2.0)
    if status >= 500:
        return Unavailable("Spotify не отвечает")
    return BadArguments(f"Spotify вернул ошибку {status}")


def is_no_active_device(exc: BaseException) -> bool:
    """True for Spotify's "no active device" refusal, whatever HTTP status.

    Spotify answers ``403 NO_ACTIVE_DEVICE`` for some player commands and
    ``404 NO_ACTIVE_DEVICE`` for others (play/pause), so keying off the error
    class alone misses half of them.
    """
    if getattr(exc, "spotify_reason", "") == "NO_ACTIVE_DEVICE":
        return True
    text = str(exc).lower()
    return (
        "no active device" in text
        or "not active" in text
        or "не запущен" in text
        or "нет активного устройства" in text
    )
