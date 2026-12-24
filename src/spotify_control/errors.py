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


PREMIUM_REQUIRED = "PREMIUM_REQUIRED"
NO_ACTIVE_DEVICE = "NO_ACTIVE_DEVICE"
QUOTA_EXCEEDED = "QUOTA_EXCEEDED"


def reason_of(exc: BaseException) -> str:
    """Spotify's machine-readable reason kept on an error, or an empty string."""
    return getattr(exc, "spotify_reason", "")


def is_no_active_device(exc: BaseException) -> bool:
    """True for Spotify's "no active device" refusal, whatever HTTP status.

    Spotify answers ``403`` for some player commands and ``404`` for others
    (play/pause), so keying off the error class alone misses half of them.
    """
    return reason_of(exc) == NO_ACTIVE_DEVICE


def from_response(
    status: int, payload=None, retry_after: float | None = None
) -> Exception:
    """Map an HTTP status and Spotify error body to a typed plugin error."""
    reason, message = _details(payload)
    if status in (403, 404):
        reason = _canonical_reason(reason, message)
    error = _map_response(status, reason, retry_after)
    if reason:
        # For callers that care; the user still sees Russian text.
        error.spotify_reason = reason
    return error


def _canonical_reason(reason: str, message: str) -> str:
    """Spotify sometimes puts the reason only into the English message."""
    low = message.lower()
    if reason == PREMIUM_REQUIRED or "premium" in low:
        return PREMIUM_REQUIRED
    if reason == NO_ACTIVE_DEVICE or "no active device" in low:
        return NO_ACTIVE_DEVICE
    return reason


def _map_response(status: int, reason: str, retry_after: float | None) -> Exception:
    if status == 401:
        return Unauthorized("Нужно войти в Spotify заново")
    if reason == NO_ACTIVE_DEVICE:
        return BadArguments("Spotify не запущен — открой приложение")
    if reason == PREMIUM_REQUIRED:
        return BadArguments("Это действие требует Premium")
    if status == 403:
        return BadArguments("Spotify отказал в этом действии")
    if status == 404:
        return NotFound("Такой плейлист, трек или устройство не найдены")
    if status == 429:
        text = "Исчерпана квота запросов Spotify" if reason == QUOTA_EXCEEDED else "Слишком много запросов к Spotify"
        return RateLimited(text, retry_after=retry_after or 2.0)
    if status >= 500:
        return Unavailable("Spotify не отвечает")
    return BadArguments(f"Spotify вернул ошибку {status}")
