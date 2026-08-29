from __future__ import annotations

import sys
import unittest

from space_harvester.gui import build_harvest_command


class GuiContractTests(unittest.TestCase):
    def test_gui_runs_the_existing_cli_module_with_keep_work(self) -> None:
        command = build_harvest_command("https://x.com/i/spaces/abc", r"D:\Audio")
        self.assertEqual(command[:4], [sys.executable, "-u", "-m", "space_harvester.cli"])
        self.assertEqual(command[4:], ["harvest", "https://x.com/i/spaces/abc", "--output", r"D:\Audio", "--keep-work"])

