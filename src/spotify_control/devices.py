"""Which Spotify device to play on, and how to make it the active one."""

from __future__ import annotations

import socket
import time
from collections.abc import Callable

from astra_plugin_sdk import BadArguments, NotFound, PluginError

from . import models
from .errors import PREMIUM_REQUIRED, reason_of
from .launcher import SpotifyLauncher
from .settings import Settings
from .transport import Transport

TRANSFER_VERIFY_SECS = 6.0
#: Shorter while Spotify starts: a refused device is simply tried again.
LAUNCH_VERIFY_SECS = 2.0
TRANSFER_POLL_SECS = 0.5


def _name(item: dict) -> str:
    return (item.get("name") or "").strip().lower()


def _available(item: dict) -> bool:
    return bool(item.get("id")) and not item.get("restricted")


def _is_computer(item: dict) -> bool:
    return (item.get("type") or "").strip().lower() == "computer"


def _by_name(devices: list[dict], name: str) -> dict | None:
    """An exact name first, then a name containing it."""
    exact = next((item for item in devices if _name(item) == name), None)
    return exact or next((item for item in devices if name in _name(item)), None)


class Devices:
    """Finds the user's computer among Spotify devices and hands it playback."""

    def __init__(
        self, transport: Transport, settings: Callable[[], Settings], launcher: SpotifyLauncher
    ) -> None:
        self._transport = transport
        self._settings = settings
        self._launcher = launcher

    # ── reading ──

    def list(self) -> list[dict]:
        data = self._transport.request("GET", "/me/player/devices") or {}
        return [models.device(item) for item in data.get("devices") or [] if item]

    def find(self, query: str = "") -> dict:
        """The device named by the user, or the configured one."""
        devices = self.list()
        text = (query or "").strip()
        if text:
            target = next((item for item in devices if item.get("id") == text), None) or _by_name(devices, text.lower())
        else:
            target = self.configured(devices)
        if target is None or not target.get("id"):
            raise NotFound("Такое устройство не найдено — открой Spotify и проверь вход")
        return target

    def configured(self, devices: list[dict]) -> dict | None:
        """Find the desktop: explicit id/name first, then auto-detect.

        A saved name or id that no longer matches must not disable the plugin,
        so it falls through to auto-detection.
        """
        settings = self._settings()
        if settings.device_id:
            for item in devices:
                if item.get("id") == settings.device_id:
                    return item
        if settings.device_name:
            found = _by_name(devices, settings.device_name.lower())
            if found is not None:
                return found
        return self._detect(devices)

    def is_local(self, device: dict) -> bool:
        """Whether ``device`` is the Spotify client on this very computer."""
        settings = self._settings()
        if not device or not _is_computer(device):
            return False
        names = {socket.gethostname().strip().lower(), settings.device_name.lower()} - {""}
        return _name(device) in names or bool(settings.device_id and device.get("id") == settings.device_id)

    def _detect(self, devices: list[dict]) -> dict | None:
        usable = [item for item in devices if _available(item)]
        host = socket.gethostname().strip().lower()
        if host:
            found = _by_name(usable, host)
            if found is not None:
                return found
        # Active first: ``sorted`` is stable, so the rest keep Spotify's order.
        ranked = sorted(usable, key=lambda item: not item.get("active"))
        computer = next((item for item in ranked if _is_computer(item)), None)
        if computer is not None:
            return computer
        if ranked and ranked[0].get("active"):
            return ranked[0]
        # A lone phone or home audio device is not a substitute for the local
        # computer when auto-launch is on: choosing it would silently skip the
        # launch and play somewhere the user did not ask for.
        if len(usable) == 1 and not self._settings().auto_launch_spotify:
            return usable[0]
        return None

    # ── switching ──

    def transfer(self, device_id: str, play: bool | None = None) -> None:
        body: dict = {"device_ids": [device_id]}
        if play is not None:
            body["play"] = bool(play)
        self._transport.request("PUT", "/me/player", body=body)

    def ensure(self, *, allow_launch: bool = False) -> bool:
        """Move playback to the configured device when nothing is active.

        With ``allow_launch``, a closed local Spotify is started and awaited
        before giving up.  An active phone or home audio device is never
        interrupted.  Returns whether a device was activated.
        """
        settings = self._settings()
        if not settings.auto_transfer:
            return False
        try:
            devices = self.list()
        except PluginError:
            return False
        if any(item.get("active") for item in devices):
            return False

        target = self.configured(devices)
        if target and _available(target) and self.activate(target):
            return True
        if not (allow_launch and settings.auto_launch_spotify):
            return False
        self._launcher.ensure_ready(
            self.list,
            self.configured,
            activate=lambda item: self.activate(item, LAUNCH_VERIFY_SECS),
            exe_path=settings.spotify_path,
            timeout=settings.launch_timeout,
        )
        return True

    def launch(self) -> dict:
        """Open Spotify on this computer and return its device once it is ready.

        Answering earlier would be a trap: the assistant looks at the still
        empty device list and gives up.  Whatever already plays elsewhere is
        left alone.
        """
        settings = self._settings()

        def ready(device: dict) -> bool:
            if device.get("active") or not settings.auto_transfer:
                return True
            if any(item.get("active") for item in self.list()):
                return True
            try:
                return self.activate(device, LAUNCH_VERIFY_SECS)
            except BadArguments:
                return True  # no Premium: it is open, which is all that was asked

        return self._launcher.ensure_ready(
            self.list,
            self._local,
            activate=ready,
            exe_path=settings.spotify_path,
            timeout=settings.launch_timeout,
        )

    def _local(self, devices: list[dict]) -> dict | None:
        """This computer, never a phone that happens to be playing."""
        computers = [item for item in devices if _available(item) and _is_computer(item)]
        return next((item for item in computers if self.is_local(item)), None) or next(iter(computers), None)

    def activate(self, device: dict, verify_secs: float | None = None) -> bool:
        """Transfer playback and check that the device really took it.

        A ``204`` from the transfer endpoint is not proof: Spotify returns it
        for devices that have already gone away.
        """
        try:
            self.transfer(device["id"], play=False)
        except (BadArguments, NotFound) as exc:
            if reason_of(exc) == PREMIUM_REQUIRED:
                raise  # no amount of waiting will help
            return False
        deadline = time.monotonic() + (TRANSFER_VERIFY_SECS if verify_secs is None else verify_secs)
        while True:
            player = self._transport.request("GET", "/me/player") or {}
            if (player.get("device") or {}).get("id") == device["id"]:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(TRANSFER_POLL_SECS)
