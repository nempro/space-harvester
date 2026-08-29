from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from space_harvester.core import reconcile_manifest
from space_harvester.hls import parse_playlist


class ResumeIntegrationTests(unittest.TestCase):
    def test_refreshed_playlist_keeps_completed_segments_and_downloads_missing(self) -> None:
        with TemporaryDirectory() as folder:
            segments = Path(folder) / "segments"
            segments.mkdir()
            first = parse_playlist("""#EXTM3U
#EXT-X-MEDIA-SEQUENCE:100
#EXTINF:1.0,
one.aac?signature=old
#EXTINF:1.0,
two.aac?signature=old
#EXT-X-ENDLIST
""", "https://example.test/old.m3u8?signature=old")
            (segments / first.segments[0].filename).write_bytes(b"complete")
            manifest = reconcile_manifest(None, first, segments)
            manifest["segments"][0]["status"] = "completed"
            refreshed = parse_playlist("""#EXTM3U
#EXT-X-MEDIA-SEQUENCE:100
#EXTINF:1.0,
one.aac?signature=new
#EXTINF:1.0,
two.aac?signature=new
#EXT-X-ENDLIST
""", "https://example.test/new.m3u8?signature=new")
            resumed = reconcile_manifest(manifest, refreshed, segments)
            self.assertEqual(sum(x["status"] == "completed" for x in resumed["segments"]), 1)
            self.assertEqual(sum(x["status"] == "pending" for x in resumed["segments"]), 1)
            self.assertEqual(first.identity, refreshed.identity)

