"""Local, capability-aware file conversion and non-destructive trimming.

Only the parent opens the selected input. A seekable descriptor lets FFmpeg
read that one file in the Mac sandbox without copying it for every preview,
and prevents a playlist from opening additional files or URLs.
"""
from __future__ import annotations

import errno
import json
import math
import os
import queue
import re
import subprocess
import tempfile
import threading
import unicodedata
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Iterator

from .converter import (
    ConversionCancelled, ConversionProcessError, converter_find_tools,
    converter_h264_arguments, converter_verify_tools,
)
from .distribution import distribution_macos_store

_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
_INPUT = ["-protocol_whitelist", "fd", "-i", "fd:"]
_QUALITY = {"Compact": (26, 48, 6, "128k"), "Balanced": (20, 65, 4, "192k"),
            "High": (16, 82, 2, "256k")}
_SIZE = {"Original": 0, "2160p": 2160, "1080p": 1080, "720p": 720, "480p": 480, "360p": 360}


@dataclass(frozen=True)
class Profile:
    """A container and its matching video/audio encoders, chosen as a unit."""
    key: str
    label: str
    ext: str
    muxer: str
    video: str = ""
    audio: str = ""
    kind: str = "Video"

    @property
    def still(self) -> bool:
        return self.kind == "Frame"


@dataclass(frozen=True)
class Media:
    """First real picture stream and first audio stream, ignoring cover art."""
    path: Path
    duration: float
    video: int | None
    audio: int | None
    width: int
    height: int
    video_codec: str
    audio_codec: str
    identity: tuple[int, int, int, int]
    format_name: str = ""

    def direct_summary(self) -> str:
        """Return a short technical summary suitable for the viewer."""
        parts = [direct_time(self.duration) if self.duration else "Duration unknown"]
        if self.video is not None:
            parts.extend([f"{self.width} × {self.height}", self.video_codec.upper()])
        if self.audio is not None:
            parts.append(self.audio_codec.upper())
        return "   ·   ".join(parts)


@dataclass(frozen=True)
class Tools:
    """Validated executable pair and the formats supported by this exact build."""
    ffmpeg: str
    ffprobe: str
    version: str
    profiles: tuple[Profile, ...]


@dataclass(frozen=True)
class Export:
    """An immutable snapshot of one item, ready to dispatch to a worker."""
    media: Media
    target: Path
    profile: Profile
    start: float
    end: float | None
    size: str
    quality: str
    mute: bool

    @property
    def length(self) -> float:
        return (self.end or self.media.duration) - self.start


def direct_choices() -> tuple[tuple[str, ...], tuple[str, ...], str, str]:
    """Return supported quality and size choices and their initial selections."""
    return tuple(_QUALITY), tuple(_SIZE), "Balanced", "Original"


