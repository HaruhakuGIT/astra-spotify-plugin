"""Start the desktop Spotify client when a playback command needs a device.

The Spotify Web API cannot wake a closed client.  This module fills that gap on
Windows: it finds an installed Spotify (classic installer or Microsoft Store),
starts it detached, and waits for the computer to appear in ``/me/player/devices``.

Nothing here talks to Spotify by itself — the caller passes callables, so the
launcher stays testable and does not depend on the HTTP client.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from astra_plugin_sdk import RateLimited, Unavailable

SPOTIFY_IMAGE = "Spotify.exe"
STORE_PACKAGE = "SpotifyAB.SpotifyMusic_zpdnekdrzrea0"
STORE_AUMID = f"{STORE_PACKAGE}!Spotify"

POLL_INTERVAL = 1.5
RUNNING_CACHE_SECS = 3.0
LAUNCH_COOLDOWN_SECS = 30.0
STORE_MIN_TIMEOUT = 60.0

TargetKind = str


@dataclass(frozen=True)
class LaunchTarget:
    """Something that can be started: an exe, the Store app, or the protocol."""

    kind: TargetKind
    value: str
    label: str


def exe_from_command(command: str) -> str:
    """Return the executable path from a Windows shell command string."""
    text = (command or "").strip()
    if not text:
        return ""
    if text.startswith('"'):
        end = text.find('"', 1)
        return text[1:end] if end > 0 else ""
    end = text.lower().find(".exe")
    if end > 0:  # an unquoted path may contain spaces
        return text[: end + 4]
    return text.split(" ", 1)[0]


class SpotifyLauncher:
    """Find, start and wait for the local Spotify desktop client."""

    def __init__(
        self,
        *,
        platform: str | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        run: Callable[..., object] | None = None,
        popen: Callable[..., object] | None = None,
        startfile: Callable[[str], object] | None = None,
    ) -> None:
        self._platform = sys.platform if platform is None else platform
        self._clock = clock
        self._sleep = sleep
        self._run = run or subprocess.run
        self._popen = popen or subprocess.Popen
        self._startfile = startfile if startfile is not None else getattr(os, "startfile", None)
        self._lock = threading.RLock()
        self._running = False
        self._running_at = float("-inf")
        self._last_launch = float("-inf")
        self._last_error = ""

    # ── process state ──

    def is_running(self, *, fresh: bool = False) -> bool:
        """Whether ``Spotify.exe`` is in the process list (cached for a moment)."""
        now = self._clock()
        if not fresh and now - self._running_at < RUNNING_CACHE_SECS:
            return self._running
        self._running = self._probe_running()
        self._running_at = now
        return self._running

    def _probe_running(self) -> bool:
        if self._platform != "win32":
            return False
        try:
            completed = self._run(
                ["tasklist", "/FI", f"IMAGENAME eq {SPOTIFY_IMAGE}", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=self._hidden_flags(),
            )
        except (OSError, subprocess.SubprocessError):
            return False
        output = str(getattr(completed, "stdout", "") or "")
        return SPOTIFY_IMAGE.lower() in output.lower()

    # ── installation discovery ──

    def find_target(self, configured_path: str = "") -> LaunchTarget | None:
        """Find an installed Spotify, preferring the user's explicit path."""
        for candidate in self._configured_candidates(configured_path):
            target = self._target_for_exe(candidate)
            if target is not None:
                return target

        target = self._registry_target()
        if target is not None:
            return target

        for candidate in self._known_candidates():
            target = self._target_for_exe(candidate)
            if target is not None:
                return target

        if self._store_installed():
            return LaunchTarget("store", STORE_AUMID, "Microsoft Store")
        return None

    def _configured_candidates(self, configured_path: str) -> list[str]:
        text = (configured_path or "").strip().strip('"')
        if not text:
            return []
        expanded = os.path.expandvars(os.path.expanduser(text))
        if os.path.isdir(expanded):
            return [os.path.join(expanded, SPOTIFY_IMAGE)]
        return [expanded]

    def _target_for_exe(self, path: str) -> LaunchTarget | None:
        path = os.path.expandvars(os.path.expanduser((path or "").strip().strip('"')))
        if not path:
            return None
        if "windowsapps" in path.lower():
            # A real file under WindowsApps cannot be started directly.  The
            # package family is the supported way in.
            if self._store_installed():
                return LaunchTarget("store", STORE_AUMID, "Microsoft Store")
            return None
        if os.path.isfile(path):
            return LaunchTarget("exe", path, path)
        return None

    def _registry_target(self) -> LaunchTarget | None:
        if self._platform != "win32":
            return None
        try:
            import winreg
        except ImportError:  # pragma: no cover - Windows always has winreg
            return None

        locations = (
            (winreg.HKEY_CURRENT_USER, r"Software\Classes\spotify\shell\open\command"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Classes\spotify\shell\open\command"),
        )
        for root, key_path in locations:
            try:
                with winreg.OpenKey(root, key_path) as key:
                    value, _ = winreg.QueryValueEx(key, "")
            except OSError:
                continue
            target = self._target_for_exe(exe_from_command(str(value)))
            if target is not None:
                return target
        return None

    @staticmethod
    def _known_candidates() -> list[str]:
        candidates: list[str] = []
        appdata = os.environ.get("APPDATA")
        local = os.environ.get("LOCALAPPDATA")
        program_files = os.environ.get("PROGRAMFILES")
        program_files_x86 = os.environ.get("PROGRAMFILES(X86)")

        if appdata:
            candidates.append(os.path.join(appdata, "Spotify", SPOTIFY_IMAGE))
        if local:
            candidates.append(os.path.join(local, "Microsoft", "WindowsApps", SPOTIFY_IMAGE))
            candidates.append(os.path.join(local, "Programs", "Spotify", SPOTIFY_IMAGE))
        for base in (program_files, program_files_x86):
            if base:
                candidates.append(os.path.join(base, "Spotify", SPOTIFY_IMAGE))
        return candidates

    @staticmethod
    def _store_installed() -> bool:
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            return False
        return os.path.isdir(os.path.join(local, "Packages", STORE_PACKAGE))

    # ── starting ──

    def launch(self, target: LaunchTarget) -> bool:
        """Start ``target``; return False (and keep the reason) on failure."""
        if self._platform != "win32":
            self._last_error = "плагин работает только на Windows"
            return False
        try:
            if target.kind == "exe":
                self._popen(
                    [target.value, "--minimized"],
                    cwd=os.path.dirname(target.value) or None,
                    close_fds=True,
                    creationflags=self._spawn_flags(),
                )
            elif target.kind == "store":
                self._popen(
                    ["explorer.exe", f"shell:AppsFolder\\{STORE_AUMID}"],
                    close_fds=True,
                    creationflags=self._spawn_flags(),
                )
            elif target.kind == "protocol":
                if self._startfile is None:
                    self._last_error = "Windows не умеет открывать ссылки spotify:"
                    return False
                self._startfile("spotify:")
            else:
                self._last_error = f"неизвестный способ запуска: {target.kind}"
                return False
        except (OSError, ValueError) as exc:
            self._last_error = str(exc)
            return False
        self._last_launch = self._clock()
        self._running_at = float("-inf")
        return True

    def launch_now(self, configured_path: str = "") -> dict:
        """Explicit launch for the ``launch_spotify`` tool."""
        with self._lock:
            if self.is_running(fresh=True):
                return {"already_running": True, "target": None}
            target = self.find_target(configured_path)
            if target is None:
                raise Unavailable(
                    "Spotify не запущен и не найден на этом компьютере. "
                    "Установи Spotify или укажи путь к Spotify.exe в настройках плагина."
                )
            if not self.launch(target):
                detail = f": {self._last_error}" if self._last_error else ""
                raise Unavailable(f"Не удалось запустить Spotify{detail}.")
            return {"already_running": False, "target": target}

    # ── waiting for the device ──

    def ensure_ready(
        self,
        devices: Callable[[], list[dict]],
        configured: Callable[[list[dict]], dict | None],
        *,
        activate: Callable[[dict], bool] | None = None,
        exe_path: str = "",
        timeout: float = 60.0,
    ) -> dict:
        """Make sure Spotify runs and return its device, or raise ``Unavailable``.

        ``activate`` moves playback to a candidate and says whether that worked.
        """
        was_running = self.is_running(fresh=True)
        target = self.find_target(exe_path)
        if target is not None and target.kind == "store":
            # A cold Microsoft Store start takes ~40 s on Windows; a shorter
            # configured wait would give up while the client is still loading.
            timeout = max(float(timeout), STORE_MIN_TIMEOUT)
        launched = False
        started_recently = False
        with self._lock:
            if not was_running and self._clock() - self._last_launch >= LAUNCH_COOLDOWN_SECS:
                if target is None:
                    raise Unavailable(
                        "Spotify не запущен и не найден на этом компьютере. "
                        "Установи Spotify или укажи путь к Spotify.exe в настройках плагина."
                    )
                if not self.launch(target):
                    detail = f": {self._last_error}" if self._last_error else ""
                    raise Unavailable(f"Не удалось запустить Spotify{detail}.")
                launched = True
            elif not was_running:
                started_recently = True

        device = self.wait_for_device(devices, configured, timeout, activate)
        if device is not None:
            return device

        seconds = int(max(1, round(timeout)))
        if launched or was_running or started_recently:
            raise Unavailable(
                f"Spotify запущен, но не появился как устройство за {seconds} с. "
                "Проверь, что приложение открыто и выполнен вход в тот же аккаунт; "
                "для медленного старта увеличь «Ожидание запуска, сек» в настройках."
            )
        raise Unavailable(
            f"Spotify не запустился за {seconds} с. "
            "Проверь, что он установлен и открывается вручную."
        )

    def wait_for_device(
        self,
        devices: Callable[[], list[dict]],
        configured: Callable[[list[dict]], dict | None],
        timeout: float,
        activate: Callable[[dict], bool] | None = None,
    ) -> dict | None:
        """Poll the device list until a usable target appears or time runs out.

        Being listed is not enough: Spotify keeps a closed client in the list
        for a while.  A candidate ``activate`` refuses is such a stale entry,
        so the wait goes on until the real client comes up.
        """
        deadline = self._clock() + max(0.0, float(timeout))
        while True:
            pause = POLL_INTERVAL
            try:
                target = configured(devices() or [])
                if target and target.get("id") and not target.get("restricted"):
                    if activate is None or activate(target):
                        return target
            except RateLimited as exc:
                pause = max(pause, exc.retry_after or 0.0)
            except Unavailable:
                pass  # a network blip must not cancel the launch
            remaining = deadline - self._clock()
            if remaining <= 0:
                return None
            self._sleep(min(pause, remaining))

    # ── Windows process flags ──

    def _hidden_flags(self) -> int:
        if self._platform != "win32":
            return 0
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _spawn_flags(self) -> int:
        if self._platform != "win32":
            return 0
        return int(getattr(subprocess, "DETACHED_PROCESS", 0)) | int(
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
