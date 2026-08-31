from __future__ import annotations

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from space_harvester.core import HarvestError, _yt_dlp_prefix, classify_x_source, harvest_post_media, normalize_x_url, select_audio_format
from space_harvester.gui import build_harvest_command, display_log_line
from space_harvester.transcription import transcribe_harvest


POST_INFO = {
    "extractor_key": "Twitter",
    "id": "media-123",
    "title": "voice post",
    "duration": 46.2,
    "formats": [
        {"format_id": "video-720", "acodec": "aac", "vcodec": "avc1", "tbr": 2000},
        {"format_id": "audio-64", "acodec": "aac", "vcodec": "none", "abr": 64},
        {"format_id": "audio-128", "acodec": "aac", "vcodec": "none", "abr": 128},
    ],
}


class Segment:
    start = 0.0
    end = 1.0
    text = "voice"


class MediaClassificationTests(unittest.TestCase):
    def test_frozen_exe_uses_bundled_yt_dlp_entry(self) -> None:
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(_yt_dlp_prefix(), [sys.executable, "--yt-dlp"])

    def test_metadata_classifies_space_post_and_unsupported(self) -> None:
        self.assertEqual(classify_x_source({"extractor_key": "TwitterSpaces", "formats": []}), "space")
        self.assertEqual(classify_x_source(POST_INFO), "post_media")
        self.assertEqual(classify_x_source({"extractor_key": "Twitter", "formats": [{"format_id": "image", "acodec": "none"}]}), "unsupported")

    def test_audio_only_is_highest_quality_and_muxed_media_is_fallback(self) -> None:
        self.assertEqual(select_audio_format(POST_INFO)["format_id"], "audio-128")
        x_hls = {"formats": [{"format_id": "hls-audio-128000-Audio", "acodec": None, "audio_ext": "mp4", "vcodec": "none", "abr": 128}]}
        self.assertEqual(classify_x_source(x_hls), "post_media")
        self.assertEqual(select_audio_format(x_hls)["format_id"], "hls-audio-128000-Audio")
        fallback = {"formats": [{"format_id": "video", "acodec": "aac", "vcodec": "avc1", "tbr": 900}]}
        self.assertEqual(select_audio_format(fallback)["format_id"], "video")

    def test_normalize_extracts_one_embedded_x_url_and_rejects_multiple(self) -> None:
        url = "https://x.com/sasafemai/status/2088799785973383620?s=20"
        self.assertEqual(normalize_x_url(f"昨日 8:20{url}"), url)
        with self.assertRaises(HarvestError):
            normalize_x_url(f"{url} https://x.com/a/status/1")


class PostHarvestTests(unittest.TestCase):
    def test_post_harvest_generates_contract_and_is_idempotent(self) -> None:
        probe = {
            "source_url": "https://x.com/sasafemai/status/2088799785973383620?s=20",
            "source_type": "post_media",
            "info": POST_INFO,
        }

        def fake_run(command: list[str], **_kwargs: object) -> object:
            destination = Path(command[command.index("--output") + 1].replace("%(ext)s", "m4a"))
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(b"m4a")
            return type("Result", (), {"returncode": 0, "stderr": ""})()

        with TemporaryDirectory() as folder, patch("space_harvester.core.subprocess.run", side_effect=fake_run) as run:
            audio = harvest_post_media(probe, Path(folder), "ffmpeg")
            harvest = audio.parent
            metadata = json.loads((harvest / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(audio.name, "audio.m4a")
            self.assertEqual(metadata["source_type"], "x_post_media")
            self.assertEqual(metadata["post_id"], "2088799785973383620")
            self.assertEqual(metadata["media_id"], "media-123")
            self.assertEqual(metadata["status"], "completed")
            self.assertEqual(metadata["audio_path"], "audio.m4a")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(harvest_post_media(probe, Path(folder), "ffmpeg"), audio)
            self.assertEqual(run.call_count, 1)

    def test_post_metadata_uses_existing_transcription_contract(self) -> None:
        with TemporaryDirectory() as folder:
            harvest = Path(folder) / "2026-08-30_post"
            harvest.mkdir()
            (harvest / "audio.m4a").write_bytes(b"m4a")
            (harvest / "metadata.json").write_text(json.dumps({"source_url": "https://x.com/a/status/1", "source_type": "x_post_media"}), encoding="utf-8")

            class Model:
                def transcribe(self, _audio: str, **_kwargs: object) -> tuple[list[Segment], object]:
                    return [Segment()], object()

            transcript = transcribe_harvest(harvest, model_factory=lambda *_args: Model(), probe=lambda _audio: 1.0)
            self.assertTrue(transcript.is_file())


class PostGuiContractTests(unittest.TestCase):
    def test_gui_uses_same_harvest_cli_for_normal_post_and_translates_media_logs(self) -> None:
        command = build_harvest_command("https://x.com/a/status/1", r"D:\Audio")
        self.assertEqual(command[6], "harvest")
        self.assertEqual(display_log_line("[media] Downloading audio\n"), "[音源取得] 音声を取得しています\n")
        self.assertEqual(display_log_line("[resolve] Post media detected\n"), "[判定] 通常投稿のメディアを確認しました\n")