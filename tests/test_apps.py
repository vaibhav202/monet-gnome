"""Tests for gently refreshing resident apps that cache GTK CSS."""

from __future__ import annotations

import time
import unittest
from unittest import mock

from tests.common import reset_environment  # noqa: F401  (sets up isolated XDG first)
from monet_gnome import apps

NAUTILUS = apps.RESIDENT_APPS[0]
SOFTWARE = apps.RESIDENT_APPS[1]


class _Result:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class ResidentAppSpecTests(unittest.TestCase):
    def test_specs_cover_nautilus_and_software(self) -> None:
        self.assertEqual(NAUTILUS.bus_name, "org.gnome.Nautilus")
        self.assertEqual(NAUTILUS.executable_name, "nautilus")
        self.assertEqual(SOFTWARE.bus_name, "org.gnome.Software")
        self.assertEqual(SOFTWARE.executable_name, "gnome-software")
        self.assertEqual(SOFTWARE.window_path, "/org/gnome/Software/window")


class RefreshOneAppTests(unittest.TestCase):
    def test_without_app_on_bus_is_noop(self) -> None:
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=False):
            self.assertEqual(apps._refresh_app(NAUTILUS), ("", []))
            self.assertEqual(apps._refresh_app(SOFTWARE), ("", []))

    def test_without_executable_is_noop(self) -> None:
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=True), \
                mock.patch.object(apps.shutil, "which", return_value=None):
            self.assertEqual(apps._refresh_app(SOFTWARE), ("", []))

    def test_idle_resident_process_is_quit_immediately(self) -> None:
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=True), \
                mock.patch.object(apps.shutil, "which", return_value="/usr/bin/gnome-software"), \
                mock.patch.object(apps, "_window_count", return_value=0), \
                mock.patch.object(apps, "_quit_app", return_value=(True, "")) as quit_mock:
            detail, warnings = apps._refresh_app(SOFTWARE)
        self.assertEqual(detail, "GNOME Software will reload on next open")
        self.assertEqual(warnings, [])
        quit_mock.assert_called_once_with(SOFTWARE, "/usr/bin/gnome-software", mock.ANY)

    def test_quit_failure_is_a_warning_not_an_exception(self) -> None:
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=True), \
                mock.patch.object(apps.shutil, "which", return_value="/usr/bin/nautilus"), \
                mock.patch.object(apps, "_window_count", return_value=0), \
                mock.patch.object(apps, "_quit_app", return_value=(False, "busy")):
            detail, warnings = apps._refresh_app(NAUTILUS)
        self.assertEqual(detail, "")
        self.assertEqual(warnings, ["Could not refresh resident Nautilus: busy"])

    def test_open_windows_defer_quit_until_last_window_closes(self) -> None:
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=True), \
                mock.patch.object(apps.shutil, "which", return_value="/usr/bin/gnome-software"), \
                mock.patch.object(apps, "_window_count", return_value=1), \
                mock.patch.object(
                    apps, "_spawn_deferred_watcher", return_value=True
                ) as spawn_mock:
            detail, warnings = apps._refresh_app(SOFTWARE)
        self.assertEqual(detail, "GNOME Software will reload when its last window closes")
        self.assertEqual(warnings, [])
        spawn_mock.assert_called_once_with(SOFTWARE, "/usr/bin/gnome-software")

    def test_unknown_window_count_defers_safely(self) -> None:
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=True), \
                mock.patch.object(apps.shutil, "which", return_value="/usr/bin/nautilus"), \
                mock.patch.object(apps, "_window_count", return_value=None), \
                mock.patch.object(apps, "_spawn_deferred_watcher", return_value=False):
            detail, warnings = apps._refresh_app(NAUTILUS)
        self.assertEqual(detail, "")
        self.assertIn("close its window", warnings[0])


