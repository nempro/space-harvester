"""Phase 3A-only faster-whisper benchmark utility; not an application pipeline."""

from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass, asdict
from datetime import timedelta
import json
from pathlib import Path
import subprocess
import threading
import time
from typing import Any

from faster_whisper import WhisperModel


@dataclass
class SegmentRecord:
    start: float
    end: float
    text: str


class MetricsSampler:
    def __init__(self) -> None:
        self.peak_vram_mib = 0
        self.peak_gpu_util = 0
        self.peak_rss_mib = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self._sample()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(0.5)

    def _sample(self) -> None:
        self.peak_rss_mib = max(self.peak_rss_mib, process_rss_mib())
        try:
            output = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip().splitlines()[0]
            memory, utilization = [int(value.strip()) for value in output.split(",")]
            self.peak_vram_mib = max(self.peak_vram_mib, memory)
            self.peak_gpu_util = max(self.peak_gpu_util, utilization)
        except (FileNotFoundError, subprocess.CalledProcessError, IndexError, ValueError):
            pass


def process_rss_mib() -> int:
    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_ulong),
            ("PageFaultCount", ctypes.c_ulong),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    ok = psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    return round(counters.WorkingSetSize / 1024 / 1024) if ok else 0


def duration_seconds(path: Path) -> float:
    output = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        text=True,
    )
    return float(output.strip())


def format_timestamp(seconds: float) -> str:
    whole = max(0, round(seconds))
    return str(timedelta(seconds=whole)).zfill(8)


def write_markdown(path: Path, source: Path, metrics: dict[str, Any], segments: list[SegmentRecord]) -> None:
    lines = [
        "# Transcript",
        "",
        f"Source: {source}",
        f"Duration: {format_timestamp(metrics['audio_duration_seconds'])}",
        f"Engine: faster-whisper",
        f"Model: {metrics['model']}",
        f"Compute: {metrics['compute_type']}",
        f"Language: {metrics['language']}",
        f"VAD: {metrics['vad_filter']}",
        "",
    ]
    last_minute = None
    for segment in segments:
        minute = int(segment.start // 60)
        if minute != last_minute:
            lines.extend((f"## {format_timestamp(segment.start)}", ""))
            last_minute = minute
        lines.append(segment.text.strip())
    path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")


def transcribe(model: WhisperModel, audio: Path, start: float, end: float | None, language: str, vad: bool) -> list[SegmentRecord]:
    clip = str(start) if end is None else f"{start},{end}"
    segments, _ = model.transcribe(
        str(audio),
        language=language,
        beam_size=5,
        vad_filter=vad,
        clip_timestamps=clip,
        condition_on_previous_text=True,
    )
    return [SegmentRecord(segment.start, segment.end, segment.text) for segment in segments]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--compute-type", default="float16")
    parser.add_argument("--language", default="ja")
    parser.add_argument("--vad-filter", action="store_true")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--end", type=float)
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)
    audio_seconds = (args.end - args.start) if args.end is not None else duration_seconds(args.audio)
    model = WhisperModel(args.model, device="cuda", compute_type=args.compute_type)
    sampler = MetricsSampler()
    sampler.start()
    started = time.perf_counter()
    try:
        records = transcribe(model, args.audio, args.start, args.end, args.language, args.vad_filter)
    finally:
        sampler.stop()
    elapsed = time.perf_counter() - started
    metrics = {
        "engine": "faster-whisper",
        "model": args.model,
        "compute_type": args.compute_type,
        "language": args.language,
        "vad_filter": args.vad_filter,
        "audio_duration_seconds": audio_seconds,
        "processing_seconds": elapsed,
        "realtime_factor": elapsed / audio_seconds,
        "peak_vram_mib": sampler.peak_vram_mib,
        "peak_gpu_util_percent": sampler.peak_gpu_util,
        "peak_rss_mib": sampler.peak_rss_mib,
        "segment_count": len(records),
        "transcript_duration_seconds": max((item.end for item in records), default=0),
    }
    (args.output / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output / "segments.json").write_text(json.dumps([asdict(item) for item in records], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_markdown(args.output / "transcript.md", args.audio, metrics, records)
    print(json.dumps(metrics, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
