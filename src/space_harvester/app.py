from __future__ import annotations

import ctypes
import sys

from space_harvester import cli, gui


def _hide_frozen_console() -> None:
    """Keep the double-click GUI launch console-free without breaking CLI pipes."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        ctypes.windll.user32.ShowWindow(console, 0)


def _run_yt_dlp(arguments: list[str]) -> int:
    """Expose bundled yt-dlp to frozen CLI subprocesses."""
    from yt_dlp import main as yt_dlp_main

    result = yt_dlp_main(arguments)
    return int(result or 0)


def main(argv: list[str] | None = None) -> int:
    """Run the GUI by default and expose the existing CLI inside a frozen exe."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--cli"]:
        return cli.main(arguments[1:])
    if arguments[:1] == ["--yt-dlp"]:
        return _run_yt_dlp(arguments[1:])
    gui.enable_high_dpi_awareness()
    _hide_frozen_console()
    return gui.main()


if __name__ == "__main__":
    raise SystemExit(main())
