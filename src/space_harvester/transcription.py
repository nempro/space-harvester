"""Resumable, chunk-based local transcription for completed Space harvests."""

from __future__ import annotations

from hashlib import sha256
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable, Iterable, Protocol

from .core import atomic_json, now, read_json


ENGINE = "faster-whisper"
DEFAULT_MODEL = "large-v3"
DEFAULT_DEVICE = "cuda"
DEFAULT_COMPUTE_TYPE = "int8_float16"
DEFAULT_LANGUAGE = "ja"
DEFAULT_VAD = True
CORE_CHUNK_SECONDS = 300.0
GUARD_SECONDS = 5.0
EPSILON = 1e-6


class TranscriptionError(RuntimeError):
    pass


class SegmentLike(Protocol):
    start: float
    end: float
    text: str


class ModelLike(Protocol):
    def transcribe(self, audio: str, **kwargs: Any) -> tuple[Iterable[SegmentLike], Any]: ...


ModelFactory = Callable[[str, str, str], ModelLike]
Probe = Callable[[Path], float]


def probe_duration(audio: Path) -> float:
    ffprobe = shutil.which("ffprobe") or "ffprobe"
    try:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(audio)],
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise TranscriptionError("FFprobe が見つかりません。FFmpeg/FFprobe を PATH に追加してください。") from exc
    if result.returncode:
        raise TranscriptionError(f"音声の長さを確認できません: {result.stderr.strip()[:300]}")
    try:
        duration = float(result.stdout.strip())
    except ValueError as exc:
        raise TranscriptionError("FFprobe が有効な音声長を返しませんでした。") from exc
    if duration <= 0:
        raise TranscriptionError("音声の長さが0秒です。")
    return duration


def audio_identity(audio: Path, duration: float) -> dict[str, Any]:
    digest = sha256()
    with audio.open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return {
        "size_bytes": audio.stat().st_size,
        "sha256": digest.hexdigest(),
        "duration_seconds": round(duration, 6),
    }


def plan_chunks(duration: float, core_seconds: float = CORE_CHUNK_SECONDS, guard_seconds: float = GUARD_SECONDS) -> list[dict[str, Any]]:
    if duration <= 0 or core_seconds <= 0 or guard_seconds < 0:
        raise ValueError("duration/core_seconds/guard_seconds must be valid")
    chunks: list[dict[str, Any]] = []
    for index in range(math.ceil(duration / core_seconds)):
        core_start = index * core_seconds
        core_end = min(duration, core_start + core_seconds)
        chunks.append(
            {
                "index": index,
                "core_start": round(core_start, 6),
                "core_end": round(core_end, 6),
                "analysis_start": round(max(0.0, core_start - guard_seconds), 6),
                "analysis_end": round(min(duration, core_end + guard_seconds), 6),
                "status": "pending",
                "result_path": f"chunks/{index:06d}.json",
            }
        )
    return chunks


def settings(model: str, device: str, compute_type: str) -> dict[str, Any]:
    return {
        "engine": ENGINE,
        "model": model,
        "device": device,
        "compute_type": compute_type,
        "language": DEFAULT_LANGUAGE,
        "vad": DEFAULT_VAD,
        "core_chunk_seconds": CORE_CHUNK_SECONDS,
        "guard_seconds": GUARD_SECONDS,
    }


def _same_value(left: Any, right: Any) -> bool:
    if isinstance(left, float) or isinstance(right, float):
        return abs(float(left) - float(right)) <= EPSILON
    return left == right


def _is_compatible(manifest: dict[str, Any], identity: dict[str, Any], chosen: dict[str, Any]) -> bool:
    return all(_same_value(manifest.get(key), value) for key, value in identity.items()) and all(
        _same_value(manifest.get(key), value) for key, value in chosen.items()
    )


def _new_manifest(identity: dict[str, Any], chosen: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 1,
        "status": "running",
        "created_at": now(),
        "updated_at": now(),
        **identity,
        "audio_identity": identity,
        "audio_duration_seconds": identity["duration_seconds"],
        **chosen,
        "chunks": plan_chunks(identity["duration_seconds"]),
    }


def _result_is_valid(path: Path, chunk: dict[str, Any]) -> bool:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    required = ("index", "core_start", "core_end", "analysis_start", "analysis_end", "segments")
    if not all(key in result for key in required) or not isinstance(result["segments"], list):
        return False
    return all(_same_value(result[key], chunk[key]) for key in required[:-1])


def reconcile_chunks(manifest: dict[str, Any], work: Path) -> bool:
    """Invalidate missing/corrupt completed results. Return whether the manifest changed."""
    changed = False
    for chunk in manifest["chunks"]:
        result = work / chunk["result_path"]
        complete = chunk.get("status") == "completed" and _result_is_valid(result, chunk)
        if not complete and chunk.get("status") != "pending":
            chunk["status"] = "pending"
            changed = True
    return changed


