"""Fakes shared by the tests: no network, no Spotify, no real token file."""

from contextlib import contextmanager
from unittest import mock

import requests
from astra_plugin_sdk.testing import Harness

from main import MusicControl
from spotify_control import tokens
from spotify_control.client import SpotifyClient
from spotify_control.settings import Settings


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.content = b"x" if payload is not None else b""

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeTokens:
    def __init__(self, signed_in=True):
        self.signed_in = signed_in

    def access_token(self, client_id):
        return "access"

    def force_refresh(self, client_id, rejected=""):
        return "new-access"

    def has_tokens(self):
        return self.signed_in

    def scopes(self):
        return []

    def clear(self):
        self.signed_in = False


class FakeSpotify:
    """A session answering by ``(method, path)``; unknown calls get a 204."""

    def __init__(self, routes=None):
        self.routes = dict(routes or {})
        self.calls = []

    def request(self, method, url, params=None, json=None, **_):
        path = url.split("/v1", 1)[1]
        self.calls.append((method, path, params, json))
        answer = self.routes.get((method, path))
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, requests.RequestException):
            raise answer
        if isinstance(answer, FakeResponse):
            return answer
        return FakeResponse(204) if answer is None else FakeResponse(200, answer)

    def sent(self, method, path=None):
        return [call for call in self.calls if call[0] == method and path in (None, call[1])]


ACTIVE = {("GET", "/me/player/devices"): {"devices": [{"id": "pc", "name": "PC", "type": "Computer", "is_active": True}]}}


def make_client(routes=None, *, launcher=None, **config):
    client = SpotifyClient(lambda: Settings({"client_id": "cid", **config}), FakeTokens(), launcher or mock.Mock())
    client.transport.session = FakeSpotify({**ACTIVE, **(routes or {})})
    return client


@contextmanager
def plugin(routes=None, *, signed_in=True, **config):
    """The whole plugin behind the SDK harness; yields ``(harness, spotify)``."""
    with mock.patch.object(tokens, "_manager", FakeTokens(signed_in)):
        control = MusicControl()
        spotify = FakeSpotify({**ACTIVE, **(routes or {})})
        control._spotify.transport.session = spotify
        with Harness(control).with_config({"client_id": "cid", **config}) as harness:
            yield harness, spotify
