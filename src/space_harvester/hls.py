from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import PurePosixPath
from urllib.parse import urljoin, urlsplit, urlunsplit
import re


class PlaylistError(ValueError):
    pass


@dataclass(frozen=True)
class Segment:
    index: int
    identity: str
    filename: str
    source_url: str
    duration: float | None
    byte_range: str | None
    kind: str = "media"


@dataclass(frozen=True)
class Playlist:
    segments: list[Segment]
    normalized_text: str
    identity: str


_URI = re.compile(r'URI=(?:"(?P<quoted>[^"]+)"|(?P<plain>[^,]+))')


def without_query(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _extension(uri: str) -> str:
    suffix = PurePosixPath(urlsplit(uri).path).suffix.lower()
    return suffix if suffix and len(suffix) <= 8 else ".bin"


def _map_uri(line: str) -> str | None:
    match = _URI.search(line)
    return (match.group("quoted") or match.group("plain")) if match else None


def parse_playlist(text: str, playlist_url: str) -> Playlist:
    """Parse an ended HLS media playlist without retaining signed URLs."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    if not lines or lines[0] != "#EXTM3U":
        raise PlaylistError("Expected an HLS playlist (#EXTM3U)")
    if any(line.startswith("#EXT-X-STREAM-INF") for line in lines):
        raise PlaylistError("Expected a media playlist, received a master playlist")
    for line in lines:
        if line.startswith("#EXT-X-KEY") and "METHOD=NONE" not in line:
            raise PlaylistError("Encrypted HLS playlists are not supported")

    media_sequence = 0
    for line in lines:
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            media_sequence = int(line.split(":", 1)[1])
            break

    segments: list[Segment] = []
    normalized: list[str] = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-MEDIA-SEQUENCE:0"]
    pending_duration: float | None = None
    pending_range: str | None = None
    media_index = 0
    init_index = 0

    for line in lines[1:]:
        if not line:
            continue
        if line.startswith("#EXT-X-MAP:"):
            uri = _map_uri(line)
            if not uri:
                raise PlaylistError("EXT-X-MAP has no URI")
            source = urljoin(playlist_url, uri)
            path = urlsplit(source).path
            identity = f"init:{path}:{pending_range or ''}"
            filename = f"init-{init_index:03d}{_extension(uri)}"
            init_index += 1
            segments.append(Segment(-init_index, identity, filename, source, None, pending_range, "init"))
            normalized.append(f'#EXT-X-MAP:URI="segments/{filename}"')
            continue
        if line.startswith("#EXTINF:"):
            try:
                pending_duration = float(line.split(":", 1)[1].split(",", 1)[0])
            except ValueError as exc:
                raise PlaylistError("Invalid EXTINF duration") from exc
            continue
        if line.startswith("#EXT-X-BYTERANGE:"):
            pending_range = line.split(":", 1)[1]
            continue
        if line.startswith("#"):
            if line.startswith(("#EXT-X-TARGETDURATION", "#EXT-X-PLAYLIST-TYPE", "#EXT-X-ENDLIST", "#EXT-X-DISCONTINUITY")):
                normalized.append(line)
            continue
        if pending_duration is None:
            raise PlaylistError("Media URI without EXTINF")
        source = urljoin(playlist_url, line)
        path = urlsplit(source).path
        sequence = media_sequence + media_index
        identity = f"media:{sequence}:{path}:{pending_duration:.6f}:{pending_range or ''}"
        filename = f"{media_index:06d}{_extension(line)}"
        segments.append(Segment(media_index, identity, filename, source, pending_duration, pending_range))
        normalized.extend((f"#EXTINF:{pending_duration:.6f},", f"segments/{filename}"))
        pending_duration = None
        pending_range = None
        media_index += 1

    if not media_index:
        raise PlaylistError("Playlist contains no media segments")
    normalized.append("#EXT-X-ENDLIST")
    normalized_text = "\n".join(normalized) + "\n"
    playlist_identity = sha256("\n".join(item.identity for item in segments).encode()).hexdigest()
    return Playlist(segments, normalized_text, playlist_identity)
