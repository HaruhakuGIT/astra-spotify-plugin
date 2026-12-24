"""HTTP to the Spotify Web API: tokens, retries and typed errors."""

from __future__ import annotations

import time
from collections.abc import Callable

import requests
from astra_plugin_sdk import Unavailable

from .errors import QUOTA_EXCEEDED, from_response, reason_of
from .settings import Settings
from .tokens import TokenManager

API_BASE = "https://api.spotify.com/v1"
TIMEOUT = 10
MAX_RETRY_WAIT = 5.0


def _payload(response) -> object:
    try:
        return response.json()
    except ValueError:
        return None


def _retry_after(response) -> float:
    try:
        return max(float(response.headers.get("Retry-After", "1")), 0.5)
    except (TypeError, ValueError):
        return 1.0


class Transport:
    """One HTTP session with one refresh on 401 and one retry on 429/5xx."""

    def __init__(self, settings: Callable[[], Settings], tokens: TokenManager) -> None:
        self._settings = settings
        self._tokens = tokens
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "astra-music-control"

    def request(self, method: str, path: str, params=None, body=None, *, repeatable: bool | None = None):
        """Call the API and return the decoded body, or ``None`` when empty.

        ``repeatable`` says whether sending the call twice is harmless.  After
        a 5xx Spotify may already have carried it out, and a repeated "next"
        would skip two tracks.  By default everything but ``POST`` is.
        """
        if repeatable is None:
            repeatable = method != "POST"
        client_id = self._settings().client_id
        token = self._tokens.access_token(client_id)
        refreshed = retried = False
        while True:
            response = self._send(method, path, params, body, token)
            status = response.status_code
            if status < 400:
                return _payload(response) if status != 204 and response.content else None
            if status == 401 and not refreshed:
                refreshed = True
                token = self._tokens.force_refresh(client_id, token)
                continue
            wait = _retry_after(response)
            error = from_response(status, _payload(response), wait)
            if retried:
                raise error
            if status == 429 and wait <= MAX_RETRY_WAIT and reason_of(error) != QUOTA_EXCEEDED:
                time.sleep(wait)
            elif status >= 500 and repeatable:
                time.sleep(1.0)
            else:
                raise error
            retried = True

    def _send(self, method: str, path: str, params, body, token: str):
        try:
            return self.session.request(
                method,
                API_BASE + path,
                params=params,
                json=body,
                headers={"Authorization": f"Bearer {token}"},
                timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise Unavailable("Spotify не отвечает — проверь интернет") from exc
