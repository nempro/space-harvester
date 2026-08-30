# Space Harvester Phase 3C — GUI文字起こし統合

## Implementation

The existing GUI remains a thin controller over existing CLI implementations:

1. It launches `space-harvester harvest` exactly as before.
2. When **Transcribe after download** is enabled (default), it obtains the reported harvest directory from the harvest CLI output and launches `space-harvester transcribe <harvest-directory>`.
3. It never imports faster-whisper or manages chunks itself.

The added checkbox defaults to enabled. Turning it off preserves the audio-only completion flow.

## GUI behavior

- Status distinguishes `Downloading`, `Transcribing`, `Completed`, `Cancelled`, and failure.
- Download progress continues to use existing playlist/segment logs.
- Transcription progress uses the Phase 3B CLI's `[transcribe] completed / remaining` and `[chunk] current/total` logs.
- Start disables editable controls; Cancel targets the currently running CLI with Ctrl+Break on Windows.
- Cancellation does not use the old timed forced-kill path. The Phase 3B CLI records interruption and retains completed chunks.
- A completed audio harvest naturally proceeds to the transcribe CLI; the harvest CLI's existing completed-audio shortcut prevents audio re-download.
- A completed matching transcription exits through the Phase 3B idempotent `Already transcribed` path.
- CUDA runtime errors remain in the GUI log and are also shown in status.

## Automated verification

- Full unittest suite: **23 passed**.
- New GUI tests cover CLI contracts, audio path extraction, transcription progress parsing, checkbox-off completion, transcription launch after audio, transcription success, Ctrl+Break cancel request, and callback error visibility.
- Tkinter smoke: **PASS** — app construction, checkbox initial ON, Cancel initial disabled.
- `compileall`: **PASS**.
- `git diff --check`: **PASS**.

## Real GUI acceptance

A safe test harvest containing copied `audio.m4a` and `metadata.json` was created under the existing untracked `harvests_gui_test/phase3c_a_output/` area. The GUI was launched with the Phase 3A CUDA runtime available.

The required automated Windows GUI controller could not initialize: it failed twice before any window inspection/input with `trusted Node process exited unexpectedly` / `windows sandbox failed: helper_unknown_error: setup refresh had errors`. Per the Computer Use recovery guidance, no alternative UI automation method was used. Consequently the following click-driven checks are **not yet verified**:

- existing audio → transcription through GUI
- GUI transcription Cancel / Resume
- completed-chunk skip as observed through GUI
- checkbox OFF through GUI
- Open save folder action through GUI

## Result

**HOLD.** The implementation and non-GUI verification are complete, but Phase 3C PASS requires the real GUI acceptance items above. No Phase 4 work was started.
