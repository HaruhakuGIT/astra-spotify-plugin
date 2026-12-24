import os
import tempfile
import unittest
from unittest import mock

from astra_plugin_sdk import RateLimited, Unavailable

from spotify_control.launcher import (
    LAUNCH_COOLDOWN_SECS,
    LaunchTarget,
    SpotifyLauncher,
    exe_from_command,
)


class Clock:
    def __init__(self):
        self.value = 1000.0

    def __call__(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds

    def advance(self, seconds):
        self.value += seconds


class Completed:
    def __init__(self, stdout=""):
        self.stdout = stdout


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.spawned = []
        self.run = mock.Mock(return_value=Completed("INFO: No tasks are running which match the specified criteria."))
        self.startfile = mock.Mock()
        self.launcher = SpotifyLauncher(
            platform="win32",
            clock=self.clock,
            sleep=self.clock.sleep,
            run=self.run,
            popen=self._popen,
            startfile=self.startfile,
        )

    def _popen(self, args, **kwargs):
        self.spawned.append((args, kwargs))
        return object()

    # ── process state ──

    def test_is_running_sees_spotify(self):
        self.run.return_value = Completed("Spotify.exe 1234 Console 1 100 000 K")
        self.assertTrue(self.launcher.is_running())

    def test_is_running_is_cached_until_fresh(self):
        self.run.side_effect = [Completed(""), Completed("Spotify.exe 1234")]
        self.assertFalse(self.launcher.is_running())
        self.assertFalse(self.launcher.is_running())
        self.run.assert_called_once()
        self.assertTrue(self.launcher.is_running(fresh=True))

    def test_is_running_survives_tasklist_failure(self):
        self.run.side_effect = OSError("tasklist missing")
        self.assertFalse(self.launcher.is_running())

    # ── discovery ──

    def test_exe_from_quoted_command(self):
        path = exe_from_command(r'"C:\Program Files\Spotify\Spotify.exe" --uri="%1"')
        self.assertEqual(path, r"C:\Program Files\Spotify\Spotify.exe")

    def test_exe_from_bare_command(self):
        self.assertEqual(exe_from_command(r"C:\Spotify\Spotify.exe --minimized"), r"C:\Spotify\Spotify.exe")
        self.assertEqual(exe_from_command(r"C:\Program Files\Spotify\Spotify.exe %1"), r"C:\Program Files\Spotify\Spotify.exe")
        self.assertEqual(exe_from_command(""), "")

    def test_find_target_uses_configured_file(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = os.path.join(directory, "Spotify.exe")
            with open(exe, "wb") as handle:
                handle.write(b"MZ")
            target = self.launcher.find_target(exe)
        self.assertIsNotNone(target)
        self.assertEqual(target.kind, "exe")
        self.assertEqual(target.value, exe)

    def test_find_target_accepts_configured_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            exe = os.path.join(directory, "Spotify.exe")
            with open(exe, "wb") as handle:
                handle.write(b"MZ")
            target = self.launcher.find_target(directory)
        self.assertEqual(target.value, exe)

    def test_find_target_store_fallback(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(
            SpotifyLauncher, "_registry_target", return_value=None
        ), mock.patch("spotify_control.launcher.os.path.isfile", return_value=False), mock.patch.object(
            SpotifyLauncher, "_store_installed", return_value=True
        ):
            target = self.launcher.find_target()
        self.assertEqual(target.kind, "store")

    def test_find_target_none_when_nothing_installed(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(
            SpotifyLauncher, "_registry_target", return_value=None
        ), mock.patch("spotify_control.launcher.os.path.isfile", return_value=False), mock.patch.object(
            SpotifyLauncher, "_store_installed", return_value=False
        ):
            self.assertIsNone(self.launcher.find_target())

    def test_windowsapps_path_maps_to_store(self):
        with mock.patch.object(SpotifyLauncher, "_store_installed", return_value=True):
            target = self.launcher._target_for_exe(
                r"C:\Program Files\WindowsApps\SpotifyAB.SpotifyMusic_zpdnekdrzrea0\Spotify.exe"
            )
        self.assertEqual(target.kind, "store")

    # ── launching ──

    def test_launch_exe_is_minimized_and_detached(self):
        target = LaunchTarget("exe", r"C:\Spotify\Spotify.exe", "Spotify")
        self.assertTrue(self.launcher.launch(target))
        args, kwargs = self.spawned[0]
        self.assertEqual(args, [r"C:\Spotify\Spotify.exe", "--minimized"])
        self.assertEqual(kwargs["cwd"], r"C:\Spotify")
        self.assertTrue(kwargs["close_fds"])

    def test_launch_store_uses_apps_folder(self):
        target = LaunchTarget("store", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", "Store")
        self.assertTrue(self.launcher.launch(target))
        args, _ = self.spawned[0]
        self.assertEqual(args[0], "explorer.exe")
        self.assertIn("shell:AppsFolder", args[1])
        self.assertIn("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", args[1])

    def test_launch_protocol_falls_back_to_startfile(self):
        target = LaunchTarget("protocol", "spotify:", "protocol")
        self.assertTrue(self.launcher.launch(target))
        self.startfile.assert_called_once_with("spotify:")

    def test_launch_failure_is_reported(self):
        def broken(args, **kwargs):
            raise OSError("access denied")

        self.launcher._popen = broken
        target = LaunchTarget("exe", r"C:\Spotify\Spotify.exe", "Spotify")
        self.assertFalse(self.launcher.launch(target))

    # ── waiting ──

    def test_ensure_ready_launches_and_returns_device(self):
        self.launcher.is_running = mock.Mock(return_value=False)
        self.launcher.find_target = mock.Mock(return_value=LaunchTarget("exe", "x", "x"))
        self.launcher.launch = mock.Mock(return_value=True)
        devices = mock.Mock(side_effect=[[], [{"id": "pc", "name": "PC", "type": "Computer"}]])
        configured = lambda items: items[0] if items else None  # noqa: E731

        device = self.launcher.ensure_ready(devices, configured, timeout=5)

        self.assertEqual(device["id"], "pc")
        self.launcher.launch.assert_called_once()

    def test_ensure_ready_does_not_launch_when_already_running(self):
        self.launcher.is_running = mock.Mock(return_value=True)
        self.launcher.find_target = mock.Mock(return_value=None)
        self.launcher.launch = mock.Mock()
        devices = mock.Mock(return_value=[{"id": "pc", "name": "PC", "type": "Computer"}])

        device = self.launcher.ensure_ready(devices, lambda items: items[0], timeout=5)

        self.assertEqual(device["id"], "pc")
        self.launcher.launch.assert_not_called()

    def test_ensure_ready_respects_cooldown(self):
        self.launcher.is_running = mock.Mock(return_value=False)
        self.launcher.find_target = mock.Mock(return_value=LaunchTarget("exe", "x", "x"))
        self.launcher.launch = mock.Mock(return_value=True)
        self.launcher._last_launch = self.clock() - (LAUNCH_COOLDOWN_SECS / 2)
        devices = mock.Mock(return_value=[{"id": "pc", "name": "PC", "type": "Computer"}])

        self.launcher.ensure_ready(devices, lambda items: items[0], timeout=5)

        self.launcher.launch.assert_not_called()

    def test_ensure_ready_raises_when_not_installed(self):
        self.launcher.is_running = mock.Mock(return_value=False)
        self.launcher.find_target = mock.Mock(return_value=None)

        with self.assertRaises(Unavailable) as caught:
            self.launcher.ensure_ready(lambda: [], lambda items: None, timeout=2)
        self.assertIn("не найден", str(caught.exception))

    def test_ensure_ready_raises_when_launch_fails(self):
        self.launcher.is_running = mock.Mock(return_value=False)
        self.launcher.find_target = mock.Mock(return_value=LaunchTarget("exe", "x", "x"))
        self.launcher.launch = mock.Mock(return_value=False)
        self.launcher._last_error = "access denied"

        with self.assertRaises(Unavailable) as caught:
            self.launcher.ensure_ready(lambda: [], lambda items: None, timeout=2)
        self.assertIn("access denied", str(caught.exception))

    def test_ensure_ready_times_out(self):
        self.launcher.is_running = mock.Mock(return_value=True)
        self.launcher.find_target = mock.Mock(return_value=None)
        devices = mock.Mock(return_value=[])

        with self.assertRaises(Unavailable) as caught:
            self.launcher.ensure_ready(devices, lambda items: None, timeout=3)
        self.assertIn("не появился", str(caught.exception))
        self.assertEqual(devices.call_count, 3)

    def test_wait_skips_devices_that_refuse_playback(self):
        activate = mock.Mock(side_effect=[False, False, True])
        device = self.launcher.wait_for_device(lambda: [{"id": "pc"}], lambda items: items[0], 60, activate)
        self.assertEqual(device["id"], "pc")
        self.assertEqual(activate.call_count, 3)

    def test_wait_survives_network_trouble(self):
        devices = mock.Mock(side_effect=[Unavailable("blip"), RateLimited("slow", retry_after=7), [{"id": "pc"}]])
        before = self.clock()
        self.assertIsNotNone(self.launcher.wait_for_device(devices, lambda items: items[0], 60))
        self.assertGreaterEqual(self.clock() - before, 7)

    def test_ensure_ready_store_waits_at_least_a_minute(self):
        self.launcher.is_running = mock.Mock(return_value=False)
        self.launcher.find_target = mock.Mock(
            return_value=LaunchTarget("store", "SpotifyAB.SpotifyMusic!Spotify", "Store")
        )
        self.launcher.launch = mock.Mock(return_value=True)
        devices = mock.Mock(return_value=[])

        with self.assertRaises(Unavailable) as caught:
            self.launcher.ensure_ready(devices, lambda items: None, timeout=5)
        self.assertIn("60 с", str(caught.exception))
        self.assertGreaterEqual(devices.call_count, 40)

    # ── explicit launch ──

    def test_launch_now_reports_already_running(self):
        self.launcher.is_running = mock.Mock(return_value=True)
        result = self.launcher.launch_now()
        self.assertTrue(result["already_running"])

    def test_launch_now_returns_target(self):
        self.launcher.is_running = mock.Mock(return_value=False)
        self.launcher.find_target = mock.Mock(return_value=LaunchTarget("exe", "x", "x"))
        self.launcher.launch = mock.Mock(return_value=True)

        result = self.launcher.launch_now()

        self.assertFalse(result["already_running"])
        self.assertEqual(result["target"].kind, "exe")


if __name__ == "__main__":
    unittest.main()