def direct_profiles(encoders: set[str], muxers: set[str]) -> tuple[Profile, ...]:
    """Expose only complete combinations available in the selected toolchain."""
    h264 = converter_h264_arguments()[1]
    hevc = "hevc_videotoolbox" if distribution_macos_store() else "libx265"
    items = [
        Profile("mp4", "MP4  ·  H.264", "mp4", "mp4", h264, "aac"),
        Profile("mov", "MOV  ·  H.264", "mov", "mov", h264, "aac"),
        Profile("mkv", "MKV  ·  H.264", "mkv", "matroska", h264, "aac"),
        Profile("hevc", "MP4  ·  HEVC", "mp4", "mp4", hevc, "aac"),
        Profile("webm", "WebM  ·  VP9", "webm", "webm", "libvpx-vp9", "libopus"),
        Profile("m4v", "M4V  ·  H.264", "m4v", "ipod", h264, "aac"),
        Profile("avi", "AVI  ·  MPEG-4", "avi", "avi", "mpeg4", "pcm_s16le"),
        Profile("mpg", "MPG  ·  MPEG-2", "mpg", "mpeg", "mpeg2video", "mp2"),
        Profile("ts", "TS  ·  H.264", "ts", "mpegts", h264, "aac"),
        Profile("wmv", "WMV  ·  Windows Media", "wmv", "asf", "wmv2", "wmav2"),
        Profile("flv", "FLV  ·  H.264", "flv", "flv", h264, "aac"),
        Profile("prores", "MOV  ·  ProRes 422", "mov", "mov", "prores_ks", "pcm_s16le"),
        Profile("ffv1", "MKV  ·  FFV1 lossless", "mkv", "matroska", "ffv1", "flac"),
        Profile("gif", "GIF  ·  Animated", "gif", "gif", "gif", "", "Animation"),
        Profile("apng", "APNG  ·  Animated", "apng", "apng", "apng", "", "Animation"),
        Profile("jpg", "JPEG  ·  Single frame", "jpg", "image2pipe", "mjpeg", "", "Frame"),
        Profile("png", "PNG  ·  Single frame", "png", "image2pipe", "png", "", "Frame"),
    ]
    for key, label, ext, muxer, encoder in (
        ("m4a", "M4A  ·  AAC", "m4a", "ipod", "aac"),
        ("mp3", "MP3", "mp3", "mp3", "libmp3lame"),
        ("wav", "WAV  ·  PCM", "wav", "wav", "pcm_s16le"),
        ("flac", "FLAC  ·  Lossless", "flac", "flac", "flac"),
        ("alac", "M4A  ·  Apple Lossless", "m4a", "ipod", "alac"),
        ("aiff", "AIFF  ·  PCM", "aiff", "aiff", "pcm_s16be"),
        ("aac", "AAC  ·  ADTS", "aac", "adts", "aac"),
        ("opus", "Opus  ·  Ogg", "opus", "opus", "libopus"),
        ("ogg", "OGG  ·  Vorbis", "ogg", "ogg", "libvorbis"),
        ("wma", "WMA  ·  Windows Media", "wma", "asf", "wmav2"),
        ("ac3", "AC-3", "ac3", "ac3", "ac3"),
        ("mp2", "MP2", "mp2", "mp2", "mp2"),
        ("caf", "CAF  ·  PCM", "caf", "caf", "pcm_s16le"),
        ("au", "AU  ·  PCM", "au", "au", "pcm_s16be"),
    ):
        items.append(Profile(key, label, ext, muxer, "", encoder, "Audio"))
    return tuple(p for p in items if p.muxer in muxers and
                 all(not codec or codec in encoders for codec in (p.video, p.audio)))


def _direct_listing(executable: str, flag: str) -> set[str]:
    """Read actual component names, ignoring the capability key and descriptions."""
    listing = subprocess.run([executable, "-hide_banner", flag], check=True,
                             capture_output=True, timeout=20, **_WINDOW)
    text = listing.stdout.decode("utf8", "replace")
    if flag == "-protocols":
        # An output-only protocol cannot be used for reading the selected file.
        return set(text.partition("Input:")[2].partition("Output:")[0].split())
    return {name for line in text.splitlines()
            if re.match(r"^\s*[A-Z.]{1,8}\s+\S+", line)
            for name in line.split()[1].split(",") if name != "="}


def direct_tools(directory: Path | None = None) -> Tools:
    """Check the same store policy as camera conversion before exposing presets."""
    ffmpeg, ffprobe = converter_find_tools(directory)
    report = converter_verify_tools(ffmpeg, ffprobe)
    for tool in (ffmpeg, ffprobe):
        if "fd" not in _direct_listing(tool, "-protocols"):
            raise ConversionProcessError(
                f"{Path(tool).name} lacks seekable file input (fd). Choose updated video tools in Setup.")
    filters = _direct_listing(ffmpeg, "-filters")
    encoders = _direct_listing(ffmpeg, "-encoders")
    if not {"split", "palettegen", "paletteuse"} <= filters:
        encoders.discard("gif")
    if "fps" not in filters:
        encoders.difference_update(("gif", "apng", "mpeg2video"))
    profiles = direct_profiles(encoders, _direct_listing(ffmpeg, "-muxers"))
    if not profiles:
        raise ConversionProcessError("No compatible output formats found. Check the video tools in Setup.")
    return Tools(ffmpeg, ffprobe, report["tools"]["ffmpeg"]["version"], profiles)


