from __future__ import annotations

import ctypes
import os
from pathlib import Path
from queue import Empty, Queue
import re
import signal
import subprocess
import sys
import tempfile
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk


_DOWNLOAD_PROGRESS = re.compile(r"^\[download\] (\d+)/(\d+)$")
_PLAYLIST = re.compile(r"^\[playlist\] (\d+) segments$")
_DOWNLOAD_RESUME = re.compile(r"^\[resume\] (\d+) completed / (\d+) remaining$")
_TRANSCRIBE_RESUME = re.compile(r"^\[transcribe\] (\d+) completed / (\d+) remaining$")
_TRANSCRIBE_CHUNK = re.compile(r"^\[chunk\] (\d+)/(\d+)$")
_DPI_AWARENESS_CONFIGURED = False


def application_icon_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return base / "assets" / "space_harvester.ico"


def enable_high_dpi_awareness() -> None:
    """Prevent Windows from bitmap-scaling the Tk client area."""
    global _DPI_AWARENESS_CONFIGURED
    if _DPI_AWARENESS_CONFIGURED or sys.platform != "win32":
        return
    _DPI_AWARENESS_CONFIGURED = True
    try:
        setter = ctypes.windll.user32.SetProcessDpiAwarenessContext
        setter.argtypes = [ctypes.c_void_p]
        setter.restype = ctypes.c_bool
        if setter(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        setter = ctypes.windll.shcore.SetProcessDpiAwareness
        setter.argtypes = [ctypes.c_int]
        setter.restype = ctypes.c_long
        if setter(2) == 0:
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except (AttributeError, OSError):
        pass


def _cli_prefix() -> list[str]:
    """Use the packaged executable itself when PyInstaller freezes the GUI."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--cli"]
    return [sys.executable, "-X", "utf8", "-u", "-m", "space_harvester.cli"]


def build_subprocess_env() -> dict[str, str]:
    """Preserve the GUI environment and expose the local Phase 3A CUDA runtime if present."""
    environment = os.environ.copy()
    candidates = []
    explicit = environment.get("SPACE_HARVESTER_CUDA_RUNTIME")
    if explicit:
        candidates.append(Path(explicit))
    candidates.append(Path(tempfile.gettempdir()) / "space-harvester-phase3a-cuda")
    path_parts = [part for part in environment.get("PATH", "").split(os.pathsep) if part]
    known_paths = {os.path.normcase(os.path.normpath(part)) for part in path_parts}
    for candidate in candidates:
        normalized = os.path.normcase(os.path.normpath(str(candidate)))
        if normalized in known_paths:
            return environment
        if (candidate / "cublas64_12.dll").is_file() and (candidate / "cudnn64_9.dll").is_file():
            environment["PATH"] = str(candidate) + (os.pathsep + environment["PATH"] if environment.get("PATH") else "")
            return environment
    return environment


def build_harvest_command(url: str, output: str) -> list[str]:
    """Return the sole GUI-to-CLI acquisition contract."""
    return _cli_prefix() + [
        "harvest",
        url,
        "--output",
        output,
        "--keep-work",
    ]


def build_transcribe_command(harvest_directory: Path) -> list[str]:
    """Run the Phase 3B CLI; GUI never imports or reimplements Whisper."""
    return _cli_prefix() + ["transcribe", str(harvest_directory)]


def completed_audio_from_line(text: str) -> Path | None:
    prefix = "[done] Already completed: "
    if text.startswith(prefix):
        candidate = text[len(prefix) :]
    elif text.startswith("[done] "):
        candidate = text[len("[done] ") :]
    else:
        return None
    path = Path(candidate.strip())
    return path if path.name.lower() == "audio.m4a" else None


def display_log_line(line: str) -> str:
    """Translate user-facing milestones while retaining other CLI diagnostics."""
    text = line.strip()
    playlist = _PLAYLIST.match(text)
    download_resume = _DOWNLOAD_RESUME.match(text)
    download_progress = _DOWNLOAD_PROGRESS.match(text)
    transcribe_resume = _TRANSCRIBE_RESUME.match(text)
    transcribe_chunk = _TRANSCRIBE_CHUNK.match(text)
    if text.startswith("[resolve] Resolving X URL"):
        return "[判定] X URLを確認しています\n"
    if text.startswith("[resolve] X Space detected"):
        return "[判定] X Spaceを確認しました\n"
    if text.startswith("[resolve] Post media detected"):
        return "[判定] 通常投稿のメディアを確認しました\n"
    if text.startswith("[media] Selected audio-only"):
        return "[音源取得] 音声専用形式を選択しました\n"
    if text.startswith("[media] Selected video fallback"):
        return "[音源取得] 映像から音声を取り出します\n"
    if text.startswith("[media] Downloading audio"):
        return "[音源取得] 音声を取得しています\n"
    if text.startswith("[media] audio.m4a created"):
        return "[音源取得] audio.m4a を作成しました\n"
    if playlist:
        return f"[音源取得] {playlist.group(1)} 個のセグメントを確認しました\n"
    if download_resume:
        return f"[音源取得] 取得済み {download_resume.group(1)} / 残り {download_resume.group(2)}\n"
    if download_progress:
        return f"[進捗] 音源取得: {download_progress.group(1)} / {download_progress.group(2)}\n"
    if transcribe_resume:
        return f"[文字起こし] 完了 {transcribe_resume.group(1)} / 残り {transcribe_resume.group(2)} チャンク\n"
    if transcribe_chunk:
        return f"[進捗] 文字起こし: {transcribe_chunk.group(1)} / {transcribe_chunk.group(2)} チャンク\n"
    if text.startswith("[transcribe] Loading"):
        return "[文字起こし] モデルを読み込んでいます\n"
    if text.startswith("[transcribe] transcript.md created"):
        return "[文字起こし] transcript.md を作成しました\n"
    if text.startswith("[done]"):
        return f"[完了] {text.removeprefix('[done] ').removeprefix('Already completed: ')}\n"
    return line


class SpaceHarvesterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("Space Harvester")
        icon = application_icon_path()
        if icon.is_file():
            root.iconbitmap(default=str(icon))
        root.minsize(650, 460)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(6, weight=1)

        self.url = tk.StringVar()
        self.output = tk.StringVar(value=str(Path.cwd() / "harvests"))
        self.transcribe_after = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="準備完了")
        self.process: subprocess.Popen[str] | None = None
        self.events: Queue[str | None] = Queue()
        self.cancel_requested = False
        self.finished_successfully = False
        self.progress_total = 0
        self.stage: str | None = None
        self.harvest_directory: Path | None = None

        ttk.Label(root, text="X URL").grid(row=0, column=0, padx=10, pady=(12, 6), sticky="w")
        self.url_entry = ttk.Entry(root, textvariable=self.url)
        self.url_entry.grid(row=0, column=1, columnspan=2, padx=(0, 10), pady=(12, 6), sticky="ew")

        ttk.Label(root, text="保存先").grid(row=1, column=0, padx=10, pady=6, sticky="w")
        self.output_entry = ttk.Entry(root, textvariable=self.output)
        self.output_entry.grid(row=1, column=1, padx=(0, 6), pady=6, sticky="ew")
        self.browse_button = ttk.Button(root, text="参照…", command=self.choose_output)
        self.browse_button.grid(row=1, column=2, padx=(0, 10), pady=6)

        self.transcribe_checkbox = ttk.Checkbutton(root, text="取得後に文字起こし", variable=self.transcribe_after)
        self.transcribe_checkbox.grid(row=2, column=0, columnspan=3, padx=10, pady=(2, 6), sticky="w")

        controls = ttk.Frame(root)
        controls.grid(row=3, column=0, columnspan=3, padx=10, pady=6, sticky="w")
        self.start_button = ttk.Button(controls, text="開始", command=self.start)
        self.start_button.grid(row=0, column=0)
        self.cancel_button = ttk.Button(controls, text="キャンセル", command=self.cancel, state="disabled")
        self.cancel_button.grid(row=0, column=1, padx=(8, 0))
        self.open_button = ttk.Button(controls, text="保存先を開く", command=self.open_output, state="disabled")
        self.open_button.grid(row=0, column=2, padx=(8, 0))

        ttk.Label(root, textvariable=self.status).grid(row=4, column=0, columnspan=3, padx=10, pady=(4, 2), sticky="w")
        self.progress = ttk.Progressbar(root, mode="determinate")
        self.progress.grid(row=5, column=0, columnspan=3, padx=10, pady=(0, 6), sticky="ew")

        self.log = tk.Text(root, height=16, wrap="word", state="disabled")
        self.log.grid(row=6, column=0, columnspan=3, padx=10, pady=(0, 10), sticky="nsew")

    def choose_output(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.output.get() or str(Path.cwd()))
        if selected:
            self.output.set(selected)

    def start(self) -> None:
        url = self.url.get().strip()
        output = self.output.get().strip()
        if not url or not output:
            self.status.set("X URLと保存先を入力してください。")
            return
        self.finished_successfully = False
        self.cancel_requested = False
        self.harvest_directory = None
        self.progress_total = 0
        self.progress.configure(value=0, maximum=1)
        self.set_running(True)
        self.launch_cli(build_harvest_command(url, output), "download")

    def launch_cli(self, command: list[str], stage: str) -> None:
        self.stage = stage
        label = "音源取得" if stage == "download" else "文字起こし"
        self.status.set("音源を取得中" if stage == "download" else "文字起こし中")
        self.append_log(f"[GUI] {label}を開始します。\n")
        self.events = Queue()
        try:
            process = subprocess.Popen(
                command,
                cwd=Path.cwd(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="strict",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                env=build_subprocess_env(),
            )
        except OSError as exc:
            self.report_gui_error(f"{label}を開始できません", exc)
            return
        except Exception as exc:
            self.report_gui_error(f"{label}の開始中に予期しないエラーが発生しました", exc)
            return
        self.process = process
        Thread(target=self.read_output, args=(process,), daemon=True).start()
        self.root.after(100, self.drain_events)

    def read_output(self, process: subprocess.Popen[str]) -> None:
        try:
            assert process.stdout
            for line in process.stdout:
                self.events.put(line)
        except Exception as exc:
            self.events.put(f"[GUI] 出力の読み取りに失敗しました: {exc}\n")
        finally:
            self.events.put(None)

    def append_log(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text)
        self.log.see("end")
        self.log.configure(state="disabled")

    def report_gui_error(self, stage: str, exc: Exception) -> None:
        self.process = None
        self.set_running(False)
        self.status.set(f"{stage}。ログを確認してください。")
        self.append_log(f"[GUI] {stage}: {type(exc).__name__}: {exc}\n")

    def drain_events(self) -> None:
        ended = False
        try:
            while True:
                line = self.events.get_nowait()
                if line is None:
                    ended = True
                    break
                self.handle_line(line)
        except Empty:
            pass
        if ended:
            self.finish()
        elif self.process:
            self.root.after(100, self.drain_events)

    def handle_line(self, line: str) -> None:
        self.append_log(display_log_line(line))
        text = line.strip()
        if self.stage == "download":
            playlist = _PLAYLIST.match(text)
            resume = _DOWNLOAD_RESUME.match(text)
            progress = _DOWNLOAD_PROGRESS.match(text)
            if text.startswith("[resolve]"):
                self.status.set("音源を取得中: URLを確認しています…")
            elif text.startswith("[media] Downloading"):
                self.status.set("音源を取得中: 音声を保存しています…")
            elif text.startswith("[media] audio.m4a created"):
                self.status.set("音源を取得中: 音声を確認しています…")
            elif playlist:
                self.progress_total = int(playlist.group(1))
                self.progress.configure(maximum=self.progress_total)
                self.status.set(f"音源を取得中: {self.progress_total} 個のセグメント")
            elif resume:
                completed, remaining = map(int, resume.groups())
                self.progress_total = completed + remaining
                self.progress.configure(maximum=max(self.progress_total, 1), value=completed)
                self.status.set(f"音源を取得中: 取得済み {completed} / 残り {remaining}")
            elif progress:
                completed, total = map(int, progress.groups())
                self.progress.configure(maximum=total, value=completed)
                self.status.set(f"音源を取得中: {completed}/{total}")
            elif text.startswith("[merge]"):
                self.status.set("音源を取得中: 音声を結合しています…")
            elif text.startswith("[verify]"):
                self.status.set("音源を取得中: 音声を確認しています…")
            completed_audio = completed_audio_from_line(text)
            if completed_audio:
                self.harvest_directory = completed_audio.parent
        elif self.stage == "transcribe":
            resume = _TRANSCRIBE_RESUME.match(text)
            chunk = _TRANSCRIBE_CHUNK.match(text)
            if text.startswith("[transcribe] Loading"):
                self.status.set("文字起こし中: モデルを読み込んでいます…")
            elif resume:
                completed, remaining = map(int, resume.groups())
                self.progress_total = completed + remaining
                self.progress.configure(maximum=max(self.progress_total, 1), value=completed)
                self.status.set(f"文字起こし中: {completed}/{self.progress_total} チャンク")
            elif chunk:
                current, total = map(int, chunk.groups())
                self.progress_total = total
                self.progress.configure(maximum=total, value=max(0, current - 1))
                self.status.set(f"文字起こし中: {current}/{total} チャンク")
            elif text.startswith("[transcribe] transcript.md created"):
                self.progress.configure(value=self.progress_total)
        if "GPU文字起こしに必要なCUDAランタイム" in text:
            self.status.set(text.removeprefix("ERROR: "))
        elif text.startswith("ERROR:"):
            label = "音源取得" if self.stage == "download" else "文字起こし"
            self.status.set(f"{label}に失敗しました。ログを確認してください。")

    def cancel(self) -> None:
        if not self.process or self.process.poll() is not None:
            return
        self.cancel_requested = True
        noun = "セグメント" if self.stage == "download" else "チャンク"
        self.status.set(f"キャンセルを要求しました。完了済み{noun}を保持します…")
        self.cancel_button.configure(state="disabled")
        try:
            if os.name == "nt" and hasattr(signal, "CTRL_BREAK_EVENT"):
                self.process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self.process.terminate()
        except OSError as exc:
            self.report_gui_error("処理をキャンセルできません", exc)

    def finish(self) -> None:
        process = self.process
        if not process:
            return
        returncode = process.wait()
        stage = self.stage
        self.process = None
        if self.cancel_requested:
            self.set_running(False)
            self.status.set("キャンセル済みです。同じ条件で開始すると再開できます。")
            noun = "セグメント" if stage == "download" else "チャンク"
            self.append_log(f"[GUI] キャンセル済み。完了済み{noun}を保持しました。\n")
        elif returncode != 0:
            self.set_running(False)
            label = "音源取得" if stage == "download" else "文字起こし"
            self.status.set(f"{label}に失敗しました（CLI終了コード {returncode}）")
        elif stage == "download" and self.transcribe_after.get():
            if not self.harvest_directory:
                self.report_gui_error("音源取得の完了情報を確認できません", RuntimeError("audio.m4a path was not reported"))
                return
            self.append_log("[音源取得] 完了。文字起こしを開始します。\n")
            self.launch_cli(build_transcribe_command(self.harvest_directory), "transcribe")
        else:
            self.set_running(False)
            self.finished_successfully = True
            self.status.set("完了")
            self.open_button.configure(state="normal")
        if self.process is None and not self.cancel_requested and stage == "transcribe" and returncode == 0:
            self.set_running(False)
            self.finished_successfully = True
            self.status.set("完了")
            self.open_button.configure(state="normal")

    def set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.start_button.configure(state=state)
        self.url_entry.configure(state=state)
        self.output_entry.configure(state=state)
        self.browse_button.configure(state=state)
        self.transcribe_checkbox.configure(state=state)
        self.cancel_button.configure(state="normal" if running else "disabled")
        if running:
            self.open_button.configure(state="disabled")

    def open_output(self) -> None:
        if self.finished_successfully:
            os.startfile(Path(self.output.get()).resolve())


def main() -> int:
    enable_high_dpi_awareness()
    root = tk.Tk()
    SpaceHarvesterApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
