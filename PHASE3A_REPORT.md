# Space Harvester Phase 3A — 文字起こし基盤選定・実測

## Scope

Phase 3A はローカル文字起こしエンジンの選定と実測だけを行った。GUI、取得処理、恒久的な文字起こしパイプライン、要約、話者分離は変更していない。

## Test input

- Existing local audio: `harvests_gui_test/2026-08-29_1nGnRBODpjoGO/audio.m4a`
- Space ID: `1nGnRBODpjoGO`
- Duration measured with ffprobe: 2,731.2 seconds (45:31)
- Generated benchmark artifacts, including the prototype `transcript.md`, remain under that ignored/untracked harvest directory and are not committed.

## Environment

| Item | Result |
| --- | --- |
| OS | Windows 11 Pro, build 26200 |
| Python | 3.14.6 (`uv`) |
| GPU | NVIDIA GeForce RTX 4070 SUPER, 12,282 MiB |
| Driver | 591.86 (reported CUDA capability 13.1) |
| Engine | faster-whisper 1.2.1 / CTranslate2 4.8.1 |
| System RAM | 31.7 GiB |
| uv | 0.11.28 |
| FFmpeg / ffprobe | 9.0 full build (Gyan.dev) |
| GPU execution | Confirmed: `ctranslate2.get_cuda_device_count()` returned 1 and all measurements below ran on CUDA |

`faster-whisper` GPU execution initially failed because `cublas64_12.dll` was not available. For this investigation only, the compatible CUDA 12 cuBLAS/cuDNN DLL directory was placed at the front of the benchmark process `PATH`; no DLL, cookie, token, or audio was added to the repository. Phase 3B must provide an installation/preflight route for this runtime dependency before it offers GPU transcription.

The GPU memory figures are the peak *whole-GPU* values returned by `nvidia-smi` on this WDDM desktop, so they include other desktop applications. They are useful capacity observations, not a process-exclusive VRAM claim.

## Candidate comparison — initial seven minutes (00:00–07:00)

| Candidate | VAD | Processing | RTF | Peak whole-GPU memory | Peak GPU util. | Peak process RSS | Segments |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `medium`, `float16` | on | 18.69 s | 0.0445 | 7,668 MiB | 81% | sampler not available in this first run | 93 |
| `large-v3`, `float16` | on | 41.78 s | 0.0995 | 10,453 MiB | 100% | 1,927 MiB | 177 |
| `large-v3`, `int8_float16` | on | 28.76 s | 0.0685 | 7,846 MiB | 100% | 2,379 MiB | 177 |
| `large-v3`, `int8_float16` | off | 30.30 s | 0.0721 | 7,846 MiB | 100% | 2,341 MiB | 177 |

The short outputs were reviewed at the beginning. Both large-v3 modes produced readable Japanese; no obvious benefit to disabling VAD was observed. This source has little silence in the first seven minutes, so the VAD result is a performance/safety observation rather than a word-error-rate evaluation.

## Selected configuration

```text
engine: faster-whisper 1.2.1
model: large-v3
device: cuda
compute_type: int8_float16
language: ja
vad_filter: true
beam_size: 5
```

Reasons:

- It completed the actual 45:31 Japanese Space on the target RTX 4070 SUPER.
- Compared with `large-v3 float16`, it reduced short-run elapsed time from 41.78 s to 28.76 s and the observed whole-GPU peak from 10,453 MiB to 7,846 MiB.
- It retains the stronger large-v3 candidate while leaving more practical GPU headroom than float16.
- VAD was slightly faster in the paired seven-minute run and is the safer default for long pauses; users can later be given an explicit switch if a real source proves unsuitable.

`medium float16` is the measured fallback candidate when the selected configuration cannot fit or initialize. It is not the default for v0.1.

## Full-audio result

The selected configuration transcribed the complete existing input successfully.

| Input duration | Processing | RTF | Peak whole-GPU memory | Peak GPU util. | Peak process RSS | Segments |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2,731.2 s | 231.95 s | 0.0849 | 8,970 MiB | 98% | 2,188 MiB | 1,356 |

Prototype output was created at `harvests_gui_test/2026-08-29_1nGnRBODpjoGO/phase3a/full-large-v3-int8-fp16-vad/transcript.md` (37,362 bytes). Samples from the start, midpoint, and end were readable Japanese, and no obvious repeated hallucination was seen in those samples. This is an acceptance-quality inspection, not a ground-truth accuracy score.

## VAD decision

VAD is enabled by default. On the matched first-seven-minute `large-v3 int8_float16` runs it processed at RTF 0.0685 with VAD and 0.0721 without VAD; both produced 177 segments and nearly identical timestamp coverage. It should be re-evaluated against a Space with extended silence or music during Phase 3B integration, but no failure was found here.

## Prompt / context decision

`language="ja"` was explicitly supplied in every test. No initial prompt, title, host name, or user dictionary was used, so the selection reflects the base model rather than custom vocabulary. Phase 3B may later add an optional, recorded context string only if a concrete proper-noun failure justifies it; it is not part of the selected baseline.

## Chunk / resume design verification

Continuous 00:00–10:00 processing completed in 46.67 s (RTF 0.0778). Chunked processing preserves source timestamps: a clip requested from 295–605 seconds emitted timestamps such as 299.74–307.70, rather than resetting to zero.

Testing a chunk that began exactly at 300 seconds showed a boundary mistranscription (`食べる` where the continuous output was `喋る`). Adding five seconds of *leading* context produced the continuous-reading form. Therefore the Phase 3B design is:

1. Make 300-second logical cores.
2. Decode each core with a five-second guard on both sides: for core `[300, 600)`, decode `[295, 605]` (clamped to media bounds).
3. Persist one result JSON per chunk atomically (`.part` then final) with its source range, core range, settings, and completion state.
4. On retry, validate settings and final result JSON, skip completed chunks, and process only missing/failed chunks.
5. Merge using preserved absolute timestamps. For a boundary-crossing segment, choose the segment whose midpoint is in the logical core, then deduplicate adjacent equal/overlapping text.

This keeps a single GPU worker, one decode at a time, and writes durable progress after each roughly-five-minute unit. The full run reached 98% GPU utilization for about four minutes, so it is not a throttled mode; the low-interference baseline is one worker/no parallel chunks, with optional low-priority or pause behavior to be considered in Phase 3B.

## Known risks / Phase 3B requirements

- Windows GPU use needs a reliable CUDA 12 cuBLAS/cuDNN runtime discovery and clear preflight error; the temporary Phase 3A `PATH` adjustment is not an application installation solution.
- WDDM did not expose process-exclusive memory in `nvidia-smi`; Phase 3B should report capacity conservatively and offer the measured `medium float16` fallback on initialization failure.
- Chunking prevents loss of already completed work, but timestamp-aware boundary merging must be implemented and tested before claiming seamless output.
- This phase did not evaluate speaker labels, automatic summaries, or ground-truth transcription accuracy.

## Deliverables

- `tools/phase3a_benchmark.py`: reproducible CUDA benchmark/prototype utility; it is not invoked by the application.
- Optional dependency group: `uv sync --extra transcription` installs `faster-whisper` for Phase 3 work without adding it to the normal harvester/GUI install.
- This report and the untracked local transcript prototype above.

## Result

**PASS — Phase 3A only.** The engine/configuration, real GPU path, full-audio behavior, VAD default, and resumable chunk design are decided. Stop here; Phase 3B implementation is intentionally not started.
