# Space Harvester Phase 3B — 再開可能な文字起こしパイプライン

## Result

**PASS — Phase 3B only.**  GUI統合、要約、話者分離、検索などは実装していない。

## Implementation

The CLI now provides:

```powershell
uv run space-harvester transcribe <harvest-directory>
```

Options are intentionally limited to `--model`, `--device`, `--compute-type`, and `--force`.

The pipeline stores durable state below the existing harvest:

```text
work/transcription/manifest.json
work/transcription/chunks/000000.json
...
transcript.md
```

The manifest is atomically written and records audio SHA-256, file size, duration, selected settings, each core range, each guarded analysis range, and each chunk status. Chunk JSON is atomically written before the corresponding manifest entry becomes `completed`.

## Selected configuration

| Setting | Value |
| --- | --- |
| Engine | faster-whisper 1.2.1 |
| Model | large-v3 |
| Device | cuda |
| Compute type | int8_float16 |
| Language | ja |
| VAD | enabled |
| Core chunk | 300 seconds |
| Guard | 5 seconds before and after each core |

Audio identity combines file size, FFprobe duration, and full SHA-256. A changed audio file or incompatible setting is rejected unless `--force` intentionally starts a fresh chunk plan. A completed matching transcription with a present `transcript.md` exits without loading the model.

## Resume acceptance — real Space

| Item | Result |
| --- | --- |
| Audio | `harvests_gui_test/2026-08-29_1nGnRBODpjoGO/audio.m4a` |
| Duration | 2,731.2 seconds (45:31) |
| Total chunks | 10 |
| Completed before Ctrl+C | 2 |
| State after Ctrl+C | manifest `interrupted`; 2 completed JSON files retained; no `transcript.md` |
| Restart | `2 completed / 8 remaining` |
| Skipped after restart | 2 |
| Processed after restart | 8 |
| Final result | manifest and metadata `completed`; `transcript.md` generated |
| Idempotency | a third identical command printed `Already transcribed` without model loading |

The completed real-data artifacts remain under the already-untracked `harvests_gui_test/` directory and are not committed.

## Timestamp and boundary behavior

Each chunk has a logical five-minute core and a clipped guarded analysis window. The implementation normalizes local adapter timestamps using `analysis_start`; current faster-whisper `clip_timestamps` source timestamps are detected and retained without double offsetting.

The midpoint ownership rule chooses exactly one core for a guard-overlap segment. At the 05:00 boundary, the first chunk retained the ending context and the second retained the continuation; the final transcript did not contain guard-derived duplicate text or a material gap in the inspected boundary. Raw chunk JSON remains available for later machine processing.

## Transcript

Generated prototype:

```text
harvests_gui_test/2026-08-29_1nGnRBODpjoGO/transcript.md
```

It contains source URL, Space ID, duration, selected engine/model/language, and minute-grouped absolute timestamps. The beginning, five-minute boundary, and end were inspected and are readable Japanese. This is a transcription-quality inspection, not a ground-truth WER measurement.

## Performance

The full acceptance run, including intentional Ctrl+C interruption and a second model load during restart, took 341.38 seconds for 2,731.2 seconds of audio (RTF 0.1250). This is reasonably close to the Phase 3A uninterrupted reference RTF 0.0849 despite guarded chunks and the deliberate restart.

The Phase 3B run used the same GPU configuration confirmed in Phase 3A. Phase 3A observed a peak whole-GPU `nvidia-smi` value of 8,970 MiB and process RSS of 2,188 MiB; WDDM reports shared desktop GPU usage, so this is not an exclusive per-process VRAM figure.

## Failure handling

- Ctrl+C marks transcription `interrupted` and preserves completed chunks.
- Missing or invalid completed chunk JSON is invalidated and reprocessed.
- A chunk failure leaves it pending/failed, does not mark the manifest completed, and does not generate a new completed transcript.
- CUDA/cuBLAS/cuDNN failures show: `GPU文字起こしに必要なCUDAランタイムを読み込めません。CUDA 12系のcuBLAS / cuDNN環境を確認してください。`

## Verification

- `python -m unittest discover -s tests -v`: 16 passed
- `python -m compileall -q src tests`: passed
- CLI help: passed
- Real GPU 45-minute interruption/resume/idempotency acceptance: passed
- `git diff --check`: passed

## Phase 3C recommendation

GUI integration is technically ready, but is intentionally not started in this phase.
