# Space Harvester — Phase 0

Test date: 2026-08-29 (JST)

## Scope

This is an acquisition-path investigation only. No GUI, transcription,
summarization, library management, or scheduler has been implemented.

## Environment

- OS: Windows
- yt-dlp: 2026.08.19 (current stable, isolated uvx run)
- FFmpeg: 9.0.1 portable package, hash-verified by winget
- aria2c: not installed; not needed for the selected route
- Test artefacts: .phase0/ (ignored and removed before commit)

## Test URLs

| Source post URL | Resolved Space ID | Resolved Space URL |
| --- | --- | --- |
| https://x.com/sasafemai/status/2092889312585220124?s=46 | 1nGnRBODpjoGO | https://x.com/i/spaces/1nGnRBODpjoGO |
| https://x.com/nemhiyo/status/2093503094990729302?s=46 | 1oKMvNmaqBkGQ | https://x.com/i/spaces/1oKMvNmaqBkGQ |

## Actual results

| Check | URL 1 | URL 2 | Notes |
| --- | --- | --- | --- |
| Post URL → Space ID | PASS | PASS | yt-dlp resolved both posts without cookies. |
| Direct Space metadata | PASS | PASS | Both yielded m4a format. The extractor reported no duration. |
| Playlist extraction | PASS | PASS | yt-dlp obtained an HLS m3u8 address for each without cookies. |
| Direct HLS request | PASS | Not separately repeated | URL 1 playlist returned HTTP 200 and was VOD with 910 media segments. Its first segment downloaded directly (38,820 bytes). |
| Full audio download | PASS | Not run | URL 1 completed through native HLS: audio.m4a was 32,474,158 bytes. |
| Audio validation | PASS | Not run | FFmpeg stream-copy remux made a valid m4a. ffprobe duration was 2,731.2 seconds (45:31.2). |

No HTTP 401 or 403 occurred for these two public, ended Spaces when using a
fresh guest-token path. This is evidence for these URLs on the test date, not
a claim that all Spaces are anonymously accessible.

## Authentication result

The preferred Chrome command (--cookies-from-browser chrome) was tested
without printing cookie values. On this PC it failed before the X request:

> Could not copy Chrome cookie database

Therefore:

- Cookie-free guest access is sufficient for the two tested public Spaces.
- Chrome auto-import is not proven usable in the active-browser state here, so
  it cannot be the only v0.1 authentication route.
- No password, cookie, auth_token, ct0, stream query parameter, or other
  credential was saved in tracked files, metadata, or this report.
- Phase 1 should retry browser import after Chrome is closed and offer an
  explicit, user-supplied temporary Netscape-cookie-file fallback only when
  authentication is required. It must never persist that file or log contents.

The current extractor normally gets a guest token. When X requires a
logged-in path, it uses auth_token and ct0-derived CSRF data. Authorization
failures must be reported as actionable authentication failures, rather than
retried indefinitely. See the [yt-dlp Twitter Spaces extractor](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/extractor/twitter.py).

## Compared methods

### 1. yt-dlp direct download

yt-dlp native HLS download resolved the first post, downloaded all 910 HLS
fragments with one concurrent fragment, and produced a valid m4a. It is the
simplest successful path and did not require FFmpeg for this stream layout.

Its fragment state is an implementation detail. A controlled process-tree
interruption left partial and retained fragments, but the following continuation
did not expose a deterministic, app-owned record of which individual fragments
were reused. That is insufficient as the only resume guarantee for long Spaces.

### 2. yt-dlp playlist extraction + managed HLS segments

yt-dlp extracted metadata and an HLS VOD playlist for both URLs. Ordinary HTTP
then fetched the first playlist and a segment directly. A three-segment recovery
probe retained segment 000000, downloaded only two missing files
(downloaded=2, skipped=1), then made no network request on retry
(downloaded=0, skipped=3).

This gives the application explicit resume state. Portable FFmpeg also
successfully stream-copy remuxed the completed audio. This method needs a small
amount of code, but its recovery behavior is observable and testable.

### 3. Plain HTTP HLS probe

Ordinary HTTP requests read the HLS playlist and downloaded a media segment.
This is the low-level downloader for method 2, not a complete product method.
No X-Space-specific third-party downloader was adopted; reviewed OSS is
reference material only.

References:

- [yt-dlp cookie import](https://github.com/yt-dlp/yt-dlp#cookies)
- [yt-dlp fragment, retry, rate-limit, and continuation options](https://github.com/yt-dlp/yt-dlp#download-options)
- [twspace-dl](https://github.com/HoloArchivists/twspace-dl) and
  [tslazer](https://github.com/HoloArchivists/tslazer), useful for protocol
  structure but cookie-dependent in their documented current assumptions.

## Selected method

**Adopt a hybrid route for v0.1.**

~~~text
Post/Space URL
  → yt-dlp resolves metadata and a fresh HLS playlist
  → application normalizes the playlist and creates work/segments/
  → low-concurrency HTTP saves each segment atomically
  → local segment manifest marks successful files
  → restart reacquires a fresh playlist and downloads only missing segments
  → FFmpeg stream-copies/remuxes the complete local set to audio.m4a
~~~

Reasons:

- **Stability:** yt-dlp owns fast-moving X extraction; the app owns durable
  resume state.
- **Authentication:** guest access worked for both test URLs. Browser-cookie
  import is first choice when required, but has a verified Chrome-lock failure
  path and needs an ephemeral fallback.
- **Resume:** retained segments and a manifest make restarts explicit; the
  missing-only probe passed.
- **CPU/network load:** default to one downloader worker and start with a
  1 MB/s rate limit. Do no transcoding; run FFmpeg once at the end with stream
  copy.
- **Maintainability:** use yt-dlp and FFmpeg as bounded external tools, rather
  than adopting a specialist downloader dependency.

## Required persisted layout

~~~text
harvests/<date>_<safe-title>/
├─ metadata.json
├─ audio.m4a
└─ work/
   ├─ playlist.normalized.m3u8
   ├─ segments.json
   └─ segments/
      └─ 000000.*
~~~

metadata.json holds only the requested public fields: source URL, Space URL/ID,
title/host/timestamps/duration when available, download times/status/method,
and audio path. It never stores cookie or token material.

Do not persist raw signed playlists or signed segment query strings. Persist
only normalized sequence/identity data, file names, sizes, and optional hashes.
On restart reacquire the playlist, rebuild ephemeral addresses, and match
existing segments by stable media sequence/identity.

## Known risks

- X can change guest-token, GraphQL, or HLS behavior. Existing yt-dlp reports
  show 401/403 extraction failures for some Spaces or accounts.
- A recording can be deleted, gated, or lose its playlist. Reacquisition must
  fail clearly without deleting local segments.
- Signed playlist and segment addresses can expire; they are runtime-only.
- Chrome cookie copying failed in the active state on this PC.
- A refreshed playlist must be matched carefully before retained media is
  combined with it.

## Phase 1 recommendation

**PASS — proceed to a narrow CLI/workflow implementation, not a GUI.**

The retrieval path was demonstrated against a real ended Space and the resume
strategy is selected. Phase 1 should implement only this workflow, minimal
metadata.json, atomic segment/manifest updates, and clear 401/403/auth recovery
messages. It must stop before transcription, summarization, and GUI work.