def local_to_absolute(start: float, end: float, analysis_start: float) -> tuple[float, float]:
    return round(analysis_start + start, 6), round(analysis_start + end, 6)


def normalize_segment_times(start: float, end: float, chunk: dict[str, Any]) -> tuple[float, float]:
    """Normalize faster-whisper timestamps to source-audio time.

    Current faster-whisper `clip_timestamps` returns source timestamps, while
    other adapters may return clip-local timestamps. Both are accepted here.
    """
    analysis_start = float(chunk["analysis_start"])
    # `clip_timestamps` in current faster-whisper returns source-audio time.
    # A source timestamp at or beyond the clip start is therefore absolute; a
    # genuinely local timestamp starts near zero and needs the offset added.
    if analysis_start > 0 and start >= analysis_start - EPSILON:
        return round(start, 6), round(end, 6)
    return local_to_absolute(start, end, float(chunk["analysis_start"]))


def owns_segment(segment: dict[str, Any], chunk: dict[str, Any], is_last: bool) -> bool:
    midpoint = (float(segment["start"]) + float(segment["end"])) / 2
    if is_last:
        return float(chunk["core_start"]) - EPSILON <= midpoint <= float(chunk["core_end"]) + EPSILON
    return float(chunk["core_start"]) - EPSILON <= midpoint < float(chunk["core_end"]) - EPSILON


def _atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value, encoding="utf-8")
    os.replace(temporary, path)


def _load_model(model: str, device: str, compute_type: str) -> ModelLike:
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise TranscriptionError("文字起こし機能には `uv sync --extra transcription` が必要です。") from exc
    try:
        return WhisperModel(model, device=device, compute_type=compute_type)
    except Exception as exc:
        message = str(exc)
        cuda_problem = any(item.lower() in message.lower() for item in ("cublas", "cudnn", "cuda", "dll"))
        if device == "cuda" and cuda_problem:
            raise TranscriptionError(
                "GPU文字起こしに必要なCUDAランタイムを読み込めません。CUDA 12系のcuBLAS / cuDNN環境を確認してください。"
            ) from exc
        raise TranscriptionError(f"文字起こしモデルを読み込めません: {message[:300]}") from exc


def _transcribe_chunk(model: ModelLike, audio: Path, chunk: dict[str, Any]) -> list[dict[str, Any]]:
    clip = f"{chunk['analysis_start']},{chunk['analysis_end']}"
    try:
        raw_segments, _ = model.transcribe(
            str(audio),
            language=DEFAULT_LANGUAGE,
            beam_size=5,
            vad_filter=DEFAULT_VAD,
            clip_timestamps=clip,
            condition_on_previous_text=True,
        )
        segments = []
        for raw in raw_segments:
            start, end = normalize_segment_times(float(raw.start), float(raw.end), chunk)
            if end < start:
                raise TranscriptionError(f"chunk {chunk['index']} returned an invalid timestamp")
            segments.append({"start": start, "end": end, "text": str(raw.text).strip()})
        return segments
    except KeyboardInterrupt:
        raise
    except TranscriptionError:
        raise
    except Exception as exc:
        message = str(exc)
        if any(item.lower() in message.lower() for item in ("cublas", "cudnn", "cuda", "dll")):
            raise TranscriptionError(
                "GPU文字起こしに必要なCUDAランタイムを読み込めません。CUDA 12系のcuBLAS / cuDNN環境を確認してください。"
            ) from exc
        raise TranscriptionError(f"chunk {chunk['index']} の文字起こしに失敗しました: {message[:300]}") from exc


def _metadata_update(path: Path, metadata: dict[str, Any], **changes: Any) -> None:
    metadata.update(changes)
    metadata["updated_at"] = now()
    atomic_json(path, metadata)


def _read_completed_segments(manifest: dict[str, Any], work: Path) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    chunks = manifest["chunks"]
    for position, chunk in enumerate(chunks):
        result = json.loads((work / chunk["result_path"]).read_text(encoding="utf-8"))
        for segment in result["segments"]:
            if owns_segment(segment, chunk, position == len(chunks) - 1):
                selected.append(segment)
    selected.sort(key=lambda item: (float(item["start"]), float(item["end"])))
    deduplicated: list[dict[str, Any]] = []
    for segment in selected:
        if not segment["text"]:
            continue
        if deduplicated and segment["text"] == deduplicated[-1]["text"] and float(segment["start"]) <= float(deduplicated[-1]["end"]) + EPSILON:
            continue
        deduplicated.append(segment)
    return deduplicated


