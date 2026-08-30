from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

from .core import HarvestError, harvest
from .transcription import DEFAULT_COMPUTE_TYPE, DEFAULT_DEVICE, DEFAULT_MODEL, TranscriptionError, transcribe_harvest


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="strict")
    parser = argparse.ArgumentParser(prog="space-harvester", description="Resumable X audio harvester")
    sub = parser.add_subparsers(dest="command", required=True)
    harvest_parser = sub.add_parser("harvest", help="download one X Space or X post audio")
    harvest_parser.add_argument("url")
    harvest_parser.add_argument("--output", type=Path, default=Path("harvests"), help="harvest root directory")
    harvest_parser.add_argument("--bandwidth-limit", help="per-worker limit, e.g. 1M or 500K (default: 1M)")
    harvest_parser.add_argument("--keep-work", action="store_true", help="retain segments and ledger after completion")
    harvest_parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg") or "ffmpeg", help="path to ffmpeg executable")
    transcribe_parser = sub.add_parser("transcribe", help="transcribe one completed harvest")
    transcribe_parser.add_argument("harvest_directory", type=Path)
    transcribe_parser.add_argument("--model", default=DEFAULT_MODEL)
    transcribe_parser.add_argument("--device", default=DEFAULT_DEVICE)
    transcribe_parser.add_argument("--compute-type", default=DEFAULT_COMPUTE_TYPE)
    transcribe_parser.add_argument("--force", action="store_true", help="regenerate all chunks using these settings")
    args = parser.parse_args(argv)
    try:
        if args.command == "harvest":
            harvest(args.url, args.output, args.bandwidth_limit, args.keep_work, args.ffmpeg)
        else:
            transcribe_harvest(
                args.harvest_directory,
                model=args.model,
                device=args.device,
                compute_type=args.compute_type,
                force=args.force,
            )
        return 0
    except KeyboardInterrupt:
        return 130
    except (HarvestError, TranscriptionError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