def direct_time(seconds: float) -> str:
    """Format an absolute timestamp to the nearest millisecond without rollover errors."""
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Time must be a non-negative number.")
    minutes, millis = divmod(round(seconds * 1000), 60000)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{millis // 1000:02d}.{millis % 1000:03d}"


def direct_seconds(text: str) -> float:
    """Parse decimal seconds, MM:SS or HH:MM:SS with optional milliseconds."""
    chunks = text.strip().split(":")
    if (len(chunks) > 3 or not re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,3})?", chunks[-1])
            or any(not re.fullmatch(r"[0-9]{1,9}", part) for part in chunks[:-1])):
        raise ValueError("Use seconds or hours:minutes:seconds, for example 00:01:23.500.")
    values = [float(c.replace(",", ".")) for c in chunks]
    if any(value >= 60 for value in values[1:]):
        raise ValueError("Seconds and minutes after a colon must be under 60.")
    return sum(value * 60 ** power for power, value in enumerate(reversed(values)))


def direct_range(media: Media, start: str = "", end: str = "") -> tuple[float, float | None]:
    """Validate the exact range. An empty end keeps the entire tail, including unknown durations."""
    left = direct_seconds(start) if start.strip() else 0.0
    right = direct_seconds(end) if end.strip() else None
    if media.duration and (left >= media.duration or (right is not None and right > media.duration + .00051)):
        raise ValueError(f"Keep both trim points within {direct_time(media.duration)}.")
    if right is not None and right <= left:
        raise ValueError("End must be later than Start. Clear End to keep the rest of the file.")
    return left, right


def _direct_identity(info: os.stat_result) -> tuple[int, int, int, int]:
    """Identify either a pathname or the exact open file handed to a child."""
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


@contextmanager
def _direct_open(source: Path, identity: tuple[int, int, int, int]) -> Iterator[BinaryIO]:
    """Catch a replacement between planning the operation and opening the source."""
    with source.open("rb") as stream:
        if _direct_identity(os.fstat(stream.fileno())) != identity:
            raise ValueError("The file changed. Reopen it and try again.")
        yield stream


def _direct_read(command: list[str], source: Path, identity: tuple[int, int, int, int],
                 timeout: int = 25) -> bytes:
    """Run a short operation with a real, seekable stdin and no console window."""
    try:
        with _direct_open(source, identity) as stream:
            result = subprocess.run(command, stdin=stream, capture_output=True, timeout=timeout, **_WINDOW)
    except subprocess.TimeoutExpired as error:
        raise ConversionProcessError(f"Reading {source.name} took too long. Check the drive and retry.") from error
    except PermissionError as error:
        raise PermissionError(f"Cannot read {source.name}. Re-select it with Add files and confirm access.") from error
    if result.returncode or not result.stdout:
        raise ConversionProcessError(f"Cannot read {source.name}. Choose a complete, unprotected local media file.")
    return result.stdout


def direct_probe(tools: Tools, path: Path) -> Media:
    """Inspect local streams. An album cover never counts as the video track."""
    path = path.absolute()
    if not path.is_file():
        raise ValueError(f"Select a local file that is available on this device: {path.name}")
    identity = _direct_identity(path.stat())
    raw = _direct_read([tools.ffprobe, "-v", "error", "-show_entries",
                        "format=duration,format_name:stream=index,codec_type,codec_name,width,height,duration:stream_disposition=attached_pic",
                        "-of", "json", *_INPUT], path, identity)
    data = json.loads(raw)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    if not video and not audio:
        raise ValueError(f"{path.name} contains no playable video or audio.")
    duration = 0.0
    for obj in (data.get("format", {}), video, audio):
        try:
            value = float(obj["duration"])
        except (KeyError, ValueError, TypeError):
            continue
        if math.isfinite(value) and value > 0:
            duration = value
            break
    return Media(path, duration, video.get("index"), audio.get("index"),
                 video.get("width", 0), video.get("height", 0),
                 video.get("codec_name", ""), audio.get("codec_name", ""), identity,
                 data.get("format", {}).get("format_name", ""))


def _direct_input(media: Media, position: float) -> list[str]:
    """Use accurate input seeking except on streams without a reliable keyframe index."""
    seek = ["-ss", f"{position:.6f}"] if position else []
    # Input seeking on an MPEG transport stream can skip the entire first GOP.
    # Decode up to the cut instead, including when previewing or saving a still.
    if media.format_name in ("mpegts", "mpeg"):
        return [*_INPUT, *seek]
    return [*seek, *_INPUT]


