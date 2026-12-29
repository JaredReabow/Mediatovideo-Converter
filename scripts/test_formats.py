"""Exercise each offered output with the selected FFmpeg pair and generated media."""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mediatovideo_converter import converter, direct


def _formats_check(condition: bool, detail: str) -> None:
    """Keep the checks active even when Python runs with optimization enabled."""
    if not condition:
        raise AssertionError(detail)


def _formats_fixture(tools: direct.Tools, folder: Path) -> direct.Media:
    """Generate a seekable MOV with the index at EOF, 25 fps and uncompressed mono audio."""
    path = folder / "-O'Hara [映像] 100% (1).mov"
    subprocess.run([
        tools.ffmpeg, "-v", "error", "-nostdin", "-n",
        "-f", "lavfi", "-i", "testsrc2=size=640x384:rate=25",
        "-f", "lavfi", "-i", "sine=frequency=997:sample_rate=48000",
        "-t", "3", "-c:v", "mpeg4", "-c:a", "pcm_s16le", str(path),
    ], check=True, timeout=30)
    media = direct.direct_probe(tools, path)
    _formats_check(media.duration == 3 and media.video == 0 and media.audio == 1,
                   f"Unexpected fixture properties: {media}")
    return media


def _formats_preview(tools: direct.Tools, media: direct.Media, position: float) -> bytes:
    """Ensure Tk can consume a complete, bounded 8-bit RGB frame, even from ProRes."""
    image = direct.direct_preview(tools, media, position, 320, 192)
    header = b"P6\n320 192\n255\n"
    _formats_check(image.startswith(header) and len(image) == len(header) + 320 * 192 * 3,
                   f"Unexpected picture data: {image[:24]!r}")
    return image


def _formats_export(tools: direct.Tools, media: direct.Media, profile: direct.Profile,
                    first: bytes) -> None:
    """Check non-keyframe cuts, resizing, extracted tracks, and re-imported previews."""
    job = direct.direct_plan(tools, media, media.path.parent, profile.key,
                             start="00:00.520", end="1.800",
                             size="Original" if profile.key == "ffv1" else "360p")
    progress = []
    result = direct.direct_export(tools, job, progress=progress.append)
    _formats_check(progress[-1] == 1 and all(0 <= p <= 1 for p in progress), "Bad progress")
    _formats_check(result != media.path and result.suffix == "." + profile.ext, "Bad output path")
    output = direct.direct_probe(tools, result)
    _formats_check((output.video is not None, output.audio is not None) ==
                   (bool(profile.video), bool(profile.audio)), "Wrong tracks")
    # Container delays, codec padding and the 12 fps animation cadence can shift
    # duration slightly. APNG may carry no duration, so check actual pictures too.
    if not profile.still and (output.duration or profile.key != "apng"):
        _formats_check(abs(output.duration - job.length) < .15,
                       f"Expected {job.length:.3f}s, got {output.duration:.3f}s")
    if profile.video:
        expected = (640, 384) if profile.key == "ffv1" else (600, 360)
        _formats_check((output.width, output.height) == expected, output.direct_summary())
        picture = _formats_preview(tools, output, 0 if profile.still or profile.key == "ffv1" else .4)
        if profile.key == "ffv1":
            _formats_check(picture == first, "Lossless export started at the wrong frame")
    if profile.key == "wav":
        with wave.open(str(result), "rb") as audio:
            _formats_check(audio.getnframes() == 61440 and audio.getframerate() == 48000,
                           "PCM trim did not preserve exactly 1.28 seconds of samples")
    if profile.key == "ts":
        # A transport stream starts away from zero and can have only one keyframe.
        # A muted clip must still contain real video after a non-keyframe seek.
        muted = direct.direct_plan(tools, output, result.parent, "mp4", start="0.4",
                                  end="1.0", mute=True)
        clip = direct.direct_probe(tools, direct.direct_export(tools, muted))
        _formats_check(clip.audio is None and abs(clip.duration - .6) < .08, "Bad muted trim")
        _formats_preview(tools, clip, 0)


def test_formats_main() -> int:
    """Run a source or Mac Store policy matrix with no external media or user files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ffmpeg-bin", type=Path, help="Directory containing ffmpeg and ffprobe")
    parser.add_argument("--mac-store", action="store_true", help="Use the non-GPL VideoToolbox policy")
    args = parser.parse_args()
    with (patch.object(converter, "distribution_macos_store", return_value=args.mac_store),
          patch.object(direct, "distribution_macos_store", return_value=args.mac_store),
          tempfile.TemporaryDirectory(prefix="mediatovideo-formats-") as directory):
        tools = direct.direct_tools(args.ffmpeg_bin)
        print(f"Testing FFmpeg {tools.version} from {tools.ffmpeg}", flush=True)
        required = {"mp4", "mov", "mkv", "ffv1", "ts", "gif", "jpg", "wav", "m4a"}
        missing = required.difference(p.key for p in tools.profiles)
        _formats_check(not missing, f"Missing expected formats: {sorted(missing)}")
        media = _formats_fixture(tools, Path(directory))
        original = media.path.read_bytes()
        first = _formats_preview(tools, media, .52)
        failures = []
        for profile in tools.profiles:
            try:
                _formats_export(tools, media, profile, first)
                print(f"PASS {profile.key}", flush=True)
            except Exception as error:
                failures.append(profile.key)
                print(f"FAIL {profile.key}: {error}", file=sys.stderr, flush=True)
        _formats_check(media.path.read_bytes() == original, "Source file changed")
        total = len(tools.profiles)
        print(f"Passed {total - len(failures)}/{total} selectable output formats")
        return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(test_formats_main())
