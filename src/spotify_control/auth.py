"""OAuth 2.0 Authorization Code + PKCE for Spotify.

Public client only: no client secret. The loopback server catches the
redirect; if the port is taken the caller falls back to pasting the redirect
URL by hand. ``on_ready`` runs only after the server is bound, so the browser
cannot race the socket.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import secrets
import socket
import threading
import urllib.parse
from collections.abc import Callable

import requests

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"

SCOPES = [
    "user-read-playback-state",
    "user-modify-playback-state",
    "playlist-read-private",
    "playlist-read-collaborative",
    "playlist-modify-private",
    "playlist-modify-public",
    "user-library-read",
    "user-library-modify",
    "user-read-private",
]


class AuthError(Exception):
    """The token endpoint did not return tokens."""


class AuthRejected(AuthError):
    """``invalid_grant``: the code or refresh token is dead for good."""


class AuthClientInvalid(AuthError):
    """``invalid_client``: Spotify does not know this Client ID."""


class AuthUnavailable(AuthError):
    """Network trouble or a Spotify outage; the saved tokens are still good."""


class PortBusy(Exception):
    """Another program already listens on the loopback port."""


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def generate_pkce() -> tuple[str, str]:
    verifier = _b64(secrets.token_bytes(64))
    challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
    return verifier, challenge


def build_authorize_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "state": state,
        "scope": " ".join(SCOPES),
    }
    return AUTHORIZE_URL + "?" + urllib.parse.urlencode(params)


def _token_request(data: dict) -> dict:
    try:
        response = requests.post(TOKEN_URL, data=data, timeout=15)
    except requests.RequestException as exc:
        raise AuthUnavailable("Spotify не отвечает — проверь интернет") from exc
    status = response.status_code
    if status >= 500 or status == 429:
        raise AuthUnavailable("Spotify временно недоступен — попробуй чуть позже")
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if status >= 400:
        reason = payload.get("error") if isinstance(payload, dict) else None
        if reason == "invalid_grant":
            raise AuthRejected("Spotify отказал во входе — начни вход заново")
        if reason == "invalid_client":
            raise AuthClientInvalid("Spotify не знает такой Client ID — проверь его в настройках")
        raise AuthError(f"Spotify отказал во входе (ошибка {status})")
    if not isinstance(payload, dict) or not payload.get("access_token"):
        # A captive portal answers 200 with its own HTML page.
        raise AuthUnavailable("Spotify вернул непонятный ответ")
    return payload


def exchange_code(client_id: str, redirect_uri: str, code: str, verifier: str) -> dict:
    return _token_request({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": client_id,
        "code_verifier": verifier,
    })


def refresh_tokens(client_id: str, refresh_token: str) -> dict:
    return _token_request({
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": client_id,
    })


class _LoopbackServer(http.server.HTTPServer):
    """A server that refuses to share its port.

    ``HTTPServer`` sets ``SO_REUSEADDR``, which on Windows lets two programs
    bind one port: the redirect then lands in the other one and sign-in hangs.
    """

    allow_reuse_address = False

    def __init__(self, address, handler) -> None:
        self.done = threading.Event()
        self.result: dict | None = None
        super().__init__(address, handler)

    def server_bind(self) -> None:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


def run_loopback(
    redirect_uri: str,
    timeout: float = 90.0,
    on_ready: Callable[[], object] | None = None,
    *,
    state: str | None = None,
) -> dict:
    """Wait for the OAuth redirect on the loopback port and return its query.

    With ``state``, a request carrying a different one is refused and the wait
    goes on, so a stray page cannot end the sign-in.
    """
    parsed = urllib.parse.urlparse(redirect_uri)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8888
    path = parsed.path or "/callback"

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got = urllib.parse.urlparse(self.path)
            if got.path != path:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            query = {key: values[0] for key, values in urllib.parse.parse_qs(got.query).items()}
            if state is not None and query.get("state") != state:
                self.send_response(400)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.server.result = query
            body = (
                "<!doctype html><html lang='ru'><meta charset='utf-8'>"
                "<title>Астра</title><body style='font-family:sans-serif;padding:40px'>"
                "<h2>Готово</h2><p>Можно закрыть вкладку и вернуться в Астру.</p>"
                "</body></html>"
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.server.done.set()

        def log_message(self, *args):
            pass

    try:
        server = _LoopbackServer((host, port), Handler)
    except OSError as exc:
        raise PortBusy(f"порт {port} занят") from exc
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True
    )
    try:
        thread.start()
        if on_ready is not None:
            on_ready()
        server.done.wait(timeout)
        result = server.result
    finally:
        server.shutdown()
        server.server_close()
    if not result:
        raise TimeoutError("браузер не вернул ответ")
    return result