def direct_preview(tools: Tools, media: Media, position: float, width: int, height: int) -> bytes:
    """Produce a bounded PPM still, readable by Tk without Pillow or an optional PNG encoder."""
    if media.video is None or not math.isfinite(position) or position < 0:
        raise ValueError("Select a video and a valid preview position.")
    width, height = max(2, min(width, 1600)), max(2, min(height, 1000))
    seek = min(position, max(0, media.duration - .08)) if media.duration else position
    args = [tools.ffmpeg, "-nostdin", "-v", "error", *_direct_input(media, seek),
            "-map", f"0:{media.video}", "-frames:v", "1", "-vf",
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:reset_sar=1",
            "-c:v", "ppm", "-pix_fmt", "rgb24", "-f", "image2pipe", "pipe:1"]
    return _direct_read(args, media.path, media.identity)


def direct_check_folder(folder: Path) -> None:
    """Test actual create/write/remove access on the chosen volume without touching other files."""
    if not folder.is_dir():
        raise ValueError("Choose an existing output folder. Reconnect the drive if it was removed.")
    try:
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".mediatovideo-access-") as file:
            file.write(b"ok")
            file.flush()
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise ValueError(f"{folder} is full. Free space or choose another drive.") from error
        raise PermissionError(f"Cannot write to {folder}. Select the folder again, check its permissions "
                              "or choose a writable folder on this device.") from error


def _direct_path_key(path: Path) -> str:
    """Reserve canonically equivalent spellings together on case-insensitive volumes."""
    return unicodedata.normalize("NFC", str(path.absolute())).casefold()


def direct_plan(tools: Tools, media: Media, folder: Path, key: str, *,
                start: str = "", end: str = "", size: str = "Original",
                quality: str = "Balanced", mute: bool = False, name: str = "",
                reserved: tuple[Path, ...] = ()) -> Export:
    """Plan a compatible export without overwriting the original or a sibling job."""
    profile = next((p for p in tools.profiles if p.key == key), None)
    if profile is None:
        raise ValueError("Choose an available export format.")
    if profile.video and media.video is None:
        raise ValueError(f"{media.path.name} has no video track. Choose an audio format.")
    if not profile.video and media.audio is None:
        raise ValueError(f"{media.path.name} has no audio track to extract.")
    if size not in _SIZE or quality not in _QUALITY:
        raise ValueError("Choose a size and quality from the available options.")
    left, right = direct_range(media, start, "" if profile.still else end)
    if not folder.is_dir():
        raise ValueError("Choose an output folder before exporting.")
    stem = name.strip() or media.path.stem
    if name.strip() and stem.lower().endswith("." + profile.ext):
        stem = stem[:-(len(profile.ext) + 1)]
    reserved_device = re.fullmatch(
        r"(?i)(con|prn|aux|nul|conin\$|conout\$|com[1-9¹²³]|lpt[1-9¹²³])", stem.split(".")[0].rstrip())
    if name.strip() and (re.search(r'[<>:"/\\|?*\x00-\x1f]', stem) or stem.endswith((".", " "))
                         or reserved_device):
        raise ValueError("Use a simple filename without a path, reserved characters or a trailing dot.")
    if reserved_device:
        stem = "_" + stem
    # Leave room for the suffix on filesystems that count UTF-8 bytes.
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", stem).encode("utf8")[:220].decode("utf8", "ignore")
    if not stem.strip(". "):
        raise ValueError("Enter a filename with at least one letter or number.")
    used = {_direct_path_key(p) for p in (*reserved, media.path)}
    for i in range(1, 10001):
        target = folder / f"{stem}{'' if i == 1 else f' ({i})'}.{profile.ext}"
        if _direct_path_key(target) not in used and not os.path.lexists(target):
            return Export(media, target, profile, left, right, size, quality, mute and bool(profile.video))
    raise ValueError("Choose another output name. Too many numbered copies exist.")


