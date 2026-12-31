# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.1.0] — 2026-12-31

A new look, smoother motion, and a long list of repairs from three independent
reviews of the code. Scripts and settings carry over unchanged.

If you downloaded `TelePrompter.exe` for 2.0.0 or 2.0.1 and it only showed an
error, this is the version to use.

### Added

- **Seven interface themes:** Studio, Midnight, Moss, Plum, Daylight, Paper and
  High contrast, or follow the system. Text and status colours meet WCAG AA in
  all of them.
- **More prompter presets.** There are eight now, picked from a preview instead
  of a list.
- **Reduce motion**, under Settings, turns off every transition. The script
  itself still scrolls.
- **The outline and the editor follow the read.** The current chapter is selected
  as the script moves.
- **Margin arrows** mark the eye line on the prompter.

### Changed

- The control panel has been laid out again: clearer type sizes, steadier
  spacing, and a transport bar that keeps its shape in a narrow window.
- The word highlight flows from one word to the next instead of hopping, and a
  jump glides to its destination.
- The prompter draws at the refresh rate of the screen it is on.
- Only one copy of TelePrompter runs at a time. Two used to overwrite each
  other's scripts.
- Only complete read-throughs enter the rehearsal history. Starting half-way or
  skipping ahead used to record impossible speeds.
- Files with more than 200,000 lines are refused on import.
- Global shortcuts are ignored while TelePrompter itself is in front. They used
  to react to every space typed in the editor.

### Fixed

- **The Windows executable starts.** In 2.0.0 and 2.0.1 it stopped with an import
  error, and the release check mistook the error message for a running program.
- **PDF export works.** It failed every time. Long headings now wrap, and an
  existing file is only replaced once the new one is complete.
- **Your place is kept while you edit.** Adding or removing text no longer moves
  the prompter away from the line being read, and another script starts from its
  own beginning.
- **Work is not replaced silently.** Importing asks first and can be undone, and
  saving under a name that is already taken asks before replacing that script.
- **A failed save says so.** Closing the window with unsaved work offers to try
  again, and saved scripts reach the disk immediately.
- **An unreadable state file is set aside** as `state.json.damaged` and never
  replaces the good backup.
- The chosen screen and full screen are restored at start-up. Leaving full screen
  returns to the previous window size.
- The buttons on the prompter no longer capture <kbd>Space</kbd>, and a key held
  down counts as one press.
- Next and previous chapter no longer jump the wrong way at either end of the
  script.
- An empty script no longer plays forever.
- A presenter note stays visible for its whole paragraph, not only its first line.
- An unplugged microphone is noticed and reported.
- On macOS the prompter and the notes stay visible while another application is in
  front. On Wayland the prompter can be dragged. Neither has been tried on a real
  machine yet, so reports are welcome.
- Damaged values in `state.json` can no longer stop the application from starting.

### Security

- **Chapter titles and script names are always shown literally.** A crafted title
  in an imported script could make its tooltip load a file or contact a server.
- **Chapter tags are parsed in linear time.** A line with thousands of spaces
  could freeze the application.
- **Very long words no longer exhaust memory.** Text without spaces could produce
  a single line millions of pixels wide.
- Only regular files are imported, and never more than the limit is read.
- Releases run the test suite before they are built, and the dependency audit
  covers the optional packages.

### Performance

- Resizing the prompter or dragging a size slider no longer re-wraps a long
  script on every step.
- After an edit only the paragraphs that changed are measured again.
- Nothing is written to disk while nothing has changed.

## [2.0.1] — 2026-10-26

A security and reliability update. No settings or script formats change.

### Changed

- README trimmed to English and Turkish.

### Security

- **Note parsing is linear.** A line with many unmatched `[` brackets could take
  quadratic time, and the editor parses on every repaint. Notes are now found in
  one pass.
- **PDF imports are refused early.** Files over 100 MB are rejected before they
  are opened, and extraction stops as soon as the text passes the 25 MB import
  limit, so the rest of the document is never read.
- **Release and CI workflows are hardened.** Checkouts no longer keep the
  repository token in `.git/config`, and the development dependencies are audited
  alongside the runtime ones.

### Fixed

- **Tags after an emoji are highlighted in the right place.** The script editor
  counted characters where Qt counts UTF-16 units, so highlighting drifted after
  any character outside the Basic Multilingual Plane, such as most emoji.

### Performance

- **Very long unbreakable words wrap much faster.** The layout no longer copies
  the rest of the word after every cut.

## [2.0.0] — 2026-08-02

A full rebuild. The application does everything the 1.x single file did, and the
parts that used to be fragile are no longer fragile.

### Added

- **Multi-screen output.** Send the prompter to any connected display and put it
  full screen, from the Prompter page or with <kbd>F11</kbd>. The chosen screen
  is remembered, and unplugging it falls back safely.
- **Chapters.** `[CHAPTER Title]` markers build an outline beside the editor,
  tick the progress bar, show in the prompter's corner readout and are reachable
  with <kbd>Ctrl</kbd>+<kbd>←</kbd> / <kbd>Ctrl</kbd>+<kbd>→</kbd>.
