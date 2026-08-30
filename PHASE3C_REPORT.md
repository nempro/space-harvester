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

Manual acceptance completed using the safe test harvest under the existing untracked `harvests_gui_test/phase3c_a_output/` area:

- Existing audio transcription: **PASS**
- Transcription Cancel: **PASS**
- Resume: **PASS**
- Completed chunk skip: **PASS**
- Transcript creation: **PASS**
- Checkbox OFF: **NOT VERIFIED**
- Open save folder: **PASS**

The automated Windows GUI controller had previously failed to initialize before it could inspect the window. The manual acceptance above completes every click-driven check except Checkbox OFF.

## Result

**HOLD.** Checkbox OFF remains unverified in the real GUI acceptance. No Phase 4 work was started.