def _direct_video(job: Export) -> list[str]:
    profile = job.profile
    codec = profile.video
    crf, vt_quality, quant, _ = _QUALITY[job.quality]
    args = ["-map", f"0:{job.media.video}", "-c:v", codec]
    height = _SIZE[job.size]
    filters = []
    if profile.kind == "Animation":
        filters += ["fps=12"]
        height = height or 480
    if profile.key == "mpg":
        filters.append("fps=25")
    # Fit landscape and portrait sources without upscaling. Most 4:2:0
    # encoders also require an even frame size on both axes.
    if height:
        width = height * 16 // 9
        filters.append(f"scale=w='min(iw,if(gte(iw,ih),{width},{height}))':"
                       f"h='min(ih,if(gte(iw,ih),{height},{width}))':"
                       "force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1")
    elif profile.kind == "Video" and codec != "ffv1":
        filters.append("pad=ceil(iw/2)*2:ceil(ih/2)*2")
    if codec in ("libx264", "libx265"):
        args += ["-preset", "medium", "-crf", str(crf)]
    elif codec.endswith("_videotoolbox"):
        args += ["-q:v", str(vt_quality)]
    elif codec == "libvpx-vp9":
        args += ["-crf", str(crf + 10), "-b:v", "0", "-row-mt", "1", "-cpu-used", "4"]
    elif codec in ("mpeg4", "mpeg2video", "wmv2", "mjpeg"):
        args += ["-q:v", str(quant)]
    elif codec == "prores_ks":
        args += ["-profile:v", "2", "-pix_fmt", "yuv422p10le"]
    elif codec == "gif":
        args += ["-loop", "0"]
        # A per-frame palette keeps memory bounded for long clips.
        filters += ["split[a][b];[a]palettegen=stats_mode=single[p];[b][p]paletteuse=new=1"]
    elif codec == "apng":
        args += ["-plays", "0"]
    if profile.key == "hevc":
        args += ["-tag:v", "hvc1"]
    if profile.kind == "Video" and codec not in ("prores_ks", "ffv1"):
        args += ["-pix_fmt", "yuv420p"]
    if filters:
        args += ["-vf", ",".join(filters)]
    if profile.still:
        args += ["-frames:v", "1"]
    return args


def _direct_audio(job: Export) -> list[str]:
    codec = job.profile.audio
    if not codec or job.media.audio is None or job.mute:
        return ["-an"]
    args = ["-map", f"0:{job.media.audio}", "-c:a", codec]
    if codec not in ("flac", "alac") and not codec.startswith("pcm_"):
        args += ["-b:a", _QUALITY[job.quality][3]]
    if codec in ("mp2", "wmav2", "ac3", "libopus", "libmp3lame"):
        args += ["-ar", "48000", "-ac", "2"]
    return args


