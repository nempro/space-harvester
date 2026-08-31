from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .hls import Playlist, PlaylistError, Segment, parse_playlist


class HarvestError(RuntimeError):
    pass


class AuthenticationRequired(HarvestError):
    pass


_X_URL = re.compile(
    r"https?://(?:www\.)?(?:x|twitter)\.com/(?:i/spaces/[A-Za-z0-9]+|[A-Za-z0-9_]+/status/\d+)(?:\?[^\s<>\"']*)?",
    re.IGNORECASE,
)

def now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def read_json(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def normalize_x_url(value: str) -> str:
    matches = [match.group(0).rstrip('.,;:!?)}]"') for match in _X_URL.finditer(value)]
    if len(matches) != 1:
        raise HarvestError("X投稿URLまたはX Space URLを指定してください。")
    return matches[0]


def _yt_dlp_prefix() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--yt-dlp"]
    return [sys.executable, "-X", "utf8", "-m", "yt_dlp"]


def _yt_dlp_json(source_url: str, format_selector: str | None = None) -> dict[str, Any]:
    command = _yt_dlp_prefix() + ["--ignore-config", "--no-warnings", "--no-playlist", "--skip-download"]
    if format_selector:
        command.extend(["--format", format_selector])
    command.extend(["--dump-single-json", source_url])
    try:
        result = subprocess.run(command, text=True, capture_output=True, encoding="utf-8", errors="strict")
    except FileNotFoundError as exc:
        raise HarvestError("yt-dlp が見つかりません。") from exc
    except UnicodeDecodeError as exc:
        raise HarvestError("yt-dlp の出力をUTF-8として読み取れませんでした。") from exc
    if result.returncode:
        message = result.stderr.strip()
        if any(code in message.lower() for code in ("401", "403", "login", "not authorized")):
            raise AuthenticationRequired("Xコンテンツの取得に認証が必要な可能性があります。公開状態またはXログイン状態を確認してください。")
        raise HarvestError(f"[resolve] yt-dlp failed: {redact(message)}")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise HarvestError("[resolve] yt-dlp did not return metadata") from exc
    if not isinstance(data, dict):
        raise HarvestError("[resolve] yt-dlp returned invalid metadata")
    return data


def _format_has_audio(format_info: dict[str, Any]) -> bool:
    return (
        str(format_info.get("acodec") or "none") != "none"
        or str(format_info.get("audio_ext") or "none") != "none"
    )


def _has_audio_format(info: dict[str, Any]) -> bool:
    formats = info.get("formats")
    candidates = formats if isinstance(formats, list) else [info]
    return any(isinstance(item, dict) and _format_has_audio(item) for item in candidates)


def classify_x_source(info: dict[str, Any]) -> str:
    """Classify yt-dlp metadata, never merely the URL spelling."""
    extractor = str(info.get("extractor_key") or info.get("extractor") or "").lower()
    if "space" in extractor:
        return "space"
    if _has_audio_format(info):
        return "post_media"
    return "unsupported"


def probe_x_source(source_url: str) -> dict[str, Any]:
    normalized = normalize_x_url(source_url)
    info = _yt_dlp_json(normalized)
    return {"source_url": normalized, "source_type": classify_x_source(info), "info": info}


def _format_quality(format_info: dict[str, Any]) -> tuple[float, float, float]:
    def number(name: str) -> float:
        value = format_info.get(name)
        return float(value) if isinstance(value, (int, float)) else 0.0

    return (number("abr"), number("tbr"), number("filesize_approx") or number("filesize"))


def select_audio_format(info: dict[str, Any]) -> dict[str, Any]:
    """Prefer the highest-quality audio-only format, then a muxed fallback."""
    raw_formats = info.get("formats")
    formats = [item for item in raw_formats if isinstance(item, dict)] if isinstance(raw_formats, list) else [info]
    with_audio = [item for item in formats if _format_has_audio(item) and item.get("format_id")]
    audio_only = [item for item in with_audio if str(item.get("vcodec") or "none") == "none"]
    selected = max(audio_only or with_audio, key=_format_quality, default=None)
    if not selected:
        raise HarvestError("このX投稿には保存可能な音声メディアが見つかりません。")
    return selected

def _safe_headers(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {"User-Agent": "Mozilla/5.0"}
    blocked = {"cookie", "authorization", "x-csrf-token"}
    result = {str(k): str(v) for k, v in raw.items() if str(k).lower() not in blocked}
    return result or {"User-Agent": "Mozilla/5.0"}


def resolve_space(source_url: str) -> dict[str, Any]:
    """Use yt-dlp as the moving X extraction layer. Signed URLs stay in memory."""
    normalize_x_url(source_url)
    command = _yt_dlp_prefix() + ["--ignore-config", "--no-warnings", "--no-playlist", "--skip-download", "--format", "ba", "--dump-single-json", source_url]
    try:
        result = subprocess.run(command, text=True, capture_output=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise HarvestError("[merge] FFmpeg was not found. Specify --ffmpeg or add it to PATH.") from exc
    if result.returncode:
        message = result.stderr.strip()
        if any(code in message for code in ("401", "403", "login", "not authorized")):
            raise AuthenticationRequired("Spaceの取得に認証が必要な可能性があります。公開状態またはXログイン状態を確認してください。")
        raise HarvestError(f"[resolve] yt-dlp failed: {redact(message)}")
    try:
        info = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise HarvestError("[resolve] yt-dlp did not return metadata") from exc
    stream_url = info.get("url")
    if not stream_url:
        raise HarvestError("[resolve] HLS playlist URL was not returned")
    space_id = str(info.get("id") or "")
    if not space_id:
        raise HarvestError("[resolve] Space ID was not returned")
    return {
        "source_url": source_url,
        "space_id": space_id,
        "space_url": f"https://x.com/i/spaces/{space_id}",
        "title": info.get("title") or "",
        "host": info.get("uploader") or info.get("channel") or "",
        "started_at": info.get("timestamp") and datetime.fromtimestamp(info["timestamp"], UTC).isoformat().replace("+00:00", "Z"),
        "ended_at": info.get("release_timestamp") and datetime.fromtimestamp(info["release_timestamp"], UTC).isoformat().replace("+00:00", "Z"),
        "duration_seconds": info.get("duration"),
        "stream_url": str(stream_url),
        "headers": _safe_headers(info.get("http_headers")),
    }


def redact(message: str) -> str:
    return re.sub(r"https?://[^\s]+", "<redacted-url>", message)[:500]


def fetch_text(url: str, headers: dict[str, str]) -> str:
    try:
        with urlopen(Request(url, headers=headers), timeout=30) as response:
            return response.read().decode("utf-8")
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise AuthenticationRequired("Spaceの取得に認証が必要な可能性があります。公開状態またはXログイン状態を確認してください。") from exc
        raise HarvestError(f"[playlist] HTTP {exc.code}") from exc
    except URLError as exc:
        raise HarvestError(f"[playlist] network error: {exc.reason}") from exc


def base_metadata(resolved: dict[str, Any]) -> dict[str, Any]:
    stamp = now()
    return {
        "source_url": resolved["source_url"], "space_url": resolved["space_url"], "space_id": resolved["space_id"],
        "title": resolved["title"], "host": resolved["host"], "started_at": resolved["started_at"], "ended_at": resolved["ended_at"],
        "duration_seconds": resolved["duration_seconds"], "status": "initializing", "download_method": "yt-dlp+hls-segment-ledger",
        "created_at": stamp, "updated_at": stamp, "download_started_at": None, "download_completed_at": None,
        "segment_total": 0, "segment_completed": 0, "audio_path": None, "error": None,
    }


def update_metadata(path: Path, metadata: dict[str, Any], **changes: Any) -> None:
    metadata.update(changes)
    metadata["updated_at"] = now()
    atomic_json(path, metadata)


def find_harvest(output: Path, space_id: str) -> Path:
    matches = sorted(output.glob(f"*_{space_id}"))
    return matches[0] if matches else output / f"{datetime.now().date().isoformat()}_{space_id}"


def reconcile_manifest(existing: dict[str, Any] | None, playlist: Playlist, segments_dir: Path) -> dict[str, Any]:
    prior = {entry["identity"]: entry for entry in (existing or {}).get("segments", [])}
    entries = []
    for segment in playlist.segments:
        old = prior.get(segment.identity, {})
        file = segments_dir / segment.filename
        complete = old.get("status") == "completed" and file.exists() and file.stat().st_size > 0
        entries.append({"index": segment.index, "identity": segment.identity, "filename": segment.filename,
                        "kind": segment.kind, "duration": segment.duration, "byte_range": segment.byte_range,
                        "status": "completed" if complete else "pending", "size": file.stat().st_size if complete else None})
    return {"space_id": existing.get("space_id") if existing else None, "playlist_identity": playlist.identity, "segments": entries}


def _download_segment(segment: Segment, target: Path, headers: dict[str, str], limit: int | None) -> int:
    request_headers = dict(headers)
    if segment.byte_range:
        length, marker, offset = segment.byte_range.partition("@")
        if not marker or not length.isdigit() or not offset.isdigit():
            raise HarvestError(f"[download] segment {segment.index}: unsupported byte range")
        request_headers["Range"] = f"bytes={offset}-{int(offset) + int(length) - 1}"
    partial = target.with_name(target.name + ".part")
    partial.unlink(missing_ok=True)
    started = time.monotonic()
    copied = 0
    try:
        with urlopen(Request(segment.source_url, headers=request_headers), timeout=60) as response, partial.open("wb") as file:
            while block := response.read(64 * 1024):
                file.write(block)
                copied += len(block)
                if limit:
                    delay = copied / limit - (time.monotonic() - started)
                    if delay > 0:
                        time.sleep(delay)
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise AuthenticationRequired("Spaceの取得に認証が必要な可能性があります。公開状態またはXログイン状態を確認してください。") from exc
        raise HarvestError(f"[download] segment {segment.index}: HTTP {exc.code}") from exc
    except URLError as exc:
        raise HarvestError(f"[download] segment {segment.index}: network error") from exc
    if copied <= 0 or not partial.exists() or partial.stat().st_size <= 0:
        raise HarvestError(f"[download] segment {segment.index}: zero-byte response")
    os.replace(partial, target)
    return copied


def parse_bandwidth(value: str | None) -> int | None:
    if value is None:
        return 1024 * 1024
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([KMGkmg]?)", value)
    if not match or float(match.group(1)) <= 0:
        raise HarvestError("--bandwidth-limit は 1M / 500K / 1048576 の形式で指定してください。")
    return int(float(match.group(1)) * {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3}[match.group(2).upper()])


def merge_and_verify(ffmpeg: str, playlist_path: Path, output: Path) -> dict[str, Any]:
    temp = output.with_name(output.stem + ".tmp" + output.suffix)
    temp.unlink(missing_ok=True)
    command = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-protocol_whitelist", "file,crypto,data", "-i", str(playlist_path), "-map", "0:a?", "-c", "copy", str(temp)]
    try:
        result = subprocess.run(command, text=True, capture_output=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise HarvestError("[merge] FFmpeg was not found. Specify --ffmpeg or add it to PATH.") from exc
    if result.returncode or not temp.exists() or temp.stat().st_size <= 0:
        raise HarvestError(f"[merge] FFmpeg failed: {redact(result.stderr)}")
    ffprobe = str(Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix))
    try:
        probe = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,codec_name", "-of", "json", str(temp)], text=True, capture_output=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as exc:
        raise HarvestError("[verify] FFprobe was not found beside FFmpeg.") from exc
    try:
        data = json.loads(probe.stdout)
        duration = float(data["format"]["duration"])
        audio = next(stream for stream in data.get("streams", []) if stream.get("codec_type") == "audio")
    except (KeyError, StopIteration, ValueError, json.JSONDecodeError) as exc:
        raise HarvestError("[verify] FFprobe could not validate an audio stream") from exc
    if duration <= 0:
        raise HarvestError("[verify] Audio duration is zero")
    os.replace(temp, output)
    return {"duration": duration, "codec": audio.get("codec_name"), "size": output.stat().st_size}


def harvest(source_url: str, output_root: Path, bandwidth: str | None, keep_work: bool, ffmpeg: str) -> Path:
    print("[resolve] Resolving Space")
    resolved = resolve_space(source_url)
    harvest_dir = find_harvest(output_root, resolved["space_id"])
    metadata_path = harvest_dir / "metadata.json"
    audio_path = harvest_dir / "audio.m4a"
    metadata = read_json(metadata_path) or base_metadata(resolved)
    if metadata.get("status") == "completed" and audio_path.exists() and audio_path.stat().st_size > 0:
        print(f"[done] Already completed: {audio_path}")
        return audio_path
    harvest_dir.mkdir(parents=True, exist_ok=True)
    update_metadata(metadata_path, metadata, source_url=source_url, space_url=resolved["space_url"], space_id=resolved["space_id"],
                    title=resolved["title"], host=resolved["host"], status="resolving", error=None)
    work = harvest_dir / "work"
    segment_dir = work / "segments"
    segment_dir.mkdir(parents=True, exist_ok=True)
    try:
        print(f"[resolve] Space {resolved['space_id']}")
        playlist = parse_playlist(fetch_text(resolved["stream_url"], resolved["headers"]), resolved["stream_url"])
        (work / "playlist.m3u8").write_text(playlist.normalized_text, encoding="utf-8")
        manifest_path = work / "manifest.json"
        manifest = reconcile_manifest(read_json(manifest_path), playlist, segment_dir)
        manifest["space_id"] = resolved["space_id"]
        atomic_json(manifest_path, manifest)
        completed = sum(item["status"] == "completed" for item in manifest["segments"])
        update_metadata(metadata_path, metadata, status="downloading", segment_total=len(manifest["segments"]), segment_completed=completed,
                        download_started_at=metadata.get("download_started_at") or now())
        print(f"[playlist] {len(manifest['segments'])} segments")
        print(f"[resume] {completed} completed / {len(manifest['segments']) - completed} remaining")
        by_identity = {item["identity"]: item for item in manifest["segments"]}
        limit = parse_bandwidth(bandwidth)
        downloaded = 0
        for position, segment in enumerate(playlist.segments, start=1):
            entry = by_identity[segment.identity]
            if entry["status"] == "completed":
                continue
            size = _download_segment(segment, segment_dir / segment.filename, resolved["headers"], limit)
            entry.update(status="completed", size=size)
            atomic_json(manifest_path, manifest)
            downloaded += 1
            completed += 1
            update_metadata(metadata_path, metadata, segment_completed=completed)
            if downloaded == 1 or downloaded % 25 == 0 or completed == len(manifest["segments"]):
                print(f"[download] {completed}/{len(manifest['segments'])}")
        print("[merge] Creating audio.m4a")
        update_metadata(metadata_path, metadata, status="merging")
        verification = merge_and_verify(ffmpeg, work / "playlist.m3u8", audio_path)
        update_metadata(metadata_path, metadata, status="completed", segment_completed=completed, audio_path=str(audio_path),
                        duration_seconds=verification["duration"], download_completed_at=now(), error=None)
        print(f"[verify] duration={verification['duration']:.1f}s codec={verification['codec']}")
        print(f"[done] {audio_path}")
        if not keep_work:
            shutil.rmtree(work)
        return audio_path
    except KeyboardInterrupt:
        update_metadata(metadata_path, metadata, status="interrupted", error=None)
        print("[resume] Interrupted. Re-run the same URL to continue.")
        raise
    except Exception as exc:
        update_metadata(metadata_path, metadata, status="failed", error=redact(str(exc)))
        raise

# Keep the established Space implementation intact behind the content router.
harvest_space = harvest


def _post_id(source_url: str) -> str:
    match = re.search(r"/status/(\d+)", source_url)
    if not match:
        raise HarvestError("通常投稿の投稿IDを取得できませんでした。")
    return match.group(1)


def resolve_post_media(probe: dict[str, Any]) -> dict[str, Any]:
    source_url = str(probe["source_url"])
    info = probe["info"]
    if not isinstance(info, dict):
        raise HarvestError("通常投稿のmetadataが不正です。")
    selected = select_audio_format(info)
    media_id = str(info.get("id") or "")
    if not media_id:
        raise HarvestError("通常投稿のmedia IDを取得できませんでした。")
    return {
        "source_url": source_url,
        "source_type": "x_post_media",
        "post_id": _post_id(source_url),
        "media_id": media_id,
        "title": str(info.get("title") or ""),
        "duration_seconds": info.get("duration"),
        "format_id": str(selected["format_id"]),
        "audio_only": str(selected.get("vcodec") or "none") == "none",
    }


def base_post_metadata(resolved: dict[str, Any]) -> dict[str, Any]:
    stamp = now()
    return {
        "source_url": resolved["source_url"],
        "source_type": "x_post_media",
        "post_id": resolved["post_id"],
        "media_id": resolved["media_id"],
        "title": resolved["title"],
        "duration_seconds": resolved["duration_seconds"],
        "status": "initializing",
        "download_method": "yt-dlp+ffmpeg-audio-extraction",
        "created_at": stamp,
        "updated_at": stamp,
        "download_started_at": None,
        "download_completed_at": None,
        "audio_path": "audio.m4a",
        "error": None,
    }


def _post_is_completed(metadata: dict[str, Any], resolved: dict[str, Any], audio_path: Path) -> bool:
    return (
        metadata.get("status") == "completed"
        and metadata.get("source_type") == "x_post_media"
        and metadata.get("post_id") == resolved["post_id"]
        and metadata.get("media_id") == resolved["media_id"]
        and audio_path.exists()
        and audio_path.stat().st_size > 0
    )


def harvest_post_media(probe: dict[str, Any], output_root: Path, ffmpeg: str) -> Path:
    resolved = resolve_post_media(probe)
    harvest_dir = find_harvest(output_root, resolved["post_id"])
    metadata_path = harvest_dir / "metadata.json"
    audio_path = harvest_dir / "audio.m4a"
    metadata = read_json(metadata_path) or base_post_metadata(resolved)
    if _post_is_completed(metadata, resolved, audio_path):
        print(f"[done] Already completed: {audio_path}")
        return audio_path
    harvest_dir.mkdir(parents=True, exist_ok=True)
    update_metadata(
        metadata_path,
        metadata,
        source_url=resolved["source_url"],
        source_type="x_post_media",
        post_id=resolved["post_id"],
        media_id=resolved["media_id"],
        title=resolved["title"],
        duration_seconds=resolved["duration_seconds"],
        status="downloading",
        audio_path="audio.m4a",
        download_started_at=metadata.get("download_started_at") or now(),
        error=None,
    )
    output_template = harvest_dir / "audio.%(ext)s"
    command = _yt_dlp_prefix() + [
        "--ignore-config",
        "--no-warnings",
        "--no-playlist",
        "--format",
        resolved["format_id"],
        "--extract-audio",
        "--audio-format",
        "m4a",
        "--output",
        str(output_template),
        resolved["source_url"],
    ]
    if Path(ffmpeg).exists():
        command.extend(["--ffmpeg-location", str(Path(ffmpeg).parent)])
    try:
        selection = "audio-only" if resolved["audio_only"] else "video fallback"
        print(f"[media] Selected {selection} format: {resolved['format_id']}")
        print("[media] Downloading audio")
        result = subprocess.run(command, text=True, capture_output=True, encoding="utf-8", errors="strict")
        if result.returncode:
            message = result.stderr.strip()
            if any(code in message.lower() for code in ("401", "403", "login", "not authorized")):
                raise AuthenticationRequired("X投稿メディアの取得に認証が必要な可能性があります。公開状態またはXログイン状態を確認してください。")
            raise HarvestError(f"[media] yt-dlp failed: {redact(message)}")
        if not audio_path.exists() or audio_path.stat().st_size <= 0:
            raise HarvestError("[media] audio.m4a was not created")
        update_metadata(
            metadata_path,
            metadata,
            status="completed",
            audio_path="audio.m4a",
            download_completed_at=now(),
            error=None,
        )
        print("[media] audio.m4a created")
        print(f"[done] {audio_path}")
        return audio_path
    except KeyboardInterrupt:
        update_metadata(metadata_path, metadata, status="interrupted", error=None)
        print("[resume] Interrupted. Re-run the same URL to continue.")
        raise
    except Exception as exc:
        update_metadata(metadata_path, metadata, status="failed", error=redact(str(exc)))
        raise


def harvest(source_url: str, output_root: Path, bandwidth: str | None, keep_work: bool, ffmpeg: str) -> Path:
    print("[resolve] Resolving X URL")
    probe = probe_x_source(source_url)
    source_type = probe["source_type"]
    if source_type == "space":
        print("[resolve] X Space detected")
        return harvest_space(probe["source_url"], output_root, bandwidth, keep_work, ffmpeg)
    if source_type == "post_media":
        print("[resolve] Post media detected")
        return harvest_post_media(probe, output_root, ffmpeg)
    raise HarvestError("このX URLはSpaceまたは音声付き投稿メディアとしてサポートされていません。")
