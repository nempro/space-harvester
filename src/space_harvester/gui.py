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
from typing import Callable


_PROGRESS = re.compile(r"^\[download\] (\d+)/(\d+)$")
_PLAYLIST = re.compile(r"^\[playlist\] (\d+) segments$")
_RESUME = re.compile(r"^\[resume\] (\d+) completed / (\d+) remaining$")


def build_harvest_command(url: str, output: str) -> list[str]:
    """Return the sole GUI-to-CLI contract; acquisition remains in cli.py."""
    return [
        sys.executable, "-u", "-m", "space_harvester.cli", "harvest",
        url, "--output", output, "--keep-work",
    ]


class SpaceHarvesterApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("Space Harvester")
        root.minsize(650, 430)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(4, weight=1)

        self.url = tk.StringVar()
        self.output = tk.StringVar(value=str(Path.cwd() / "harvests"))
        self.status = tk.StringVar(value="Ready")
        self.process: subprocess.Popen[str] | None = None
        self.events: Queue[str | None] = Queue()
        self.cancel_requested = False
        self.finished_successfully = False
        self.progress_total = 0

        ttk.Label(root, text="X Space URL").grid(row=0, column=0, padx=10, pady=(12, 6), sticky="w")
        self.url_entry = ttk.Entry(root, textvariable=self.url)
        self.url_entry.grid(row=0, column=1, columnspan=2, padx=(0, 10), pady=(12, 6), sticky="ew")

        ttk.Label(root, text="Save location").grid(row=1, column=0, padx=10, pady=6, sticky="w")
        self.output_entry = ttk.Entry(root, textvariable=self.output)
        self.output_entry.grid(row=1, column=1, padx=(0, 6), pady=6, sticky="ew")
        self.browse_button = ttk.Button(root, text="Browse…", command=self.choose_output)
        self.browse_button.grid(row=1, column=2, padx=(0, 10), pady=6)

        controls = ttk.Frame(root)
        controls.grid(row=2, column=0, columnspan=3, padx=10, pady=6, sticky="w")
        self.start_button = ttk.Button(controls, text="Start", command=self.start)
        self.start_button.grid(row=0, column=0)
        self.cancel_button = ttk.Button(controls, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.grid(row=0, column=1, padx=(8, 0))
        self.open_button = ttk.Button(controls, text="Open save folder", command=self.open_output, state="disabled")
        self.open_button.grid(row=0, column=2, padx=(8, 0))

        ttk.Label(root, textvariable=self.status).grid(row=3, column=0, columnspan=3, padx=10, pady=(4, 2), sticky="w")
        self.progress = ttk.Progressbar(root, mode="determinate")
        self.progress.grid(row=4, column=0, columnspan=3, padx=10, pady=(0, 6), sticky="ew")

        self.log = tk.Text(root, height=16, wrap="word", state="disabled")
        self.log.grid(row=5, column=0, columnspan=3, padx=10, pady=(0, 10), sticky="nsew")
        root.rowconfigure(5, weight=1)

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
        self.progress_total = 0
        self.progress.configure(value=0, maximum=1)
        try:
            self.append_log("[gui] Starting CLI\n")
            self.set_running(True)
            self.process = subprocess.Popen(
                build_harvest_command(url, output),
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
            self.report_gui_error("Could not start CLI", exc)
            return
        except Exception as exc:
            self.report_gui_error("Unexpected error while starting", exc)
            return
        Thread(target=self.read_output, daemon=True).start()
        self.root.after(100, self.drain_events)

    def read_output(self) -> None:
        try:
            assert self.process and self.process.stdout
            for line in self.process.stdout:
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
        else:
            self.root.after(100, self.drain_events)

    def handle_line(self, line: str) -> None:
        self.append_log(line)
        text = line.strip()
        playlist = _PLAYLIST.match(text)
        resume = _RESUME.match(text)
        progress = _PROGRESS.match(text)
        if playlist:
            self.progress_total = int(playlist.group(1))
            self.progress.configure(maximum=self.progress_total)
            self.status.set(f"Playlist: {self.progress_total} segments")
        elif resume:
            completed, remaining = map(int, resume.groups())
            self.progress_total = completed + remaining
            self.progress.configure(maximum=max(self.progress_total, 1), value=completed)
            self.status.set(f"Resume: {completed} completed / {remaining} remaining")
        elif progress:
            completed, total = map(int, progress.groups())
            self.progress.configure(maximum=total, value=completed)
            self.status.set(f"Downloading: {completed}/{total}")
        elif text.startswith("[merge]"):
            self.status.set("Merging audio…")
        elif text.startswith("[verify]"):
            self.status.set("Verifying audio…")

    def cancel(self) -> None:
        if not self.process or self.process.poll() is not None:
            return
        self.cancel_requested = True
        self.status.set("Cancel requested; preserving completed segments…")
        self.cancel_button.configure(state="disabled")
        try:
            self.process.send_signal(signal.CTRL_BREAK_EVENT)
        except (AttributeError, OSError):
            self.process.terminate()
        self.root.after(1500, self.force_stop_if_needed)

    def force_stop_if_needed(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()

    def finish(self) -> None:
        assert self.process
        returncode = self.process.wait()
        self.set_running(False)
        if self.cancel_requested:
            self.status.set("Cancelled. Start again with the same URL to resume.")
            self.append_log("[gui] Cancelled; completed segments were retained.\n")
        elif returncode == 0:
            self.finished_successfully = True
            self.status.set("Completed")
            self.open_button.configure(state="normal")
        else:
            self.status.set(f"Failed (CLI exit {returncode})")
        self.process = None

    def set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.start_button.configure(state=state)
        self.url_entry.configure(state=state)
        self.output_entry.configure(state=state)
        self.browse_button.configure(state=state)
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