def direct_command(tools: Tools, job: Export, temporary: Path) -> list[str]:
    """Build an argument vector. In/out times are relative to the selected source."""
    command = [tools.ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-n"]
    # Stream headers alone do not prove a very short clip contains any frames.
    command += ["-abort_on", "empty_output_stream", *_direct_input(job.media, job.start),
                "-map_metadata", "-1", "-map_chapters", "-1", "-sn", "-dn"]
    if job.end is not None:
        command += ["-t", f"{job.length:.6f}"]
    command += _direct_video(job) if job.profile.video else ["-vn"]
    command += _direct_audio(job)
    if job.profile.muxer in ("mp4", "ipod", "mov"):
        command += ["-movflags", "+faststart"]
    return [*command, "-progress", "pipe:1", "-nostats", "-f", job.profile.muxer, str(temporary.absolute())]


def _direct_cancel(cancel: threading.Event) -> None:
    if cancel.is_set():
        raise ConversionCancelled()


def _direct_encode(command: list[str], job: Export, cancel: threading.Event,
                   progress: Callable[[float], None]) -> None:
    """Poll independently of FFmpeg output so a silent encoder can be cancelled."""
    _direct_cancel(cancel)
    with _direct_open(job.media.path, job.media.identity) as stream, subprocess.Popen(
            command, stdin=stream, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf8", errors="replace", **_WINDOW) as proc:
        lines: queue.Queue[str | None] = queue.Queue()

        def read() -> None:
            try:
                for line in proc.stdout:
                    lines.put(line.strip())
            finally:
                lines.put(None)

        reader = threading.Thread(target=read, name="Export progress", daemon=True)
        reader.start()
        errors: deque[str] = deque(maxlen=6)
        try:
            while True:
                _direct_cancel(cancel)
                try:
                    line = lines.get(timeout=.15)
                except queue.Empty:
                    continue
                if line is None:
                    break
                key, sep, value = line.partition("=")
                if key == "out_time_us" and job.length > 0 and value.lstrip("-").isdigit():
                    progress(max(.01, min(.94, int(value) / 1_000_000 / job.length * .94)))
                elif line and (not sep or line.startswith("[")):
                    errors.append(line[:260])
            # A process may close stdout before its encoder or muxer exits.
            while proc.poll() is None:
                if cancel.wait(.05):
                    raise ConversionCancelled()
            _direct_cancel(cancel)
            if proc.returncode:
                detail = next((s for s in errors if "space left" in s.lower()), None)
                hint = "Free up disk space and retry." if detail else "Try another format or check the source."
                raise ConversionProcessError(f"Could not export {job.media.path.name}. {hint}\n" +
                                             "\n".join(errors)[-650:])
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            reader.join(timeout=2)


def _direct_publish(source: Path, target: Path, cancel: threading.Event) -> None:
    """Publish without clobbering a racing writer, including on FAT/exFAT drives."""
    _direct_cancel(cancel)
    try:
        os.link(source, target)
        return
    except FileExistsError:
        raise
    except OSError as error:
        if error.errno not in {errno.EPERM, errno.EACCES, errno.ENOTSUP, errno.EXDEV, errno.EINVAL,
                               errno.ENOSYS, errno.EMLINK}:
            raise
    # Hard links may be unavailable. Create exclusively and only remove a file
    # we opened ourselves. A pre-existing destination must always survive.
    with source.open("rb") as src, target.open("xb") as dst:
        identity = os.fstat(dst.fileno())
        try:
            while chunk := src.read(2 * 1024 * 1024):
                _direct_cancel(cancel)
                dst.write(chunk)
            _direct_cancel(cancel)
            dst.close()
        except BaseException:
            dst.close()
            if os.path.lexists(target) and os.path.samestat(identity, target.lstat()):
                target.unlink()
            raise


def direct_export(tools: Tools, job: Export, cancel: threading.Event | None = None,
                  progress: Callable[[float], None] | None = None) -> Path:
    """Encode, probe the result, then publish exclusively. Never replace the source."""
    cancel = cancel or threading.Event()
    progress = progress or (lambda _: None)
    _direct_cancel(cancel)
    if job.profile not in tools.profiles or job.media.identity != _direct_identity(job.media.path.stat()):
        raise ValueError("The file or video tools changed. Reopen the file and try again.")
    if os.path.lexists(job.target):
        raise FileExistsError(f"{job.target.name} already exists. Choose another output name.")
    direct_check_folder(job.target.parent)
    # Mac child processes inherit only static sandbox grants. The parent
    # publishes the validated private file using its user-selected access.
    folder = None if distribution_macos_store() else job.target.parent
    with tempfile.TemporaryDirectory(dir=folder, prefix=".mediatovideo-") as scratch:
        staged = Path(scratch) / ("export." + job.profile.ext)
        progress(.01)
        _direct_encode(direct_command(tools, job, staged), job, cancel, progress)
        _direct_cancel(cancel)
        progress(.95)
        _direct_cancel(cancel)
        if not staged.is_file() or not staged.stat().st_size:
            raise ConversionProcessError("No frames were exported. Move Start earlier or extend the clip.")
        output = direct_probe(tools, staged)
        expect_audio = bool(job.profile.audio and job.media.audio is not None and not job.mute)
        if ((output.video is not None) != bool(job.profile.video)
                or (output.audio is not None) != expect_audio):
            raise ConversionProcessError("The exported tracks did not match your settings. Try a longer clip.")
        if job.media.identity != _direct_identity(job.media.path.stat()):
            raise ConversionProcessError("The source changed during export. Reopen it and try again.")
        progress(.98)
        _direct_publish(staged, job.target, cancel)
    progress(1.0)
    return job.target
