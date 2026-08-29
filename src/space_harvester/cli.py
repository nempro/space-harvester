from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys

from .core import HarvestError, harvest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="space-harvester", description="Resumable X Space audio harvester")
    sub = parser.add_subparsers(dest="command", required=True)
    harvest_parser = sub.add_parser("harvest", help="download one ended X Space")
    harvest_parser.add_argument("url")
    harvest_parser.add_argument("--output", type=Path, default=Path("harvests"), help="harvest root directory")
    harvest_parser.add_argument("--bandwidth-limit", help="per-worker limit, e.g. 1M or 500K (default: 1M)")
    harvest_parser.add_argument("--keep-work", action="store_true", help="retain segments and ledger after completion")
    harvest_parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg") or "ffmpeg", help="path to ffmpeg executable")
    args = parser.parse_args(argv)
    try:
        harvest(args.url, args.output, args.bandwidth_limit, args.keep_work, args.ffmpeg)
        return 0
    except KeyboardInterrupt:
        return 130
    except HarvestError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
