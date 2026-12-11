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
import threading
import time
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
    """Spotify refused the code exchange or the refresh."""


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
        raise AuthError("Spotify не отвечает — проверь интернет") from exc
    if response.status_code >= 400:
        raise AuthError("Spotify отказал во входе — начни вход заново")
    try:
        return response.json()
    except ValueError as exc:
        raise AuthError("Spotify вернул непонятный ответ") from exc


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


def run_loopback(
    redirect_uri: str,
    timeout: float = 90.0,
    on_ready: Callable[[], object] | None = None,
) -> dict:
    """Wait for the OAuth redirect on the loopback port and return its query."""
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
            self.server.result = {
                key: values[0] for key, values in urllib.parse.parse_qs(got.query).items()
            }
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

    server = http.server.HTTPServer((host, port), Handler)
    server.done = threading.Event()
    server.result = None
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True
    )
    try:
        thread.start()
        if on_ready is not None:
            on_ready()
        deadline = time.time() + timeout
        while time.time() < deadline and not server.done.is_set():
            server.done.wait(0.5)
        result = server.result
    finally:
        server.shutdown()
        server.server_close()
    if not result:
        raise TimeoutError("браузер не вернул ответ")
    return result
