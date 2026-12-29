"""Regression checks for file conversion, clip boundaries and safe publication."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from mediatovideo_converter import direct


class DirectTests(unittest.TestCase):
    """Use isolated files and fake tools unless a real subprocess is needed for cancellation."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.source = self.folder / "-O'Hara [映像] 100%.mp4"
        self.source.write_bytes(b"original")
        profiles = direct.direct_profiles(
            {"libx264", "aac", "pcm_s16le", "mjpeg", "gif", "libvpx-vp9"},
            {"mp4", "wav", "image2pipe", "gif", "webm", "flac"})
        self.tools = direct.Tools("ffmpeg", "ffprobe", "8.1.4", profiles)
        self.media = direct.Media(self.source, 65.25, 2, 1, 321, 241, "h264", "aac",
                                  direct._direct_identity(self.source.stat()))

    def _plan(self, key="mp4", **options):
        return direct.direct_plan(self.tools, self.media, self.folder, key, **options)

    def test_times_roll_over_parse_and_round_trip(self):
        self.assertEqual(direct.direct_time(3599.9999), "01:00:00.000")
        for text in ("65.250", "1:05,25", "00:01:05.250"):
            self.assertEqual(direct.direct_seconds(text), 65.25)
        for bad in ("", "-1", "nan", "inf", "1:60", "1:60:00", "::1", "1:2:3:4", "1.0001"):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                direct.direct_seconds(bad)
        for bad in (-.1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                direct.direct_time(bad)

    def test_ranges_allow_an_unknown_tail_and_reject_empty_or_outside(self):
        self.assertEqual(direct.direct_range(self.media, "1:00", "1:05.250"), (60, 65.25))
        self.assertEqual(direct.direct_range(replace(self.media, duration=0), "100"), (100, None))
        for start, end in (("1", "1"), ("5", "4"), ("65.250", ""), ("", "65.251")):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                direct.direct_range(self.media, start, end)

    def test_profiles_require_both_codecs_and_the_muxer(self):
        self.assertEqual({p.key for p in self.tools.profiles}, {"mp4", "wav", "jpg", "gif"})
        with self.assertRaises(ValueError):
            self._plan("webm")
        with self.assertRaisesRegex(ValueError, "no video"):
            direct.direct_plan(self.tools, replace(self.media, video=None), self.folder, "mp4")
        with self.assertRaisesRegex(ValueError, "no audio"):
            direct.direct_plan(self.tools, replace(self.media, audio=None), self.folder, "wav")

    def test_reject_output_only_fd_even_if_legacy_camera_conversion_is_supported(self):
        listing = b"Supported file protocols:\nInput:\n file\n pipe\nOutput:\n fd\n"
        with (patch.object(direct, "converter_find_tools", return_value=("ffmpeg", "ffprobe")),
              patch.object(direct, "converter_verify_tools"),
              patch.object(subprocess, "run", return_value=Mock(stdout=listing)),
              self.assertRaisesRegex(direct.ConversionProcessError, "seekable")):
            direct.direct_tools()

    def test_gif_requires_an_available_palette_filter(self):
        listings = {"-protocols": {"fd", "pipe"}, "-encoders": {"gif", "pcm_s16le"},
                    "-muxers": {"gif", "wav"}, "-filters": {"fps", "split", "palettegen"}}
        report = {"tools": {"ffmpeg": {"version": "8.1.4"}}}
        with (patch.object(direct, "converter_find_tools", return_value=("ffmpeg", "ffprobe")),
              patch.object(direct, "converter_verify_tools", return_value=report),
              patch.object(direct, "_direct_listing", side_effect=lambda exe, flag: listings[flag])):
            self.assertEqual([p.key for p in direct.direct_tools().profiles], ["wav"])

    def test_ignore_cover_art_and_use_audio_duration_when_container_has_none(self):
        data = {"format": {"duration": "N/A"}, "streams": [
            {"index": 0, "codec_type": "video", "disposition": {"attached_pic": 1}},
            {"index": 1, "codec_type": "audio", "codec_name": "mp3", "duration": "4.5"}]}
        with patch.object(direct, "_direct_read", return_value=json.dumps(data).encode()) as read:
            media = direct.direct_probe(self.tools, self.source)
        self.assertEqual((media.video, media.audio, media.duration), (None, 1, 4.5))
        self.assertEqual(read.call_args.args[0][-4:], ["-protocol_whitelist", "fd", "-i", "fd:"])

    def test_names_preserve_original_and_avoid_reserved_and_existing_targets(self):
        first = self._plan()
        self.assertEqual(first.target.name, self.source.stem + " (2).mp4")
        first.target.write_bytes(b"prior export")
        self.assertEqual(self._plan().target.name, self.source.stem + " (3).mp4")
        reserved = (self.folder / "Cafe\u0301.mp4",)
        self.assertEqual(self._plan(name="CAFÉ.MP4", reserved=reserved).target.name, "CAFÉ (2).mp4")
        self.assertLess(len(self._plan(name="海" * 300).target.name.encode()), 256)
        for name in ("../unsafe", r"dir\file", ".mp4", "...", "bad:", "con.txt", "NUL .mp4",
                     "LPT2", "com¹", "trailing..mp4", "bad\nname"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self._plan(name=name)
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_command_uses_only_the_selected_descriptor_and_exact_trim_length(self):
        job = self._plan(start="0.525", end="2.125", size="720p", mute=True)
        args = direct.direct_command(self.tools, job, self.folder / "stage.mp4")
        self.assertNotIn(str(self.source), args)
        self.assertIn("-n", args)
        self.assertNotIn("-y", args)
        self.assertIn("empty_output_stream", args)
        self.assertEqual(args[args.index("-i") + 1], "fd:")
        self.assertEqual(args[args.index("-ss") + 1], "0.525000")
        self.assertEqual(args[args.index("-t") + 1], "1.600000")
        self.assertLess(args.index("-ss"), args.index("-i"))
        self.assertIn("0:2", args)
        self.assertIn("-an", args)
        self.assertNotIn("0:1", args)
        self.assertIn("force_divisible_by=2", args[args.index("-vf") + 1])
        transport = replace(job, media=replace(self.media, format_name="mpegts"))
        args = direct.direct_command(self.tools, transport, self.folder / "stage.mp4")
        self.assertGreater(args.index("-ss"), args.index("-i"))

    def test_stills_ignore_end_and_extract_one_picture_audio_ignores_mute(self):
        job = self._plan("jpg", start="2", end="1")
        args = direct.direct_command(self.tools, job, self.folder / "stage.jpg")
        self.assertEqual(args[args.index("-frames:v") + 1], "1")
        self.assertIn("-an", args)
        self.assertNotIn("-t", args)
        args = direct.direct_command(self.tools, self._plan("wav", mute=True), self.folder / "stage.wav")
        self.assertIn("-vn", args)
        self.assertIn("0:1", args)

    def test_source_replacement_blocks_preview_and_export(self):
        job = self._plan()
        self.source.write_bytes(b"new contents")
        with patch.object(subprocess, "Popen") as child:
            with self.assertRaisesRegex(ValueError, "changed"):
                direct.direct_preview(self.tools, self.media, 1, 320, 180)
            with self.assertRaisesRegex(ValueError, "changed"):
                direct.direct_export(self.tools, job)
            child.assert_not_called()
        self.assertFalse(job.target.exists())

    def test_cancel_before_launch_leaves_only_original(self):
        cancel = threading.Event()
        with patch.object(subprocess, "Popen") as child, self.assertRaises(direct.ConversionCancelled):
            direct.direct_export(self.tools, self._plan(), cancel, lambda _: cancel.set())
        child.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [self.source])

    def test_cancellation_stops_a_real_child_without_waiting_for_more_output(self):
        cancel = threading.Event()
        command = [sys.executable, "-c", "import time; print('out_time_us=100000', flush=True); time.sleep(5)"]
        with self.assertRaises(direct.ConversionCancelled):
            direct._direct_encode(command, self._plan(), cancel, lambda _: cancel.set())
        self.assertFalse(any(t.name == "Export progress" for t in threading.enumerate()))

    def test_copy_fallback_cancellation_removes_only_its_own_partial_file(self):
        target = self.folder / "copy.mp4"
        cancel = Mock()
        cancel.is_set.side_effect = [False, False, True]
        with (patch.object(os, "link", side_effect=OSError(errno.EXDEV, "different drive")),
              self.assertRaises(direct.ConversionCancelled)):
            direct._direct_publish(self.source, target, cancel)
        self.assertFalse(target.exists())
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_racing_writer_is_preserved_on_both_publication_paths(self):
        job = self._plan()
        job.target.write_bytes(b"someone else's work")
        with self.assertRaises(FileExistsError):
            direct._direct_publish(self.source, job.target, threading.Event())
        with (patch.object(os, "link", side_effect=OSError(errno.EPERM, "no links")),
              self.assertRaises(FileExistsError)):
            direct._direct_publish(self.source, job.target, threading.Event())
        self.assertEqual(job.target.read_bytes(), b"someone else's work")

    def test_validation_failure_does_not_publish_or_leave_scratch_files(self):
        job = self._plan()

        def encode(command, *unused):
            Path(command[-1]).write_bytes(b"invalid")

        with (patch.object(direct, "_direct_encode", side_effect=encode),
              patch.object(direct, "direct_probe", return_value=replace(self.media, audio=None)),
              self.assertRaisesRegex(direct.ConversionProcessError, "tracks")):
            direct.direct_export(self.tools, job)
        self.assertEqual(list(self.folder.iterdir()), [self.source])


if __name__ == "__main__":
    unittest.main()
