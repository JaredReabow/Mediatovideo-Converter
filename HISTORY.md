# Project History

This file is append-only. Add new entries at the end; do not rewrite earlier
project history.

## 2026-07-17 — Version 0.1.0

- Started from JaredReabow's fork of `media-to-mkv-converter.sh`.
- Replaced the interactive workflow with the new Mediatovideo Converter Python
  GUI while retaining the original shell proof of concept for reference.
- Added cross-platform scanning, grouping, FFmpeg conversion, progress,
  cancellation, tests, packaging support, and user documentation.

## 2026-07-17 — Application renders and Gist handoff

- Added two privacy-safe interface renders using only fictional state.
- Prepared the original Gist to describe this graphical implementation and
  direct readers to the complete GitHub repository.

## 2026-07-17 — Version 0.2.0

- Added native Windows and macOS prerequisite installers that run before the
  app, install missing Python, Tkinter, FFmpeg, and FFprobe components, and
  verify them before launch.
- Kept a terminal visible throughout startup so installation progress and
  failures never occur without feedback.
- Standardised installation, scan, conversion, and filesystem errors around a
  clear stage, problem, recovery action, and technical detail.
- Added installer/error regression tests and updated the documentation renders.

## 2026-07-17 — Version 0.2.1

- Published the queued performance work for large exports: bounded UI messages
  and logs, throttled high-frequency progress events, and single-pass scanning.
- Preserved final scan/conversion feedback while reducing avoidable memory and
  interface-update pressure.

## 2026-07-18 — Version 0.3.0

- Added a dedicated graphical MKV-to-MP4 workflow without changing the existing
  folder-based `.media` conversion workflow.
- Added H.264/AAC encoding, visible progress, cancellation, overwrite
  protection, partial-file cleanup, clear errors, and output-folder access.
- Added single-file converter tests and updated the privacy-safe application
  renders and documentation.

## 2026-07-18 — Real screenshots and complete functionality guide

- Captured the actual macOS main window and MKV-to-MP4 dialog with blank fields
  so no user paths, filenames, media, photographs, or video frames are exposed.
- Documented every visible control and the complete scan, grouping, naming,
  layout, encoding, progress, cancellation, safety, installer, and error flow.
- Kept the fictional conversion-progress illustration as a clearly labelled
  example rather than presenting it as a real screenshot.


## 2026-10-05 — Version 0.4.0 runtime guards and native packaging

- Replaced import-only compatibility acceptance with package version floors
  and time-bounded Tk/ttk startup probes owned by the runtime module.
- Added video-tool compatibility checks, isolated native bundle resolution,
  self-contained PyInstaller builds, dependency manifests, and native CI.
- Added a unified modular regression harness and real GUI/generated-media
  smoke testing. Unit checks alone are not treated as rendered UI evidence.
- Preserved pre-existing local licensing changes outside the GitHub update.
- Recorded the upstream macOS 27.0 Tk dialog limitation; selected package
  versions are prerequisites rather than a promise against OS regressions.

### Version 0.4.0 packaging verification follow-up

- Replaced the Windows archive command after downloaded artifact inspection
  found TAR contents behind a ZIP filename. The workflow now creates a real
  ZIP and validates its integrity and application executable before upload.

## 2026-10-05 — Version 0.4.1 diagnostic logging

- Added a bounded persistent diagnostic log, early exception capture, and
  saved GUI/conversion activity for debugging blank windows and failed jobs.
- Added a log-opening control and startup/readiness messages with actual
  package versions, log location, and source-versus-package recovery advice.
- Documented log collection in README and extended the integrated harness and
  native frozen smoke tests to verify diagnostic output.

## 2026-10-05 — Version 0.4.2 native Quit and automatic repair

- Deferred the macOS native Quit callback before a modal busy confirmation,
  following the CPython issue 158053 workaround; preserved button picker behavior.
- Added native automatic-repair selection backed by an exact-version local
  complete-app backup, staging verification, detached swap, rollback, and logs.
