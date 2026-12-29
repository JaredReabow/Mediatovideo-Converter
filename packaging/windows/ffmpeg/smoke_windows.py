"""Exercise a local ffmpeg.exe/ffprobe.exe pair with the converter's seekable stdin."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


def smoke_windows_run(bin_dir: Path) -> None:
    """Generate synthetic media, seek via fd:, and verify actual output codecs."""
    ffmpeg = str(bin_dir / "ffmpeg.exe")
    ffprobe = str(bin_dir / "ffprobe.exe")

    def run(*args: str, source: Path | None = None) -> bytes:
        """Pass only a regular file as stdin so the child can seek."""
        if source is None:
            return subprocess.check_output(args, timeout=90)
        with source.open("rb") as stream:
            return subprocess.check_output(args, stdin=stream, timeout=90)

    fd = ("-protocol_whitelist", "fd", "-i", "fd:")
    base = (ffmpeg, "-nostdin", "-v", "error")
    with tempfile.TemporaryDirectory() as tmp:
        original = Path(tmp) / "fixture.mp4"
        run(*base, "-f", "lavfi", "-i", "testsrc2=s=96x64:r=10:d=1",
            "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264",
            "-c:a", "aac", str(original))
        for fmt, signature in (("ppm", b"P6"), ("png", b"\x89PNG\r\n\x1a\n")):
            frame = run(*base, "-ss", "0.5", *fd, "-frames:v", "1",
                        "-c:v", fmt, "-f", "image2pipe", "pipe:1", source=original)
            if not frame.startswith(signature):
                raise RuntimeError(f"Invalid {fmt} preview from fd:")
            print(f"PASS seek and {fmt} preview ({len(frame)} bytes)")
        for name, options, codecs in (
            ("fixture.mp4", (), {"h264", "aac"}),
            ("audio.mp3", ("-vn", "-c:a", "libmp3lame"), {"mp3"}),
            ("video.webm", ("-c:v", "libvpx-vp9", "-c:a", "libopus"), {"vp9", "opus"}),
        ):
            path = Path(tmp) / name
            if options:
                run(*base, *fd, *options, str(path), source=original)
            report = run(ffprobe, "-v", "error", "-show_entries", "stream=codec_name",
                         "-of", "json", *fd, source=path)
            found = {stream["codec_name"] for stream in json.loads(report)["streams"]}
            if found != codecs:
                raise RuntimeError(f"{name} produced {found}, expected {codecs}")
            print(f"PASS {name} via fd: {sorted(found)}")


if __name__ == "__main__":
    smoke_windows_run(Path(sys.argv[1]).resolve())
