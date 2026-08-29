from __future__ import annotations

import sys
import unittest

from space_harvester.gui import build_harvest_command


class GuiContractTests(unittest.TestCase):
    def test_gui_runs_the_existing_cli_module_with_keep_work(self) -> None:
        command = build_harvest_command("https://x.com/i/spaces/abc", r"D:\Audio")
        self.assertEqual(command[:4], [sys.executable, "-u", "-m", "space_harvester.cli"])
        self.assertEqual(command[4:], ["harvest", "https://x.com/i/spaces/abc", "--output", r"D:\Audio", "--keep-work"])


from unittest.mock import Mock

from space_harvester.gui import SpaceHarvesterApp


class GuiErrorTests(unittest.TestCase):
    def test_append_log_makes_text_widget_writable_then_readonly(self) -> None:
        app = object.__new__(SpaceHarvesterApp)
        app.log = Mock()
        app.append_log("[gui] Starting CLI\n")
        app.log.configure.assert_any_call(state="normal")
        app.log.insert.assert_called_once_with("end", "[gui] Starting CLI\n")
        app.log.see.assert_called_once_with("end")
        app.log.configure.assert_any_call(state="disabled")

    def test_unexpected_gui_error_is_visible_to_status_and_log(self) -> None:
        app = object.__new__(SpaceHarvesterApp)
        app.process = object()
        app.set_running = Mock()
        app.status = Mock()
        app.append_log = Mock()
        app.report_gui_error("Unexpected error while starting", RuntimeError("boom"))
        self.assertIsNone(app.process)
        app.set_running.assert_called_once_with(False)
        app.status.set.assert_called_once_with("Unexpected error while starting. See log.")
        self.assertIn("RuntimeError: boom", app.append_log.call_args.args[0])
