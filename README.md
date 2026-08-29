# Space Harvester

Phase 1 is a deliberately small CLI for downloading one ended X Space with a
segment ledger. It does not include a GUI, transcription, summarization, or
library features.

## Requirements

- Windows with [uv](https://docs.astral.sh/uv/)
- FFmpeg and FFprobe available on PATH, or an explicit FFmpeg path
- Network access to X and an ended Space that you are permitted to save

uv run installs the Python dependencies into its managed environment. yt-dlp is
used only to resolve X metadata and obtain a fresh HLS playlist. FFmpeg is used
only for stream-copy remuxing at the end.

## Run

~~~powershell
uv run space-harvester harvest "https://x.com/account/status/123"
uv run space-harvester harvest "https://x.com/i/spaces/SPACE_ID" --output D:\Audio\harvests --keep-work
uv run space-harvester harvest "URL" --bandwidth-limit 500K --ffmpeg C:\tools\ffmpeg.exe
~~~

The default output root is ./harvests. Each Space has a stable directory named
YYYY-MM-DD_<space-id>.

## Resume behavior

Each run resolves a **fresh** playlist through yt-dlp. The saved manifest uses
media sequence, URI path, duration, and byte range as segment identity; it does
not retain signed playlist or segment URLs. Completed, non-empty segment files
are reused. Missing files and .part files are downloaded again.

Use --keep-work while diagnosing or validating a harvest. Without it, a
successful completed run removes the work directory; interrupted and failed
runs retain it for recovery.

Segments are downloaded one at a time. The default cap is 1 MiB/s. FFmpeg uses
stream copy (-c copy), never audio transcoding.

## Current limitations

- This is for ended media playlists, not live/sliding Spaces.
- Some Spaces require X authentication. The CLI reports this clearly but does
  not implement Cookie GUI/import recovery.
- FFmpeg and FFprobe are external prerequisites.
- X can change its extraction or HLS behavior; update yt-dlp first.

See [PHASE0_REPORT.md](PHASE0_REPORT.md) for route-selection evidence.


## Phase 2 Windows GUI

~~~powershell
uv run space-harvester-gui
~~~

The GUI is a thin Windows wrapper over the same CLI. It accepts an X Space URL
and save location, starts the existing CLI, displays its progress and logs,
can cancel while preserving the segment ledger, and enables **Open save folder**
after successful completion. Start the same URL and save location again to
resume; the GUI never reads or modifies playlists, manifests, or segments.
