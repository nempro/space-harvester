# Space Harvester — Phase 1 Report

## Baseline

- Repository: C:\product\Space
- Start branch: master
- Start HEAD: f451a4f483129a8656407ce6e059f9f7d3d7faf8
- Start working tree: clean
- Phase 0: PASS

## CLI

~~~powershell
uv run space-harvester harvest "https://x.com/.../status/..."
~~~

Supported options are --output, --bandwidth-limit, --keep-work, and the
practical --ffmpeg path override.

## Architecture

- **URL resolution:** yt-dlp is invoked through its managed Python module. It
  accepts X post and Space URLs and emits canonical https://x.com/i/spaces/<id>.
- **Metadata:** metadata.json is atomically replaced after each state update.
  Statuses are resolving, downloading, merging, completed, failed, and
  interrupted.
- **Playlist:** every run resolves a fresh HLS playlist. work/playlist.m3u8 is
  a normalized local-only playlist, not the signed X playlist.
- **Manifest:** work/manifest.json records only segment identity, filename,
  type, duration, byte range, status, and size.
- **Segment identity:** media sequence + URI path without query + duration +
  byte range. This survives a refreshed signed URL while remaining conservative.
- **Resume:** existing completed non-empty files are reconciled by identity;
  .part files are never completed.
- **Merge:** FFmpeg only runs after all manifest entries complete, using
  stream copy.
- **Verification:** FFprobe must find an audio stream, nonzero size, and
  duration greater than zero before metadata is completed.

## Resume acceptance

Test Space:

- Source post: https://x.com/sasafemai/status/2092889312585220124?s=46
- Space ID: 1nGnRBODpjoGO
- Source type: public ended Space; Cookie-free guest path

Procedure and result:

1. Started with one download worker and 256 KiB/s limit.
2. Intentionally terminated the test process after the durable ledger recorded
   51 completed segments. metadata.json remained downloading, which is a
   recoverable state after forced process termination.
3. Re-ran the same post URL. The CLI re-resolved a fresh playlist, reconciled
   51 completed files, and downloaded only the remaining 859 entries.
4. After an initial FFmpeg temporary-output suffix issue was fixed, re-ran the
   same harvested directory. The fresh playlist reconciled all 910 completed
   entries and performed merge/verification with **zero** additional segment
   downloads.
5. One more CLI invocation returned Already completed and made no download.

Results:

- Total segments: 910
- Downloaded before interruption: 51
- Skipped after restart: 51
- Downloaded after restart: 859
- Final result: completed

The test used a process-tree termination rather than a console Ctrl+C. Normal
KeyboardInterrupt is separately handled by the CLI and writes interrupted
status; forced termination intentionally proves that a stale downloading state
still resumes safely.

## Audio

- Path during acceptance: harvests/2026-08-29_1nGnRBODpjoGO/audio.m4a
- Duration: 2731.2 seconds (45:31.2)
- Codec: AAC
- Size: 32,481,818 bytes
- FFprobe: PASS

## Tests

- Unit: 6 tests PASS
- Local integration: 1 refreshed-playlist resume test PASS
- Real Space: PASS, including interruption, fresh playlist reconciliation,
  final merge, FFprobe, and idempotent completed rerun
- Compile: PASS
- git diff --check: PASS before completion commit

## Failure handling

- **401/403:** report that X authentication may be required; do not dump
  response URLs or credentials.
- **Expired playlist:** every run asks yt-dlp for a fresh playlist; old signed
  URLs are not reused.
- **Partial segment:** download to .part, check nonzero output, then atomically
  rename before marking completed.
- **Interrupted process:** completed entries are retained. Reconciliation
  checks both manifest status and actual nonzero local file.

## Security

- Cookie/token persistence: none. No password, auth_token, ct0, Cookie, or
  Authorization data is written.
- Signed URLs: discarded after the current request. Manifest identity strips
  query strings; local playlist uses local segment paths.
- Log redaction: runtime errors redact URLs; progress never prints segment URLs.

A scan of the completed real test's manifest and normalized playlist found no
signature=, token=, auth_token, or ct0 text.

## Known issues

- The current parser targets ended media playlists; it rejects master and
  encrypted playlists rather than guessing.
- Byte-range entries require an explicit offset; uncommon implicit-offset
  forms are intentionally rejected in this minimal release.
- Chrome cookie database access is outside Phase 1 scope. Public Spaces worked
  without cookies in Phase 0 and the real Phase 1 test.
- Portable FFmpeg must be supplied or available on PATH.

## Result

**PASS.** The Phase 1 CLI meets the chosen hybrid retrieval/resume design.

Phase 2 recommendation: GUIへ進める状態か：**YES**. This implementation stops
here and does not start Phase 2.