def _timestamp(seconds: float) -> str:
    total = max(0, round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def build_transcript(harvest: Path, metadata: dict[str, Any], manifest: dict[str, Any], work: Path) -> str:
    source = metadata.get("space_url") or metadata.get("source_url") or str(harvest / "audio.m4a")
    lines = [
        "# Transcript",
        "",
        f"- Source: {source}",
        f"- Space ID: {metadata.get('space_id') or ''}",
        f"- Duration: {_timestamp(float(manifest['audio_duration_seconds']))}",
        f"- Engine: {manifest['engine']}",
        f"- Model: {manifest['model']}",
        f"- Language: {manifest['language']}",
        "",
    ]
    current_minute: int | None = None
    for segment in _read_completed_segments(manifest, work):
        minute = int(float(segment["start"]) // 60)
        if minute != current_minute:
            current_minute = minute
            lines.extend((f"## {_timestamp(float(segment['start']))}", ""))
        lines.append(segment["text"])
    return "\n".join(lines).rstrip() + "\n"


def transcribe_harvest(
    harvest: Path,
    *,
    model: str = DEFAULT_MODEL,
    device: str = DEFAULT_DEVICE,
    compute_type: str = DEFAULT_COMPUTE_TYPE,
    force: bool = False,
    model_factory: ModelFactory = _load_model,
    probe: Probe = probe_duration,
) -> Path:
    harvest = harvest.resolve()
    audio = harvest / "audio.m4a"
    metadata_path = harvest / "metadata.json"
    if not harvest.is_dir() or not audio.is_file():
        raise TranscriptionError("harvest directory に audio.m4a が見つかりません。")
    metadata = read_json(metadata_path) or {}
    if audio.stat().st_size <= 0:
        raise TranscriptionError("audio.m4a が空です。")
    duration = probe(audio)
    identity = audio_identity(audio, duration)
    chosen = settings(model, device, compute_type)
    work = harvest / "work" / "transcription"
    manifest_path = work / "manifest.json"
    transcript_path = harvest / "transcript.md"
    existing = read_json(manifest_path)
    if existing and not _is_compatible(existing, identity, chosen):
        if not force:
            raise TranscriptionError("既存の文字起こし結果は音声または設定と一致しません。--force で安全に再生成してください。")
        manifest = _new_manifest(identity, chosen)
    elif existing:
        manifest = existing
        if force:
            manifest["status"] = "running"
            for chunk in manifest["chunks"]:
                chunk["status"] = "pending"
    else:
        manifest = _new_manifest(identity, chosen)
    changed = reconcile_chunks(manifest, work)
    completed = sum(chunk["status"] == "completed" for chunk in manifest["chunks"])
    if not force and manifest.get("status") == "completed" and completed == len(manifest["chunks"]) and transcript_path.is_file():
        print(f"[done] Already transcribed: {transcript_path}")
        return transcript_path
    manifest["status"] = "running"
    manifest["updated_at"] = now()
    atomic_json(manifest_path, manifest)
    _metadata_update(metadata_path, metadata, transcription_status="running", transcript_path="transcript.md", transcription_model=model, transcription_error=None)
    pending = [chunk for chunk in manifest["chunks"] if chunk["status"] != "completed"]
    print(f"[transcribe] {completed} completed / {len(pending)} remaining")
    try:
        if pending:
            print(f"[transcribe] Loading {model}")
            engine = model_factory(model, device, compute_type)
        else:
            engine = None
        for chunk in pending:
            print(f"[chunk] {chunk['index'] + 1}/{len(manifest['chunks'])}")
            result = {
                "index": chunk["index"],
                "core_start": chunk["core_start"],
                "core_end": chunk["core_end"],
                "analysis_start": chunk["analysis_start"],
                "analysis_end": chunk["analysis_end"],
                "segments": _transcribe_chunk(engine, audio, chunk),
            }
            atomic_json(work / chunk["result_path"], result)
            chunk["status"] = "completed"
            manifest["updated_at"] = now()
            atomic_json(manifest_path, manifest)
        transcript = build_transcript(harvest, metadata, manifest, work)
        _atomic_text(transcript_path, transcript)
        manifest["status"] = "completed"
        manifest["completed_at"] = now()
        manifest["updated_at"] = now()
        atomic_json(manifest_path, manifest)
        _metadata_update(
            metadata_path,
            metadata,
            transcription_status="completed",
            transcript_path="transcript.md",
            transcription_completed_at=now(),
            transcription_model=model,
            transcription_error=None,
        )
        print("[transcribe] transcript.md created")
        print(f"[done] {transcript_path}")
        return transcript_path
    except KeyboardInterrupt:
        manifest["status"] = "interrupted"
        manifest["updated_at"] = now()
        atomic_json(manifest_path, manifest)
        _metadata_update(metadata_path, metadata, transcription_status="interrupted", transcription_error=None)
        print("[resume] Interrupted. Re-run the same command to process remaining chunks.")
        raise
    except Exception as exc:
        manifest["status"] = "failed"
        manifest["updated_at"] = now()
        atomic_json(manifest_path, manifest)
        _metadata_update(metadata_path, metadata, transcription_status="failed", transcription_error=str(exc)[:500])
        raise
