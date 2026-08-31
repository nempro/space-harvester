from __future__ import annotations

import ctypes
from pathlib import Path
from tempfile import TemporaryDirectory
import signal
import sys
import unittest
from unittest.mock import Mock, patch

from space_harvester.app import main as app_main
from space_harvester.gui import SpaceHarvesterApp, build_harvest_command, build_subprocess_env, build_transcribe_command, completed_audio_from_line, display_log_line, enable_high_dpi_awareness


class GuiContractTests(unittest.TestCase):
    def test_high_dpi_awareness_prefers_per_monitor_v2(self) -> None:
        setter = Mock(return_value=True)
        user32 = Mock(SetProcessDpiAwarenessContext=setter)
        with patch("space_harvester.gui.sys.platform", "win32"), patch("space_harvester.gui.ctypes.windll", Mock(user32=user32), create=True), patch("space_harvester.gui._DPI_AWARENESS_CONFIGURED", False):
            enable_high_dpi_awareness()
        self.assertEqual(setter.call_args.args[0].value, ctypes.c_void_p(-4).value)

    def test_gui_runs_the_existing_cli_module_with_keep_work(self) -> None:
        command = build_harvest_command("https://x.com/i/spaces/abc", r"D:\Audio")
        self.assertEqual(command[:6], [sys.executable, "-X", "utf8", "-u", "-m", "space_harvester.cli"])
        self.assertEqual(command[6:], ["harvest", "https://x.com/i/spaces/abc", "--output", r"D:\Audio", "--keep-work"])

    def test_gui_runs_existing_transcription_cli(self) -> None:
        command = build_transcribe_command(Path(r"D:\Audio\2026-08-30_space"))
        self.assertEqual(command[:7], [sys.executable, "-X", "utf8", "-u", "-m", "space_harvester.cli", "transcribe"])
        self.assertEqual(command[7], r"D:\Audio\2026-08-30_space")

    def test_frozen_gui_uses_its_own_exe_for_cli_work(self) -> None:
        with patch.object(sys, "frozen", True, create=True):
            command = build_harvest_command("https://x.com/a/status/1", r"D:\Audio")
            self.assertEqual(command[:3], [sys.executable, "--cli", "harvest"])
            self.assertEqual(build_transcribe_command(Path(r"D:\Audio\post"))[:3], [sys.executable, "--cli", "transcribe"])

    def test_packaged_entry_dispatches_cli_without_opening_gui(self) -> None:
        with patch("space_harvester.app.cli.main", return_value=7) as cli_main, patch("space_harvester.app.gui.main") as gui_main:
            self.assertEqual(app_main(["--cli", "harvest", "URL"]), 7)
        cli_main.assert_called_once_with(["harvest", "URL"])
        gui_main.assert_not_called()

    def test_packaged_entry_dispatches_bundled_yt_dlp_without_opening_gui(self) -> None:
        with patch("space_harvester.app._run_yt_dlp", return_value=0) as yt_dlp_main, patch("space_harvester.app.gui.main") as gui_main:
            self.assertEqual(app_main(["--yt-dlp", "--version"]), 0)
        yt_dlp_main.assert_called_once_with(["--version"])
        gui_main.assert_not_called()

    def test_completed_audio_path_is_extracted_from_both_cli_forms(self) -> None:
        path = Path(r"D:\Audio\2026-08-30_space\audio.m4a")
        self.assertEqual(completed_audio_from_line(f"[done] {path}"), path)
        self.assertEqual(completed_audio_from_line(f"[done] Already completed: {path}"), path)
        self.assertIsNone(completed_audio_from_line("[done] transcript.md"))

    def test_user_facing_progress_logs_are_japanese_utf8(self) -> None:
        self.assertEqual(display_log_line("[download] 4/10\n"), "[進捗] 音源取得: 4 / 10\n")
        self.assertEqual(display_log_line("[chunk] 3/10\n"), "[進捗] 文字起こし: 3 / 10 チャンク\n")
        self.assertEqual(display_log_line("[transcribe] Loading large-v3\n"), "[文字起こし] モデルを読み込んでいます\n")

    def test_gui_subprocess_adds_phase3a_cuda_runtime_when_available(self) -> None:
        with TemporaryDirectory() as folder:
            runtime = Path(folder) / "space-harvester-phase3a-cuda"
            runtime.mkdir()
            (runtime / "cublas64_12.dll").write_bytes(b"test")
            (runtime / "cudnn64_9.dll").write_bytes(b"test")
            with patch("space_harvester.gui.tempfile.gettempdir", return_value=folder), patch.dict(
                "space_harvester.gui.os.environ", {"PATH": r"C:\\Windows"}, clear=True
            ):
                environment = build_subprocess_env()
            self.assertEqual(environment["PATH"].split(";")[0], str(runtime))