- **Timing and rehearsal.** Enter the length of your slot to see the required
  words-per-minute, watch a live ahead / on-track / behind badge, and keep a
  history of completed run-throughs broken down by chapter.
- **Vertical mirroring** alongside horizontal, for rigs that reflect off an
  overhead mirror.
- **Speed ramping.** Playback eases into the target speed instead of snapping to
  it; switchable back to instant on the Prompter page.
- **A persistent transport bar** — play, rewind, chapter skip, speed, progress,
  elapsed, remaining, WPM and pace are visible on every page.
- **A click-to-seek progress bar** with chapter ticks, operable from the
  keyboard.
- **Script editor** with line numbers, tag syntax highlighting and a marker that
  follows the line being read.
- **Recent files, named script slots with timestamps, and periodic autosave.**
- **A light interface theme**, and a real crash dialog that points at the log.

### Changed

- **Migrated from PyQt5 to PySide6.** Automatic high-DPI handling with
  pass-through scale-factor rounding, so a 150% display is no longer rendered at
  200%. LGPL licensing also fits this project's MIT terms better.
- **Rebuilt as a package** (`src/teleprompter/`) with a Qt-free engine in
  `core/` and `storage/`. Installs with `pip install .` and runs as
  `teleprompter`.
- **Replaced the tab layout** with a navigation rail, cards and pages. The
  Display tab's eleven ungrouped rows are now three grouped cards.
- **The Advanced tab is gone.** It listed the application's own performance
  features; the Settings page in its place holds real settings — global shortcut
  consent, interface theme, diagnostics, reset and about.
- **Themes now restyle the whole application**, not just the prompter canvas. A
  light prompter preset no longer sits beside a permanently dark control panel.
- **Every colour, spacing step, radius and font size** comes from one token file
  and one generated stylesheet.
- **Emoji button labels replaced with vector icons** that scale cleanly and are
  paired with real accessible names.
- **The prompter render was rewritten**: rounded chrome with a soft edge, a
  smoothstep distance fade, a gradient focus band, a word highlight that sweeps
  rather than jumps, a designed pause chip, an animated countdown ring, and a
  quiet corner readout.
- **Alignment no longer forces a re-wrap** — word offsets are stored relative to
  the line, so switching alignment only moves the line origin.
- **WPM is now dimensionally correct.** The previous formula was off by a factor
  of about 16.7, which put every reading in the lowest colour band.
- **The prompter is dragged by a handle strip** at the top instead of by its
  whole surface, so a mis-click during a read cannot move the window.
- **Notifications are non-blocking toasts**; only genuinely blocking questions
  stay modal.
- **State moved** from `~/.teleprompter.json` to the platform config directory,
  with automatic one-time migration of 1.x scripts and slots.

### Fixed

- **Saving is atomic.** State is written to a temp file, flushed, and moved into
  place, with the previous copy kept as `.bak`. A crash mid-write no longer
  silently erases every saved script — and if both copies are unreadable, the
  app says so instead of starting empty.
- **Global hotkey callbacks no longer touch Qt objects from a foreign thread.**
  The `keyboard` listener emits a signal that Qt delivers to the GUI thread.
- **Global hotkeys are opt-in.** Previously the system-wide keyboard hook was
  installed automatically, so pressing Space in any other application controlled
  the prompter.
- **Presenter notes are rendered as plain text.** A note containing markup could
  previously be interpreted as rich text by `QLabel`, which allows local
  resource loading through `<img src="file://…">`.
- **File import is bounded.** A 25 MB text limit, a 2000-page PDF limit, binary
  detection (a renamed video no longer loads as mojibake) and BOM-aware UTF-16
  decoding, with a warning when an encoding had to be guessed.
- **Long unbreakable words wrap.** A token wider than the column is split with a
  binary search instead of producing one infinitely wide line.
- **Every window cleans up after itself.** Timers, the microphone stream and the
  keyboard hook are released on quit, and only this application's hotkeys are
  removed rather than every hotkey in the process.
- **Failures are visible.** Six silent `except: pass` blocks became logged
  warnings; there is a rotating log file, a `sys.excepthook`, a
  `threading.excepthook` and a crash dialog. The hotkey page reports the real
  registration result instead of a hard-coded "Active".
- **Word count no longer drops words containing `[`.**

### Performance

Measured on a 10,000-word script at 1200×800, software raster backend:

- Full re-wrap: ~11 ms, coalesced so a slider drag re-wraps once instead of on
  every tick.
- Frame paint: 3.3 ms median, 3.7 ms at the 95th percentile.
- Word x-positions are computed during layout, glyph layout is cached per line
  in a `QStaticText`, the window chrome is cached as a pixmap, and the word count
  behind the WPM readout is computed once per script rather than several times a
  second.

### Security

- No network code anywhere in the application.
- Microphone audio is reduced to a loudness value and never retained.
- Both privileged features are documented in `docs/privacy.md`, including why
  antivirus software may flag the keyboard hook.
- `pip-audit` runs in CI.

## [1.0.0]

The original single-file PyQt5 application.
