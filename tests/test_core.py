from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from space_harvester.core import atomic_json, parse_bandwidth, reconcile_manifest
from space_harvester.hls import parse_playlist


PLAYLIST = """#EXTM3U
#EXT-X-MEDIA-SEQUENCE:7
#EXTINF:1.0,
a.aac?expired=one
#EXTINF:1.0,
b.aac?expired=one
#EXT-X-ENDLIST
"""


class StateTests(unittest.TestCase):
    def test_atomic_json_replaces_previous_valid_state(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "metadata.json"
            atomic_json(path, {"status": "initializing"})
            atomic_json(path, {"status": "downloading", "segment_completed": 1})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["status"], "downloading")
            self.assertFalse(path.with_name("metadata.json.tmp").exists())

    def test_reconcile_skips_only_completed_nonempty_file(self) -> None:
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            playlist = parse_playlist(PLAYLIST, "https://example.test/list.m3u8?signature=first")
            first = playlist.segments[0]
            (directory / first.filename).write_bytes(b"audio")
            existing = {"space_id": "space", "segments": [{"identity": first.identity, "status": "completed"}]}
            reconciled = reconcile_manifest(existing, playlist, directory)
            self.assertEqual(reconciled["segments"][0]["status"], "completed")
            self.assertEqual(reconciled["segments"][1]["status"], "pending")
            (directory / (playlist.segments[1].filename + ".part")).write_bytes(b"partial")
            reconciled = reconcile_manifest(existing, playlist, directory)
            self.assertEqual(reconciled["segments"][1]["status"], "pending")

    def test_bandwidth_parser(self) -> None:
        self.assertEqual(parse_bandwidth("1M"), 1024 * 1024)
        self.assertEqual(parse_bandwidth("500K"), 500 * 1024)
        self.assertEqual(parse_bandwidth(None), 1024 * 1024)

