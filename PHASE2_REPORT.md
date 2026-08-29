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

**PASS — manually accepted after the Start-event repair.**

The user completed the following workflow against the real Space URL used in
Phase 1, with a new save location:

~~~text
GUI start → segment download and visible progress/log → Cancel →
restart with the same URL and save location → fresh playlist →
completed-segment skip → remaining download → FFmpeg merge → audio.m4a
~~~

Manual acceptance results:

- GUI Start: PASS
- GUI progress/log: PASS
- GUI Cancel: PASS
- Resume same harvest: PASS
- Existing segment skip: PASS
- Remaining segment download: PASS
- audio.m4a creation: PASS
- Open save folder enabled and action: PASS

The tester confirmed that completed segments were retained after Cancel and
were not downloaded again after restart. Only missing segments were fetched.

## Security
- No Cookie, token, or authentication-input field was added.
- The GUI delegates all network access to the existing CLI.
- UI logs show the CLI's redacted output and do not add segment URLs.

## Result

**PASS.** The real GUI start, cancellation, same-harvest resume, completed
segment skip, final m4a generation, and save-folder action have all been
manually accepted.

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

The same real GUI cancellation/resume acceptance is now PASS. No Phase 3 work was started.
