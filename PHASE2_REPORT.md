# Space Harvester — Phase 2 Report

## Baseline

- Repository: C:\product\Space
- Start branch: master
- Start HEAD: 0e18710a36ac3839fbf6573231fae476a060fca8
- Start working tree: clean
- Phase 1: PASS

## Implemented GUI

The new space-harvester-gui command starts a minimal Tkinter window with only:

- X Space URL
- save location and Browse button
- Start
- progress/status
- visible CLI log
- Cancel
- Open save folder after successful completion

The GUI contains no X extraction, playlist, manifest, segment, FFmpeg, or
authentication implementation. It starts the existing Python CLI harvest
command as a child process and forwards its existing text progress to the UI.

Cancellation first sends Ctrl+Break to the child process group and falls back
to termination. It never deletes work files; reusing URL and save location
starts the same CLI resume behavior. The save-folder button is enabled only
after a successful CLI exit.

## Automated verification

- GUI command-contract test: PASS
- Existing Phase 1 unit and integration tests: PASS
- Total automated tests: 8 PASS
- Tkinter startup smoke test: PASS (Space Harvester title)
- Python compile: PASS
- git diff --check: PASS

## Required real GUI acceptance

**HOLD — not executed.**

The required Computer Use automation backend failed before it could enumerate
or control any Windows application. It reset the trusted Node process three
times with:

> trusted Node process exited unexpectedly; kernel reset, rerun your request

Following the Computer Use recovery guidance, no alternative Windows UI
automation was used. Therefore the following required demonstration remains
unverified:

~~~text
GUI start → real Space download → GUI cancel → GUI restart →
fresh CLI playlist resolution → completed-segment skip → merge → completed
~~~

The CLI-side equivalent was already demonstrated in Phase 1. This report does
not treat that as GUI acceptance.

## Security

- No Cookie, token, or authentication-input field was added.
- The GUI delegates all network access to the existing CLI.
- UI logs show the CLI's redacted output and do not add segment URLs.

## Result

**HOLD.** The minimal GUI implementation and automated checks are ready, but
Phase 2 cannot pass until the real GUI interruption/resume workflow is observed
through a functioning Windows UI automation connection.

No Phase 3 work was started.


## HOLD follow-up — Start event repair

The manual GUI acceptance found that Start performed no visible action. The
cause was a GUI-only defect: SpaceHarvesterApp.start() called append_log() before
creating the child CLI process, but that method was missing. Tkinter therefore
raised AttributeError inside the button callback before subprocess.Popen(), the
output reader, or CLI was reached.

Minimal repair:

- implemented append_log() for the existing log text control;
- moved Start setup under exception handling;
- display Start and output-reader exceptions in both status and log; and
- added regression coverage for log writing and visible GUI errors.

Verification after repair: 10 automated tests PASS, Tkinter startup smoke PASS,
Python compile PASS, git diff --check PASS.

Phase 2 remains HOLD until the same real GUI cancellation/resume acceptance is
run again successfully. No Phase 3 work was started.