class RefreshDeadlineTests(unittest.TestCase):
    """The refresh must never stall an apply behind slow resident apps."""

    def test_refresh_stops_starting_new_apps_after_deadline(self) -> None:
        visited: list[str] = []

        def slow_refresh(app, deadline=None):
            visited.append(app.key)
            time.sleep(0.2)
            return "", []

        with mock.patch.object(apps, "REFRESH_DEADLINE_SECONDS", 0.1), \
                mock.patch.object(apps, "_refresh_app", side_effect=slow_refresh):
            detail, warnings = apps.refresh_resident_apps()

        self.assertEqual(visited, ["nautilus"], "both apps ran past the deadline")
        self.assertEqual(detail, "")
        self.assertTrue(
            any("timed out" in warning for warning in warnings), warnings
        )

    def test_quit_app_wait_respects_deadline(self) -> None:
        # The app never disappears from the bus; the deadline must cut the
        # 1.5 s exit-wait short instead of stalling the apply.
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=True), \
                mock.patch.object(apps, "run", return_value=_Result(returncode=0)):
            started = time.monotonic()
            exited, error = apps._quit_app(
                NAUTILUS, "/usr/bin/nautilus", deadline=time.monotonic() + 0.05
            )
            elapsed = time.monotonic() - started
        self.assertFalse(exited)
        self.assertLess(elapsed, 1.0, "exit-wait ignored the deadline")
        self.assertTrue(error)

    def test_quit_app_skips_when_deadline_already_passed(self) -> None:
        with mock.patch.object(apps, "_session_bus_has_owner", return_value=True), \
                mock.patch.object(apps, "run", return_value=_Result(returncode=0)) as run_mock:
            exited, error = apps._quit_app(
                NAUTILUS, "/usr/bin/nautilus", deadline=time.monotonic() - 1
            )
        self.assertFalse(exited)
        self.assertTrue(error)
        run_mock.assert_not_called()


class RefreshResidentAppsTests(unittest.TestCase):
    def test_details_from_multiple_apps_are_joined(self) -> None:
        results = {
            "nautilus": ("Nautilus will reload on next open", []),
            "software": ("GNOME Software will reload when its last window closes", []),
        }
        with mock.patch.object(
            apps, "_refresh_app", side_effect=lambda app, deadline=None: results[app.key]
        ):
            detail, warnings = apps.refresh_resident_apps()
        self.assertEqual(
            detail,
            "Nautilus will reload on next open; "
            "GNOME Software will reload when its last window closes",
        )
        self.assertEqual(warnings, [])

    def test_one_failing_app_does_not_block_the_other(self) -> None:
        def fake(app, deadline=None):
            if app.key == "nautilus":
                raise RuntimeError("boom")
            return "GNOME Software will reload on next open", []

        with mock.patch.object(apps, "_refresh_app", side_effect=fake):
            detail, warnings = apps.refresh_resident_apps()
        self.assertEqual(detail, "GNOME Software will reload on next open")
        self.assertEqual(warnings, ["Could not refresh resident Nautilus: boom"])


class WindowXmlTests(unittest.TestCase):
    def test_window_xml_parsing(self) -> None:
        xml = '<node><node name="1"/><node name="2"/></node>'
        self.assertEqual(apps._window_children_from_xml(xml), 2)
        self.assertEqual(apps._window_children_from_xml("<node></node>"), 0)
        self.assertEqual(apps._window_children_from_xml('<node name="a"/>'), 0)
        # Malformed input falls back to a simple regex count.
        self.assertEqual(apps._window_children_from_xml('<node name="1">'), 1)


class RunningFlatpakAppsTests(unittest.TestCase):
    def test_running_flatpak_apps_lists_unique_ids(self) -> None:
        output = "APPLICATION\ncom.example.App\norg.gnome.Builder\ncom.example.App\n\n"
        with mock.patch.object(apps.shutil, "which", return_value="/usr/bin/flatpak"), \
                mock.patch.object(apps, "run", return_value=_Result(stdout=output)):
            self.assertEqual(
                apps.running_flatpak_apps(),
                ["com.example.App", "org.gnome.Builder"],
            )

    def test_running_flatpak_apps_tolerates_failures(self) -> None:
        with mock.patch.object(apps.shutil, "which", return_value=None):
            self.assertEqual(apps.running_flatpak_apps(), [])
        with mock.patch.object(apps.shutil, "which", return_value="/usr/bin/flatpak"), \
                mock.patch.object(apps, "run", return_value=_Result(returncode=1)):
            self.assertEqual(apps.running_flatpak_apps(), [])
        with mock.patch.object(apps.shutil, "which", return_value="/usr/bin/flatpak"), \
                mock.patch.object(apps, "run", side_effect=OSError("boom")):
            self.assertEqual(apps.running_flatpak_apps(), [])


if __name__ == "__main__":
    unittest.main()