class GuiPipelineTests(unittest.TestCase):
    def app_for_lines(self, stage: str) -> SpaceHarvesterApp:
        app = object.__new__(SpaceHarvesterApp)
        app.stage = stage
        app.progress = Mock()
        app.status = Mock()
        app.append_log = Mock()
        app.harvest_directory = None
        app.progress_total = 0
        return app

    def test_transcription_progress_is_parsed_from_cli_logs(self) -> None:
        app = self.app_for_lines("transcribe")
        app.handle_line("[transcribe] 2 completed / 8 remaining\n")
        app.status.set.assert_called_with("文字起こし中: 2/10 チャンク")
        app.handle_line("[chunk] 3/10\n")
        app.progress.configure.assert_called_with(maximum=10, value=2)
        app.status.set.assert_called_with("文字起こし中: 3/10 チャンク")

    def test_download_done_with_transcription_starts_cli_only(self) -> None:
        app = object.__new__(SpaceHarvesterApp)
        app.process = Mock()
        app.process.wait.return_value = 0
        app.stage = "download"
        app.cancel_requested = False
        app.transcribe_after = Mock()
        app.transcribe_after.get.return_value = True
        app.harvest_directory = Path(r"D:\Audio\2026-08-30_space")
        app.append_log = Mock()
        app.launch_cli = Mock()
        app.set_running = Mock()
        app.finished_successfully = False
        app.open_button = Mock()
        app.status = Mock()
        app.finish()
        app.launch_cli.assert_called_once_with(build_transcribe_command(app.harvest_directory), "transcribe")
        app.set_running.assert_not_called()

    def test_checkbox_off_finishes_after_audio(self) -> None:
        app = object.__new__(SpaceHarvesterApp)
        app.process = Mock()
        app.process.wait.return_value = 0
        app.stage = "download"
        app.cancel_requested = False
        app.transcribe_after = Mock()
        app.transcribe_after.get.return_value = False
        app.harvest_directory = Path(r"D:\Audio\2026-08-30_space")
        app.set_running = Mock()
        app.open_button = Mock()
        app.status = Mock()
        app.finished_successfully = False
        app.finish()
        self.assertTrue(app.finished_successfully)
        app.status.set.assert_called_with("完了")
        app.open_button.configure.assert_called_with(state="normal")

    def test_transcription_success_completes_and_enables_open(self) -> None:
        app = object.__new__(SpaceHarvesterApp)
        app.process = Mock()
        app.process.wait.return_value = 0
        app.stage = "transcribe"
        app.cancel_requested = False
        app.set_running = Mock()
        app.open_button = Mock()
        app.status = Mock()
        app.finished_successfully = False
        app.finish()
        self.assertTrue(app.finished_successfully)
        app.status.set.assert_called_with("完了")
        app.open_button.configure.assert_called_with(state="normal")

    def test_cancel_transcription_requests_ctrl_break_without_forced_timer(self) -> None:
        app = object.__new__(SpaceHarvesterApp)
        app.process = Mock()
        app.process.poll.return_value = None
        app.stage = "transcribe"
        app.status = Mock()
        app.cancel_button = Mock()
        app.report_gui_error = Mock()
        with patch("space_harvester.gui.os.name", "nt"), patch.object(signal, "CTRL_BREAK_EVENT", 1, create=True):
            app.cancel()
        self.assertTrue(app.cancel_requested)
        app.process.send_signal.assert_called_once_with(1)
        self.assertFalse(hasattr(app, "force_stop_if_needed"))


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
        app.report_gui_error("起動中に予期しないエラーが発生しました", RuntimeError("boom"))
        self.assertIsNone(app.process)
        app.set_running.assert_called_once_with(False)
        app.status.set.assert_called_once_with("起動中に予期しないエラーが発生しました。ログを確認してください。")
        self.assertIn("RuntimeError: boom", app.append_log.call_args.args[0])