- Kept source installer recovery separate from packaged-app offline recovery.
- Extended modular regression/native package validation with corruption and
  damaged-package recovery checks; used generated fixtures rather than user media.
- Repaired the original OneDrive checkout's unreadable Git metadata by preserving
  it as `.git-cloud-backup-20261005` and pointing `.git` at verified metadata in
  durable local storage. Preserved tracked files and unrelated license/VS Code edits.
- Kept the local licensing overlays outside the GitHub source update.

### Version 0.4.2 native recovery validation follow-up

- Made repair-lock handover atomic and protected newly created partial locks
  from a concurrent repair attempt.
- Corrected macOS reporter request delivery after an actual popup test exposed
  that LaunchServices does not pass command-line arguments to AppleScript run handlers.
- Added exact Windows Fix automatically/Close labels and native dialog transport
  checks alongside the complete-package recovery harness.

### Version 0.4.2 cross-platform test fixture validation

- Matched recovery fixtures to each platform's packaged layout and executable suffix, after Ubuntu CI exposed macOS-only assumptions.
- Exercised the POSIX helper directly on Linux and retained native Windows PowerShell/dialog checks. The production application code is unchanged.

### Version 0.4.2 native Windows validation follow-up

- Corrected the Windows TaskDialog structure packing against Microsoft's native definitions and recorded native API failure stages for debugging.
- Audited raw ZIP member names before Windows normalizes separators; rejected literal backslashes and NUL bytes.
- Corrected native Windows test setup for helper lock ownership and isolated native dialog selection from mocked fallback tests.

### Version 0.4.2 Windows helper cleanup correction

- Native Windows CI passed the repair dialog button gate and exposed recursive staging-parent cleanup.
- Replaced that cleanup with an atomic empty-directory removal, preserving neighboring files even when the staging layout changes; retained native helper and sibling-preservation checks.

### Version 0.4.2 final Windows fixture isolation

- Gave the shared-staging helper test its own directory name after native Windows CI found a collision with the base application fixture; application code is unchanged.

### Version 0.4.2 detached Windows helper diagnostics

- Full packaged recovery validation found no detached-helper result despite passing direct helper tests.
- Added startup-output retention and an exact production-launch test, covering an empty PATH, apostrophes in paths, and empty optional arguments.
- Retained this diagnostic evidence before choosing the corrective change; did not increase the recovery deadlines.

### Version 0.4.2 Windows launch isolation

- The exact production-launch test reproduced an absent result and empty startup log. Added bounded native probes comparing argument transport, environment, and console flags, with marker controls and cleanup of every fixture child.

### Version 0.4.2 Windows console and module isolation

- Native launch probes showed DETACHED_PROCESS silently skipped even a marker script under both environments. Added focused hidden-console/no-window and one-variable OS environment probes before selecting the production correction.

### Version 0.4.2 Windows private system PATH probe

- Hidden-process probes execute the marker correctly. Added a focused OS-only PATH versus empty-PATH probe to isolate the remaining helper environment difference before changing its policy.

### Version 0.4.2 Windows background repair correction

- Native probes proved CREATE_NO_WINDOW executes the helper, unlike DETACHED_PROCESS, and ruled out empty PATH as the private-profile stall cause.
- Replaced helper cmdlets with direct .NET file, directory, process, time, sleep, and relaunch operations. Preserved atomic results, empty-only cleanup, lock ownership, backup retention, and rollback.
- Kept exact minimal-environment success, rollback, and deadline tests; added silent-exit rejection and removed temporary probe matrices after preserving diagnostic evidence.

## 2026-12-17 — Version 0.4.3 store preparation

- Prepared separate packaging for paid macOS, Windows and Linux distribution.
- Added a store-managed build profile while retaining the standalone bundle path.

## 2026-12-30 — Version 0.5.0

- Moved startup to Convert & trim. The original folder scanner is available
  on the Camera folders tab. Both use the same destination selection.
