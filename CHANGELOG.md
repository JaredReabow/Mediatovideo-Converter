# Changelog

All notable changes to Mediatovideo Converter are recorded here.

## [0.5.1] — Unreleased

- Add a QA-only Windows runtime inventory workflow for inspecting an unsigned provisional package; the final notices and production candidate remain pending.
- Extend the QA inventory to compare packaged runtime hashes with Windows SDK UCRT redistributable files.
- For Windows Store builds, omit the inventoried app-local UCRT and API-set files and use the operating system's copies. Standalone and non-Windows builds are unchanged; compatibility testing is pending.
- Prepare a provisional static-dependency notice supplement and QA tools for checking Windows framework evidence and final package inventories. Production review remains pending.
- Add a QA-only check for the signed Windows SDK runtime framework and its exported functions.
- Configure x64 Windows Store packages to use the verified Microsoft VCLibs framework dependency rather than embedding private VCRUNTIME DLLs. Packaged installation testing is pending.
- Add a pinned 24-file Windows QA inventory gate for the production candidate; release verification remains pending.

- Prepare the Windows candidate workflow to validate the version, stage reviewed runtime notices and record packaged file hashes.

- Allow Linux packaging to forward selected runtime notices and verify the staged archive payload.

- Allow builders to stage explicitly selected runtime notices alongside existing FFmpeg notices. Includes a partial inventory for the 0.5.0 macOS sandbox build.

## [0.5.0] — 2026-12-30

