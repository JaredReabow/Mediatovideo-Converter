"""The Windows store capture must not crop or interpolate the real window."""
import unittest
from unittest import mock

from scripts.ci import capture_windows_app

from scripts.ci.capture_windows_app import _desktop_frame, _validate_pixels


class WindowFrameTests(unittest.TestCase):
    def test_small_virtual_desktop_preserves_pixels(self):
        window = bytes(range(24))
        width, height, data = _desktop_frame(window, 3, 2, 7, 4)
        self.assertEqual((width, height, len(data)), (7, 4, 112))
        self.assertEqual(data[36:48] + data[64:76], window)
        self.assertEqual(data[:4], bytes((24, 33, 48, 255)))

    def test_do_not_crop_or_resize(self):
        window = bytes(range(24))
        self.assertEqual(_desktop_frame(window, 3, 2, 2, 2), (3, 2, window))

    def test_empty_and_blank_windows_rejected(self):
        with self.assertRaises(ValueError):
            _desktop_frame(b"", 3, 2, 7, 4)
        with self.assertRaises(RuntimeError):
            _validate_pixels(bytes(32 * 32 * 4), 32, 32)


class WindowCaptureVersionTests(unittest.TestCase):
    def test_cli_passes_selected_version_to_capture(self):
        args = ["capture_windows_app.py", "--executable", "app.exe", "--output", "out.png", "--version", "0.5.1"]
        with mock.patch("sys.argv", args), mock.patch.object(capture_windows_app, "capture") as capture:
            self.assertEqual(capture_windows_app.main(), 0)
        self.assertEqual(capture.call_args.args[-1], "0.5.1")
