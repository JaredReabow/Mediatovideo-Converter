# Windows Store MSIX packaging

This folder turns a store-managed PyInstaller onedir folder into an unsigned
MSIX submission package. It does not publish, sign, or commit anything.

## Input

Build the Windows onedir bundle with the existing helper first. The
store-managed build needs the FFmpeg folder, its provider licence, and a
reviewed 0.5.1 runtime notice file matched to the actual packaged components.
The notice path below is an input to the shared bundle builder; verify its
coverage before use rather than assuming it is complete:

```powershell
python scripts\build_app.py --store-managed `
  --ffmpeg-bin "C:\tools\ffmpeg\bin" `
  --ffmpeg-license "C:\tools\ffmpeg\LICENSE.txt" `
  --runtime-notices "packaging\runtime-notices\windows-0.5.1.txt"
```

The input folder must contain the application `.exe`, `_internal/STORE-MANAGED`,
and `_internal/video_tools/ffmpeg.exe` plus `ffprobe.exe`. The helper rejects a
missing marker, missing video tools, symlinks, case-insensitive path collisions,
and paths Windows cannot represent.

## Partner Center identity

Copy `partner-center.example.json` to `partner-center.json` and replace every
value with the package identity from Partner Center > Product identity:

```json
{
  "identity_name": "12345Publisher.MediatovideoConverter",
  "publisher": "CN=00000000-0000-0000-0000-000000000000",
  "publisher_display_name": "Your Publisher Name",
  "display_name": "Mediatovideo Converter",
  "description": "Convert camera .media clips into videos.",
  "version": "0.5.1",
  "architecture": "x64",
  "language": "en-us",
  "min_version": "10.0.17763.0",
  "max_version_tested": "10.0.22000.0"
}
```

`identity_name` and `publisher` are required. Placeholder values, a publisher
without `CN=`, and malformed versions are refused. `partner-center.json` is
ignored by Git because it belongs to the submission account, not the source
tree.

The same values can be supplied on the command line, which is useful when the
identity is already held in a release variable:

```powershell
python packaging\windows\build_msix.py build `
  --input "dist\Mediatovideo Converter" `
  --identity-name "12345Publisher.MediatovideoConverter" `
  --publisher "CN=..." `
  --publisher-display-name "Your Publisher Name" `
  --version 0.5.1 `
  --architecture x64
```

## Build

On Windows, install the Windows SDK so `makeappx.exe` is available. The helper
uses MakeAppx for package output. Without the SDK, use `--stage-only` to create
and statically check the submission folder on macOS, Linux or Windows:

```powershell
python packaging\windows\build_msix.py build --input "dist\Mediatovideo Converter"
python packaging\windows\build_msix.py build --input "dist\Mediatovideo Converter" --stage-only
```

For a direct pack without the helper, the exact unsigned command is:

```powershell
makeappx.exe pack /d "packaging\windows\out\name.staging" /p "packaging\windows\out\name.msix" /h SHA256 /o
```

The helper writes no custom MSIX container. MakeAppx owns content types,
block maps and package validation.

The default package target is
`packaging/windows/out/<identity>_<version>_<arch>.msix`. A packaged build writes
the adjacent `.msix.manifest.json` with the input, identity, SHA-256, mode,
makeappx command, and verification result. A `--stage-only` run leaves no `.msix`
and writes `<name>.staging.manifest.json` instead. The staging folder is kept
beside the package for inspection. Use `--overwrite` to replace a previous
generated artifact.

## Static checks

Before packing, the helper checks the manifest identity, full-trust entry point,
referenced tile paths, the store marker, FFmpeg/FFprobe, and PNG dimensions. It
does not reimplement MakeAppx's content-type, block-map or signature checks.
After MakeAppx runs it checks that the container exists, is unsigned, contains
the manifest and payload, and has the expected manifest identity.

Run the helper's tests with:

```powershell
python -m unittest discover -s packaging\windows\tests -v
```

## Assets

The MSIX tile assets are generated into `assets/` from `icon.svg` and
`wide-tile.svg`. The required sizes are StoreLogo 50 square, Square44 44 square,
Square71 71 square, Square150 150 square, Wide310x150 310 by 150, and Square310
310 square. `icon.ico` contains 16 through 256 pixel variants for desktop tooling.
The package manifest references the five standard MSIX tile assets. Regenerate
the PNGs with `rsvg-convert` and `magick`, or replace the checked-in PNGs with
equivalent exports from the app's design source.

## 0.5.1 candidate prerequisites

The candidate workflow is restricted to the public repository and the
`codex/windows-store-candidate-0.5.1` branch on the standard Windows runner.
Before it can build, publish the `v0.5.1-support-files` release containing the
Windows media-tools ZIP with the workflow's pinned hashes and its corresponding
source archive. The workflow checks that the source asset exists in the same
release; it does not download or verify that archive. Provide a reviewed,
nonempty `packaging/runtime-notices/windows-0.5.1.txt` matched to the runtime
actually packaged. The separate `windows-0.5.1-candidate.txt` is an incomplete
compilation for testing only; the workflow rejects it even if copied to the
final notice path. Neither prerequisite is created by the workflow. The
existing encrypted-transport password secret remains required.

The candidate carries the selected runtime notices into the MSIX and checks them
byte for byte. It generates a SHA-256 inventory of packaged executables,
DLLs, Python extensions, manifests, and notice/license files, and places that
inventory inside the encrypted artifact for subsequent provenance mapping.
The inventory is evidence, not a determination that all notice obligations
have been met. Review it against the exact packaged components before release.
