from __future__ import annotations

import os
from pathlib import Path
from queue import Empty, Queue
import re
import signal
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk


_DOWNLOAD_PROGRESS = re.compile(r"^\[download\] (\d+)/(\d+)$")
_PLAYLIST = re.compile(r"^\[playlist\] (\d+) segments$")
_DOWNLOAD_RESUME = re.compile(r"^\[resume\] (\d+) completed / (\d+) remaining$")
_TRANSCRIBE_RESUME = re.compile(r"^\[transcribe\] (\d+) completed / (\d+) remaining$")
_TRANSCRIBE_CHUNK = re.compile(r"^\[chunk\] (\d+)/(\d+)$")


def build_harvest_command(url: str, output: str) -> list[str]:
    """Return the sole GUI-to-CLI acquisition contract."""
    return [
        sys.executable,
        "-u",
        "-m",
        "space_harvester.cli",
        "harvest",
        url,
        "--output",
        output,
        "--keep-work",
    ]


def build_transcribe_command(harvest_directory: Path) -> list[str]:
    """Run the Phase 3B CLI; GUI never imports or reimplements Whisper."""
    return [sys.executable, "-u", "-m", "space_harvester.cli", "transcribe", str(harvest_directory)]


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


class SpaceHarvesterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("Space Harvester")
        root.minsize(650, 460)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(6, weight=1)

        self.url = tk.StringVar()
        self.output = tk.StringVar(value=str(Path.cwd() / "harvests"))
        self.transcribe_after = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value="Ready")
        self.process: subprocess.Popen[str] | None = None
        self.events: Queue[str | None] = Queue()
        self.cancel_requested = False
        self.finished_successfully = False
        self.progress_total = 0
        self.stage: str | None = None
        self.harvest_directory: Path | None = None

        ttk.Label(root, text="X Space URL").grid(row=0, column=0, padx=10, pady=(12, 6), sticky="w")
        self.url_entry = ttk.Entry(root, textvariable=self.url)
        self.url_entry.grid(row=0, column=1, columnspan=2, padx=(0, 10), pady=(12, 6), sticky="ew")

        ttk.Label(root, text="Save location").grid(row=1, column=0, padx=10, pady=6, sticky="w")
        self.output_entry = ttk.Entry(root, textvariable=self.output)
        self.output_entry.grid(row=1, column=1, padx=(0, 6), pady=6, sticky="ew")
        self.browse_button = ttk.Button(root, text="Browse…", command=self.choose_output)
        self.browse_button.grid(row=1, column=2, padx=(0, 10), pady=6)

        self.transcribe_checkbox = ttk.Checkbutton(root, text="Transcribe after download", variable=self.transcribe_after)
        self.transcribe_checkbox.grid(row=2, column=0, columnspan=3, padx=10, pady=(2, 6), sticky="w")

        controls = ttk.Frame(root)
        controls.grid(row=3, column=0, columnspan=3, padx=10, pady=6, sticky="w")
        self.start_button = ttk.Button(controls, text="Start", command=self.start)
        self.start_button.grid(row=0, column=0)
        self.cancel_button = ttk.Button(controls, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.grid(row=0, column=1, padx=(8, 0))
        self.open_button = ttk.Button(controls, text="Open save folder", command=self.open_output, state="disabled")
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
            self.status.set("Enter an X Space URL and save location.")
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
        label = "download" if stage == "download" else "transcription"
        self.status.set("Downloading" if stage == "download" else "Transcribing")
        self.append_log(f"[gui] Starting {label} CLI\n")
        self.events = Queue()
        try:
            process = subprocess.Popen(
                command,
                cwd=Path.cwd(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        except OSError as exc:
            self.report_gui_error(f"Could not start {label} CLI", exc)
            return
        except Exception as exc:
            self.report_gui_error(f"Unexpected error while starting {label}", exc)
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
            self.events.put(f"[gui] Output reader failed: {exc}\n")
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
        self.status.set(f"{stage}. See log.")
        self.append_log(f"[gui] {stage}: {type(exc).__name__}: {exc}\n")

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
        self.append_log(line)
        text = line.strip()
        if self.stage == "download":
            playlist = _PLAYLIST.match(text)
            resume = _DOWNLOAD_RESUME.match(text)
            progress = _DOWNLOAD_PROGRESS.match(text)
            if playlist:
                self.progress_total = int(playlist.group(1))
                self.progress.configure(maximum=self.progress_total)
                self.status.set(f"Downloading: playlist {self.progress_total} segments")
            elif resume:
                completed, remaining = map(int, resume.groups())
                self.progress_total = completed + remaining
                self.progress.configure(maximum=max(self.progress_total, 1), value=completed)
                self.status.set(f"Downloading: {completed} completed / {remaining} remaining")
            elif progress:
                completed, total = map(int, progress.groups())
                self.progress.configure(maximum=total, value=completed)
                self.status.set(f"Downloading: {completed}/{total}")
            elif text.startswith("[merge]"):
                self.status.set("Downloading: merging audio…")
            elif text.startswith("[verify]"):
                self.status.set("Downloading: verifying audio…")
            completed_audio = completed_audio_from_line(text)
            if completed_audio:
                self.harvest_directory = completed_audio.parent
        elif self.stage == "transcribe":
            resume = _TRANSCRIBE_RESUME.match(text)
            chunk = _TRANSCRIBE_CHUNK.match(text)
            if text.startswith("[transcribe] Loading"):
                self.status.set("Transcribing: loading model…")
            elif resume:
                completed, remaining = map(int, resume.groups())
                self.progress_total = completed + remaining
                self.progress.configure(maximum=max(self.progress_total, 1), value=completed)
                self.status.set(f"Transcribing: {completed}/{self.progress_total} chunks")
            elif chunk:
                current, total = map(int, chunk.groups())
                self.progress_total = total
                self.progress.configure(maximum=total, value=max(0, current - 1))
                self.status.set(f"Transcribing: {current}/{total} chunks")
            elif text.startswith("[transcribe] transcript.md created"):
                self.progress.configure(value=self.progress_total)
        if "GPU文字起こしに必要なCUDAランタイム" in text:
            self.status.set(text.removeprefix("ERROR: "))
        elif text.startswith("ERROR:"):
            label = "Download" if self.stage == "download" else "Transcription"
            self.status.set(f"{label} failed. See log.")

    def cancel(self) -> None:
        if not self.process or self.process.poll() is not None:
            return
        self.cancel_requested = True
        noun = "segments" if self.stage == "download" else "chunks"
        self.status.set(f"Cancel requested; preserving completed {noun}…")
        self.cancel_button.configure(state="disabled")
        try:
            if os.name == "nt" and hasattr(signal, "CTRL_BREAK_EVENT"):
                self.process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self.process.terminate()
        except OSError as exc:
            self.report_gui_error("Could not cancel CLI", exc)

    def finish(self) -> None:
        process = self.process
        if not process:
            return
        returncode = process.wait()
        stage = self.stage
        self.process = None
        if self.cancel_requested:
            self.set_running(False)
            self.status.set("Cancelled. Start again to resume.")
            noun = "segments" if stage == "download" else "chunks"
            self.append_log(f"[gui] Cancelled; completed {noun} were retained.\n")
        elif returncode != 0:
            self.set_running(False)
            label = "Download" if stage == "download" else "Transcription"
            self.status.set(f"{label} failed (CLI exit {returncode})")
        elif stage == "download" and self.transcribe_after.get():
            if not self.harvest_directory:
                self.report_gui_error("Download completed without an audio path", RuntimeError("audio.m4a path was not reported"))
                return
            self.append_log("[download] Completed; starting transcription\n")
            self.launch_cli(build_transcribe_command(self.harvest_directory), "transcribe")
        else:
            self.set_running(False)
            self.finished_successfully = True
            self.status.set("Completed")
            self.open_button.configure(state="normal")
        if self.process is None and not self.cancel_requested and stage == "transcribe" and returncode == 0:
            self.set_running(False)
            self.finished_successfully = True
            self.status.set("Completed")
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
    root = tk.Tk()
    SpaceHarvesterApp(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
