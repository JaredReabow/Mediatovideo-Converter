"""Tests for output naming and dependency discovery policies."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mediatovideo_converter import converter
from mediatovideo_converter.converter import (
    ConversionProcessError,
    FFmpegNotFoundError,
    converter_convert,
    converter_convert_mkv_to_mp4,
    converter_find_tools,
    converter_plan_targets,
)
from mediatovideo_converter.models import (
    ConversionOptions,
    MediaGroup,
    NamingMode,
    OutputLayout,
    VideoFormat,
)


class ConverterPlanningTests(unittest.TestCase):
    """Verify portable, deterministic output paths."""

    def test_mirrored_category_filename(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            group = self._group(root, "Front: Camera")
            options = ConversionOptions(
                output_root=root / "output",
                output_layout=OutputLayout.MIRROR_DATES,
                video_format=VideoFormat.MP4_H264,
                naming_mode=NamingMode.MONTH_DAY_CATEGORY,
            )

            targets = converter_plan_targets((group,), options)

            self.assertEqual(
                targets[0],
                root / "output" / "2026" / "07" / "17" / "07-17-Front- Camera.mp4",
            )

    def test_flat_duplicate_names_receive_numeric_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            groups = (self._group(root, "Front"), self._group(root, "Rear"))
            options = ConversionOptions(
                output_root=root / "output",
                output_layout=OutputLayout.FLAT,
                video_format=VideoFormat.MKV_COPY,
                naming_mode=NamingMode.MONTH_DAY,
            )

            targets = converter_plan_targets(groups, options)

            self.assertEqual(targets[0].name, "07-17.mkv")
            self.assertEqual(targets[1].name, "07-17-2.mkv")

    def test_custom_ffmpeg_folder_requires_both_tools(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            suffix = ".exe" if os.name == "nt" else ""
            (directory / f"ffmpeg{suffix}").touch()

            with self.assertRaises(FFmpegNotFoundError):
                converter_find_tools(directory)

            (directory / f"ffprobe{suffix}").touch()
            ffmpeg, ffprobe = converter_find_tools(directory)
            self.assertTrue(ffmpeg.endswith(f"ffmpeg{suffix}"))
            self.assertTrue(ffprobe.endswith(f"ffprobe{suffix}"))

    def test_mkv_converter_refuses_to_overwrite_existing_mp4(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.mkv"
            target = root / "source.mp4"
            source.write_bytes(b"mkv")
            target.write_bytes(b"existing")

            with self.assertRaisesRegex(
                ConversionProcessError, "will not be overwritten"
            ):
                converter_convert_mkv_to_mp4(source, target)

            self.assertEqual(target.read_bytes(), b"existing")

    def test_mkv_converter_requires_mkv_input_extension(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.avi"
            source.write_bytes(b"video")

            with self.assertRaisesRegex(ConversionProcessError, "not an MKV"):
                converter_convert_mkv_to_mp4(source, root / "output.mp4")

    def test_mac_store_worker_uses_private_paths_for_media(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "camera.mkv"
            target = root / "converted.mp4"
            source.write_bytes(b"clip")

            def encode(command, destination, *_):
                staged_input = Path(command[command.index("-i") + 1])
                self.assertNotEqual(staged_input, source)
                self.assertEqual(staged_input.read_bytes(), b"clip")
                self.assertNotEqual(destination.parent, target.parent)
                self.assertIn("h264_videotoolbox", command)
                destination.write_bytes(b"converted")

            with (
                patch.object(converter, "distribution_macos_store", return_value=True),
                patch.object(converter, "converter_find_tools", return_value=("ffmpeg", "ffprobe")),
                patch.object(converter, "_converter_verified_tools"),
                patch.object(converter, "_converter_probe_readable_media", return_value=1.0),
                patch.object(converter, "_converter_encode", side_effect=encode),
            ):
                result = converter_convert_mkv_to_mp4(source, target)

            self.assertEqual(result.output, target.resolve())
            self.assertEqual(target.read_bytes(), b"converted")
            self.assertEqual(source.read_bytes(), b"clip")

    @unittest.skipIf(os.name == "nt", "POSIX fake executable smoke test")
    def test_conversion_pipeline_publishes_completed_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / "tools"
            tools.mkdir()
            self._write_fake_tool(
                tools / "ffprobe",
                "import sys\nprint('1.0')\n",
            )
            self._write_fake_tool(
                tools / "ffmpeg",
                "import pathlib, sys\n"
                "pathlib.Path(sys.argv[-1]).write_bytes(b'converted')\n"
                "print('out_time_us=1000000', flush=True)\n"
                "print('progress=end', flush=True)\n",
            )
            group = self._group(root, "Front")
            group.files[0].parent.mkdir(parents=True)
            group.files[0].write_bytes(b"clip")
            options = ConversionOptions(
                output_root=root / "output",
                output_layout=OutputLayout.FLAT,
                video_format=VideoFormat.MKV_COPY,
                naming_mode=NamingMode.MONTH_DAY_CATEGORY,
                ffmpeg_directory=tools,
            )
            events: list[str] = []

            summary = converter_convert(
                (group,), options, event=lambda name, _details: events.append(name)
            )

            self.assertFalse(summary.cancelled)
            self.assertFalse(summary.failed_groups)
            self.assertEqual(len(summary.completed), 1)
            self.assertEqual(summary.completed[0].read_bytes(), b"converted")
            self.assertIn("encoding_progress", events)
            self.assertIn("group_completed", events)

    @unittest.skipIf(os.name == "nt", "POSIX fake executable smoke test")
    def test_mkv_conversion_pipeline_publishes_mp4(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tools = root / "tools"
            tools.mkdir()
            self._write_fake_tool(tools / "ffprobe", "print('2.0')\n")
            self._write_fake_tool(
                tools / "ffmpeg",
                "import pathlib, sys\n"
                "pathlib.Path(sys.argv[-1]).write_bytes(b'mp4')\n"
                "print('out_time_us=2000000', flush=True)\n"
                "print('progress=end', flush=True)\n",
            )
            source = root / "recording.mkv"
            target = root / "recording.mp4"
            source.write_bytes(b"mkv")
            events: list[str] = []

            result = converter_convert_mkv_to_mp4(
                source,
                target,
                ffmpeg_directory=tools,
                event=lambda name, _details: events.append(name),
            )

            self.assertFalse(result.cancelled)
            self.assertEqual(result.output, target.resolve())
            self.assertEqual(target.read_bytes(), b"mp4")
            self.assertIn("single_started", events)
            self.assertIn("encoding_progress", events)
            self.assertIn("single_completed", events)

    @staticmethod
    def _group(root: Path, category: str) -> MediaGroup:
        """Build a representative one-clip group."""

        clip = root / "2026" / "07" / "17" / category / "001.media"
        return MediaGroup(
            day_root=root / "2026" / "07" / "17",
            year="2026",
            month="07",
            day="17",
            category=category,
            files=(clip,),
        )

    @staticmethod
    def _write_fake_tool(path: Path, body: str) -> None:
        """Write an executable Python command used as a deterministic test tool."""

        preflight = (
            "import sys\n"
            f"if '-version' in sys.argv: print('{path.name} version 8.1.2'); sys.exit(0)\n"
            "if '-encoders' in sys.argv: print(' V..... libx264\\n A..... aac'); sys.exit(0)\n"
            "if '-demuxers' in sys.argv: print(' D concat'); sys.exit(0)\n"
        )
        path.write_text(f"#!{sys.executable}\n{preflight}{body}", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
