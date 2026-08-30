# Space Harvester Phase 3D

Status: HOLD

## Scope

Normal X post media support was added without changing the existing Space HLS segment pipeline or the transcription pipeline.

## Manual GUI acceptance (reported)

| Check | Result |
| --- | --- |
| GUI Start | PASS |
| Normal X post detection | PASS |
| Audio download | PASS |
| `audio.m4a` creation | PASS |
| Japanese UI | PASS |
| Japanese log display | PASS |
| Transcription start | PASS |
| GPU transcription model load | FAIL (before CUDA environment propagation fix) |
| Transcribe OFF | NOT TESTED |
| Open save folder | NOT TESTED |

Reported error:

```text
ERROR: GPU文字起こしに必要なCUDAランタイムを読み込めません。
CUDA 12系のcuBLAS / cuDNN環境を確認してください。
```

## Investigation

- The Phase 3A CUDA runtime directory exists at `%TEMP%\space-harvester-phase3a-cuda` and contains the required CUDA 12 cuBLAS and cuDNN DLLs.
- That directory was absent from the ordinary parent `PATH`.
- `uv run` and the GUI both use `C:\product\Space\.venv\Scripts\python.exe`; working directory is `C:\product\Space`.
- Direct CLI succeeds when that existing runtime directory is at the front of `PATH`.
- A GUI-equivalent subprocess (`sys.executable -X utf8 -u -m space_harvester.cli transcribe`) also succeeds after the GUI prepares its child environment.

## Fix under test

The GUI preserves its inherited environment and prepends a CUDA runtime only when either:

1. `SPACE_HARVESTER_CUDA_RUNTIME` names a valid runtime directory, or
2. the existing Phase 3A runtime directory contains both `cublas64_12.dll` and `cudnn64_9.dll`.

No CUDA DLL, token, cookie, audio, or transcript is stored in the repository.

## Verification after fix

- Direct CLI GPU transcription: PASS
- GUI-equivalent subprocess GPU transcription: PASS
- Automated tests: PASS
- Tkinter smoke: pending this turn
- `git diff --check`: pending this turn

## Remaining acceptance

Run the repaired GUI once with transcription enabled, then verify GPU model load and `transcript.md`. Also complete the previously untested Transcribe OFF and Open save folder checks.

Phase 4 must not start while this report remains HOLD.