- Added the local descriptor-based export engine, keyboard and timeline
  trimming, preview, setup and capability checks. A completed copy is
  verified before publication and existing files remain untouched.
- Added generated-media coverage, expanded the three platform toolchains,
  packaged paid app terms with third-party notices and built the help site.

### Windows screenshot verification for 0.5.0

- Keep the complete native window at its real size on small hosted displays. Validate the raw capture before centring it on the Store canvas. This only affects release tooling.

### Windows Defender verification for 0.5.0

- Scanned the checksum-verified x64 MSIX and its extracted payload in the
  Windows 11 VM on 2026-12-30. Microsoft Defender reported no threats and
  returned exit code 0. The package checksum was unchanged after scanning.
- The hosted Windows runner skipped its Defender scan because its environment
  did not meet the scan checks. Store signing and submission are pending.

### Ubuntu release and product site, 2026-12-30

- Published version 0.5.0 for Ubuntu 24.04 x64 on [itch.io](https://jaredreabow.itch.io/mediatovideo-converter) at a minimum of US$1.35. Verified the public listing and guest checkout identify the correct archive and price. No purchase was made.
- Linked the listing and [corresponding FFmpeg sources](https://github.com/JaredReabow/Mediatovideo-Converter/releases/tag/v0.5.0-support-files) from the product site. Mac and Windows remain marked as upcoming until their store listings can be verified publicly.

### Store submissions for 0.5.0, 2026-12-30

- Apple accepted macOS build 3 into the review queue. Its Australian price is A$1.99. The initial launch covers 173 storefronts and excludes France and China mainland.
- Microsoft validated the Windows x64 package and accepted the submission for certification at an Australian base price of A$2.10. Both stores are set to publish automatically after approval.
- The release source and the product site are versioned together. The corresponding media-tool sources and Linux archive checksum are available in the public support release.

### Microsoft Store release of 0.5.0, 2026-12-31

- Microsoft confirmed the Windows x64 edition is available. The [public listing](https://apps.microsoft.com/detail/9nf5wrhr0t4l) identifies ReabowRotors as publisher and offers the app for A$2.10 in Australia.
- Updated the product site and installation guide with the Microsoft Store link. Storefront verification did not include a purchase or a Store-origin install.

### Runtime notices for the macOS 0.5.0 sandbox build

- Added a supplemental, version-labelled notice file for runtime components observed in the installed macOS 0.5.0 sandbox build and an optional builder input to stage a caller-verified notice file. The inventory remains partial.
- The submitted Mac build and live Windows and Linux packages have not been changed. Verify each final package and its bundled dependency notices before building and submitting a maintenance release.

### Runtime provenance investigation for 0.5.1

- The Windows 0.5.0 native build log identifies Python 3.14.8 and PyInstaller 6.22.3 and lists the packaged native libraries. Its build artifact has expired. Upstream CPython dependency versions are candidate provenance and must be checked against the delivered MSIX.
- The retained Linux 0.5.0 build record identifies Python 3.14.11, PyInstaller 6.22.3 and Tk 8.6. Exact bundled native library versions and notices still require inspection of the published archive.
- The Linux archive remains available through the publisher dashboard. Verify it against the published SHA-256 before using it as release evidence.

### Linux runtime notice staging for 0.5.1

- Added an optional notice input to the Linux paid packager. It forwards the selected file to the shared builder and verifies the original notice bytes in the bundle and staged payload before creating the archive.
- This is preparation work. The Linux runtime inventory and matching notice file still need verification on the release platform.

### Linux release environment inventory for 0.5.1

- The converter test VM retains Python 3.14.11, PyInstaller 6.22.3 and Tcl/Tk 8.6; the Tcl patch level is 8.6.14. It also reports OpenSSL 3.0.13, SQLite 3.45.1 and zlib 1.3. These are current environment versions and are not proof of the contents of the previously published archive.
- Existing FFmpeg executables in the retained workspace are from earlier 0.4.3 builds. The new release must use verified media tools with matching source and notices. The test VM was stopped after the inventory and the Docker context was unchanged.

### Windows runtime provenance for 0.5.1 preparation

- The successful 0.5.0 Windows CI job records Python 3.14.8 and PyInstaller 6.22.3. Its Python installer came from the actions/python-versions release `3.14.8-36806082737`. The downloaded archive SHA-256 was `2b7a12a17729d1833b81f84396254fb4d5b4f239fd851e6e3f4e3407fe51599c`.
- The installer inside that archive has SHA-256 `759be887b96e736a3ca886daf8d575f18fcae1a09efab6902f42d59e8999f8ef`, matching the digest in Python.org’s Sigstore metadata. This comparison does not verify the Sigstore signature.
- CPython’s pinned Windows build definitions and Tcl/Tk binary bundle identify candidate dependency versions and notice files. The 0.5.0 CI artifact has expired, so these inputs alone do not establish an exact inventory of the published MSIX. Inventory and hash the actual 0.5.1 payload and preserve its matching notices before submission.

### Windows candidate preparation for 0.5.1

- Prepared the Windows x64 candidate workflow with explicit version checks, selected runtime notice input, packaged notice verification and an encrypted executable and library hash inventory. Updated the capture helper and manual packaging examples for the new version.
- The Windows notice inventory and corresponding-source support release remain prerequisites. No Windows candidate run or store submission has occurred.

### Windows testing-only notice compilation for 0.5.1

- Preserved version-matched Python, PyInstaller and CPython Tcl/Tk notice texts in an explicitly incomplete testing-only compilation. Its recorded upstream hashes are protected from line-ending conversion.
- The production candidate workflow rejects that provisional compilation and requires a separately reviewed final runtime notice file. Build and inspect the Windows payload before preparing that file or submitting a release.

### Windows runtime inventory QA preparation

- Added a restricted QA workflow and metadata inventory helper for an unsigned package with provisional notices. The workflow logs sanitised hashes and runtime metadata; it does not publish the package or upload an artifact. Windows execution and final notices remain pending.

### Windows SDK runtime comparison

- Extended the QA inventory to identify byte-identical Windows SDK UCRT redistributable files without logging machine paths. Runtime attribution and final notices remain subject to review.

### Windows runtime provenance evidence

- Recorded version-pinned upstream notice sources and binary hash comparisons. The SDK comparison did not identify the 44 app-local UCRT/API-set files, and the evidence remains incomplete for release.

### Windows Store system runtime preparation

- Changed only generated Windows Store bundles to omit the 44 inventoried UCRT/API-set files while retaining the Visual C++ runtime DLLs. This makes those builds rely on the Windows system runtime; native compatibility verification and final notices remain pending.

### Windows framework and notice preparation

- Prepared a provisional static-dependency notice supplement and QA tools for Microsoft framework evidence and package-inventory comparison. These are not final notices and are not yet integrated into the production release workflow.

### Windows framework export evidence

- Prepared an isolated QA probe to verify the SDK runtime framework signature and compare its exports with packaged native imports. A static result cannot replace an installed-package test.
- Replaced an unavailable Windows signer lookup with validation of the actual APPX CMS signer in addition to SignTool; native verification remains pending.
- Added sanitised stage-specific diagnostics for the unavailable signer check without relaxing trust requirements.
- Prepared a native Windows trust-provider signer comparison for QA; timestamp and real-run behavior remain to be verified.

### Windows Store framework staging

- Updated only x64 Store package staging to declare the observed retail VCLibs framework and omit the two private VCRUNTIME DLLs from the package, retaining them in the tested frozen bundle. Packaged installation and loader behavior remain unverified.
- Added safeguards against overlapping source/staging directories and checks on the actual packed MSIX. Unverified x86 and ARM64 Store staging is refused.

### Windows production inventory gate

- Added a version-pinned 24-file native dependency baseline and a production package comparison against the tested bundle and staging output. Final notices and installed-package testing remain open.
