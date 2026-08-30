from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from space_harvester.transcription import (
    DEFAULT_COMPUTE_TYPE,
    DEFAULT_DEVICE,
    DEFAULT_MODEL,
    TranscriptionError,
    local_to_absolute,
    normalize_segment_times,
    owns_segment,
    plan_chunks,
    transcribe_harvest,
)


class FakeSegment:
    def __init__(self, start: float, end: float, text: str) -> None:
        self.start = start
        self.end = end
        self.text = text


class FakeModel:
    def __init__(self, fail_on_call: int | None = None) -> None:
        self.calls: list[str] = []
        self.fail_on_call = fail_on_call

    def transcribe(self, _audio: str, **kwargs: object) -> tuple[list[FakeSegment], object]:
        self.calls.append(str(kwargs["clip_timestamps"]))
        if self.fail_on_call == len(self.calls):
            raise KeyboardInterrupt
        start = float(str(kwargs["clip_timestamps"]).split(",")[0])
        # Return local timestamps so the pipeline must add analysis_start.
        return [FakeSegment(5.0, 10.0, f"chunk at {start:.0f}")], object()


def factory_for(model: FakeModel):
    def factory(requested_model: str, device: str, compute_type: str) -> FakeModel:
        assert requested_model == DEFAULT_MODEL
        assert device == DEFAULT_DEVICE
        assert compute_type == DEFAULT_COMPUTE_TYPE
        return model

    return factory


class TranscriptionPlanningTests(unittest.TestCase):
    def test_chunk_planning_clips_first_and_last_guards(self) -> None:
        chunks = plan_chunks(610.0)
        self.assertEqual(len(chunks), 3)
        self.assertEqual((chunks[0]["core_start"], chunks[0]["core_end"], chunks[0]["analysis_start"], chunks[0]["analysis_end"]), (0.0, 300.0, 0.0, 305.0))
        self.assertEqual((chunks[1]["core_start"], chunks[1]["core_end"], chunks[1]["analysis_start"], chunks[1]["analysis_end"]), (300.0, 600.0, 295.0, 605.0))
        self.assertEqual((chunks[2]["core_start"], chunks[2]["core_end"], chunks[2]["analysis_start"], chunks[2]["analysis_end"]), (600.0, 610.0, 595.0, 610.0))

    def test_absolute_timestamps_and_midpoint_ownership(self) -> None:
        self.assertEqual(local_to_absolute(5.0, 10.0, 295.0), (300.0, 305.0))
        chunk = plan_chunks(610.0)[1]
        self.assertEqual(normalize_segment_times(5.0, 10.0, chunk), (300.0, 305.0))
        self.assertEqual(normalize_segment_times(295.0, 299.74, chunk), (295.0, 299.74))
        first, second = plan_chunks(600.0)[:2]
        boundary = {"start": 299.0, "end": 301.0, "text": "boundary"}
        self.assertFalse(owns_segment(boundary, first, False))
        self.assertTrue(owns_segment(boundary, second, True))
        exact = {"start": 300.0, "end": 300.0, "text": "edge"}
        self.assertFalse(owns_segment(exact, first, False))
        self.assertTrue(owns_segment(exact, second, True))


class TranscriptionResumeTests(unittest.TestCase):
    def make_harvest(self, folder: str) -> Path:
        harvest = Path(folder) / "2026-08-30_test"
        harvest.mkdir()
        (harvest / "audio.m4a").write_bytes(b"test audio bytes")
        (harvest / "metadata.json").write_text(json.dumps({"space_url": "https://x.com/i/spaces/test", "space_id": "test"}), encoding="utf-8")
        return harvest

    def test_interrupt_resume_skip_and_idempotency(self) -> None:
        with TemporaryDirectory() as folder:
            harvest = self.make_harvest(folder)
            interrupted = FakeModel(fail_on_call=3)
            with self.assertRaises(KeyboardInterrupt):
                transcribe_harvest(harvest, model_factory=factory_for(interrupted), probe=lambda _audio: 610.0)
            work = harvest / "work" / "transcription"
            manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "interrupted")
            self.assertEqual([chunk["status"] for chunk in manifest["chunks"]], ["completed", "completed", "pending"])
            self.assertTrue((work / "chunks" / "000000.json").is_file())
            self.assertFalse((harvest / "transcript.md").exists())
            self.assertEqual(json.loads((harvest / "metadata.json").read_text(encoding="utf-8"))["transcription_status"], "interrupted")

            resumed = FakeModel()
            transcript = transcribe_harvest(harvest, model_factory=factory_for(resumed), probe=lambda _audio: 610.0)
            self.assertEqual(resumed.calls, ["595.0,610.0"])
            self.assertTrue(transcript.is_file())
            manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "completed")
            self.assertTrue(all(chunk["status"] == "completed" for chunk in manifest["chunks"]))
            markdown = transcript.read_text(encoding="utf-8")
            self.assertIn("# Transcript", markdown)
            self.assertIn("## 00:05:00", markdown)
            metadata = json.loads((harvest / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["transcription_status"], "completed")
            self.assertEqual(metadata["transcript_path"], "transcript.md")

            def should_not_load(*_args: object) -> FakeModel:
                raise AssertionError("completed transcription must be idempotent")

            self.assertEqual(transcribe_harvest(harvest, model_factory=should_not_load, probe=lambda _audio: 610.0), transcript)

    def test_missing_completed_result_is_reprocessed(self) -> None:
        with TemporaryDirectory() as folder:
            harvest = self.make_harvest(folder)
            initial = FakeModel()
            transcribe_harvest(harvest, model_factory=factory_for(initial), probe=lambda _audio: 301.0)
            result = harvest / "work" / "transcription" / "chunks" / "000000.json"
            result.unlink()
            resumed = FakeModel()
            transcribe_harvest(harvest, model_factory=factory_for(resumed), probe=lambda _audio: 301.0)
            self.assertEqual(resumed.calls, ["0.0,301.0"])

    def test_cuda_runtime_failure_is_clear_and_keeps_transcript_incomplete(self) -> None:
        with TemporaryDirectory() as folder:
            harvest = self.make_harvest(folder)

            class BrokenModel:
                def transcribe(self, _audio: str, **_kwargs: object) -> tuple[list[FakeSegment], object]:
                    raise RuntimeError("Library cublas64_12.dll is not found")

            with self.assertRaisesRegex(TranscriptionError, "CUDA 12系"):
                transcribe_harvest(harvest, model_factory=lambda *_args: BrokenModel(), probe=lambda _audio: 300.0)
            self.assertFalse((harvest / "transcript.md").exists())
            metadata = json.loads((harvest / "metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["transcription_status"], "failed")

    def test_identity_mismatch_is_rejected(self) -> None:
        with TemporaryDirectory() as folder:
            harvest = self.make_harvest(folder)
            transcribe_harvest(harvest, model_factory=factory_for(FakeModel()), probe=lambda _audio: 300.0)
            (harvest / "audio.m4a").write_bytes(b"changed audio bytes")
            with self.assertRaisesRegex(TranscriptionError, "一致しません"):
                transcribe_harvest(harvest, model_factory=factory_for(FakeModel()), probe=lambda _audio: 300.0)


if __name__ == "__main__":
    unittest.main()