- Released [Windows x64 on the Microsoft Store](https://apps.microsoft.com/detail/9nf5wrhr0t4l) on 31 December 2026.
- Submitted macOS build 3 and the Windows x64 package to their stores for review.
- Released [Ubuntu 24.04 x64 on itch.io](https://jaredreabow.itch.io/mediatovideo-converter) and added purchase and source links to the product site.
- Added direct video and audio conversion, per-file trim points, frame previews,
  batch export, resizing, mute, still frames and animated loops.
- Added capability-based formats, a setup guide and a safe folder access check.
- Preserved camera grouping and MKV conversion in the redesigned desktop app.
- Added offline media builds, native package tests and a responsive help site.
- Verified the Windows package and its extracted files with Microsoft Defender in a Windows 11 VM.

## [0.4.3] — Store preparation

- Added a store-managed bundle mode with bundled video tools and distributor-managed repair.
- Prepared packaging for Mac App Store, Microsoft Store and Linux paid distribution.
- The Mac App Store build stages user-selected media for sandboxed video tools and uses VideoToolbox H.264.

## [0.4.2] - 2026-10-05

### Added

- Native startup **Fix automatically** action for damaged bundled video tools
  when an exact-version verified offline recovery package is available.
- Complete-app recovery backup, archive integrity/path validation, staged native
  self-test, detached replacement, rollback, and diagnostic repair results.
- Native damaged-package recovery verification in the modular test harness/CI.

### Fixed

- Defer the macOS native Quit callback before entering a modal busy confirmation,
  using the workaround for CPython issue 158053; Cmd-Q now confirms active folder work.
- Match the Windows repair dialog's native structure layout and retain
  diagnostics when the custom dialog API is unavailable.
- Audit original ZIP member names before Windows normalizes separators.
- Remove a repair staging container only when it is empty, preserving
  neighboring files and the retained application backup.
- Retain Windows repair-helper startup output and detect an immediate helper
  exit, so launch failures include an exit code and diagnostic file location.
- Run the Windows helper without a visible console using .NET file/process
  operations, avoiding PowerShell module-loading stalls under a private profile.
- Reject a helper that exits without producing its repair result.

### Limitations

- Offline recovery requires a previous successful packaged startup or explicit
  `--prepare-recovery`; first-run damage still requires a fresh complete install.
- This release does not establish that all future macOS/Tk dialog issues are fixed.

## [0.4.1] - 2026-10-05

### Added

- Persistent rotating diagnostic logs for startup, loaded runtime/tool versions,
  GUI readiness, activity, errors, and exception tracebacks.
- An Open diagnostic log action in the main window and a `--log-path` CLI.
- Terminal startup status and recovery guidance that distinguishes source
  Python/Tk updates from updating a self-contained application package.
- Logging regression tests and native smoke checks that verify the saved log.

## [0.4.0] - 2026-10-05

- Validate the Windows distribution as a real ZIP before upload.

### Changed

- Require Python 3.14.8+, Tk 9.1.0+ on macOS / 9.0.4+ on Windows, and
  FFmpeg/FFprobe 8.1.2+ with the application's required features.
- Probe real Tk list/progress widgets under a deadline before accepting a
  runtime; reject obsolete Apple Tk and broken or stalled installations.
- Validate direct application launches as well as native source launchers.
- Package Python/Tk and video tools into native apps, prefer packaged tools,
  and fail clearly if a native bundle is damaged.
- Pin PyInstaller, record dependency provenance, and add native build CI,
  modular regression coverage, and real GUI/generated-video smoke testing.

### Limitations

- Version checks and self-contained packages cannot guarantee compatibility
  with future operating-system changes. macOS 27.0 has a documented upstream
  Tk dialog issue and requires workflow-specific validation.

## [0.3.0] - 2026-07-18

### Added

- Modal MKV-to-MP4 tool in the main graphical interface.
- MKV input and MP4 destination file selectors with collision-safe suggestions.
- H.264 video, `yuv420p` pixel format, and AAC audio conversion policy.
- Single-file progress reporting, cancellation, partial-file cleanup, output
  folder opening, and structured errors.
- Converter API and regression tests for successful conversion, input
  validation, and overwrite protection.
- Privacy-safe render of the new single-file conversion interface.

### Documentation

- Replaced the primary interface renders with privacy-safe screenshots of the
  actual running macOS application and MKV-to-MP4 dialog.
- Expanded the README with a complete guide to controls, date discovery,
  grouping, layouts, filenames, formats, progress, cancellation, safety,
  installation, and structured errors.

## [0.2.1] - 2026-07-17

### Changed

- Bounded the GUI worker-message queue and activity log so very large camera
  exports cannot grow interface memory without limit.
- Throttled validation and encoding progress events while retaining final
  progress updates.
- Grouped discovered clips during directory traversal instead of retaining a
  second complete list of every source file.
- Updated application renders to show version 0.2.1.

## [0.2.0] - 2026-07-17

### Added

- Windows prerequisite installer using WinGet and Python's install manager.
- macOS prerequisite installer using an existing compatible Python or Homebrew.
- Automatic checks and post-install verification for Python 3.9+, Tkinter,
  FFmpeg, and FFprobe on every launcher start.
- Visible startup terminal progress, installation stages, and recovery actions.
- Structured Stage, Problem, What to do, and Technical detail error messages.
- Installer and error-message regression tests.

### Changed

- Scan, conversion, output-folder, FFmpeg, and direct-launch failures now explain
  both the likely cause and the next action.
- Updated privacy-safe application renders to show version 0.2.0.

### Documentation

- Added automatic and manual prerequisite installation instructions.
- Added privacy-safe application renders made only with fictional interface
  state for the repository and original Gist.

## [0.1.0] - 2026-07-17

### Added

- Cross-platform Tkinter GUI for Windows and macOS.
- Recursive `.media` scanning with `YYYY/MM/DD` recognition.
- Per-day and per-child-folder grouping.
- Mirrored-date and flat output layouts.
- MKV stream-copy and MP4 H.264/AAC conversion modes.
- Visible scan, validation, current-video, and overall progress.
- Safe cancellation, corrupt-file skipping, collision-free naming, and logs.
- PyInstaller build helper, launchers, documentation, and unit tests.
- Launch-time detection of a Python installation that includes Tkinter.
