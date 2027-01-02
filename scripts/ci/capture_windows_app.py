"""Capture one Windows application window through its process-owned HWND.

The helper launches the frozen Mediatovideo Converter, finds the top-level
window owned by that exact process, sizes it to a desktop screenshot frame,
and uses PrintWindow so no desktop or other application is captured. It stops
the process it started before returning, including on failure.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import struct
import subprocess
import sys
import time
import traceback
import zlib
from ctypes import wintypes
from pathlib import Path


WM_CLOSE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SW_SHOWNORMAL = 1
PW_RENDERFULLCONTENT = 0x2
DIB_RGB_COLORS = 0
RDW_INVALIDATE = 0x0001
RDW_ALLCHILDREN = 0x0080
RDW_UPDATENOW = 0x0100
RDW_FRAME = 0x0400


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _window_title(user32, hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


def _find_process_window(user32, process_id: int, timeout: float, expected_title: str) -> tuple[int, str]:
    """Return this release's main window, excluding setup dialogs and unrelated processes."""
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    deadline = time.monotonic() + timeout
    last_titles: list[str] = []

    def find_once() -> tuple[int, str] | None:
        matches: list[tuple[int, str]] = []
        titles: list[str] = []

        @WNDENUMPROC
        def callback(hwnd, _lparam):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value != process_id:
                return True
            title = _window_title(user32, hwnd)
            if title:
                titles.append(title)
            if not user32.IsWindowVisible(hwnd):
                return True
            rect = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            if rect.right - rect.left < 300 or rect.bottom - rect.top < 300:
                return True
            if title == expected_title:
                matches.append((int(hwnd), title))
            return True

        user32.EnumWindows(callback, 0)
        last_titles[:] = titles
        return matches[0] if matches else None

    while time.monotonic() < deadline:
        found = find_once()
        if found:
            return found
        time.sleep(0.25)
    raise RuntimeError(f"No Mediatovideo Converter window appeared. Titles seen: {last_titles}")


def _read_window_pixels(user32, gdi32, hwnd: int, width: int, height: int) -> bytes:
    """Render hwnd with PrintWindow and return top-down RGBA pixel bytes."""
    window_dc = user32.GetDC(hwnd)
    if not window_dc:
        raise RuntimeError("GetDC failed")
    memory_dc = gdi32.CreateCompatibleDC(window_dc)
    if not memory_dc:
        user32.ReleaseDC(hwnd, window_dc)
        raise RuntimeError("CreateCompatibleDC failed")
    bitmap = gdi32.CreateCompatibleBitmap(window_dc, width, height)
    if not bitmap:
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)
        raise RuntimeError("CreateCompatibleBitmap failed")
    old_object = gdi32.SelectObject(memory_dc, bitmap)
    try:
        user32.RedrawWindow(
            hwnd,
            None,
            None,
            RDW_INVALIDATE | RDW_ALLCHILDREN | RDW_UPDATENOW | RDW_FRAME,
        )
        printed = bool(user32.PrintWindow(hwnd, memory_dc, PW_RENDERFULLCONTENT))
        if not printed:
            printed = bool(user32.PrintWindow(hwnd, memory_dc, 0))
        if not printed:
            raise RuntimeError("PrintWindow returned false")

        gdi32.SelectObject(memory_dc, old_object)
        old_object = None
        bitmap_info = BITMAPINFO()
        bitmap_info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bitmap_info.bmiHeader.biWidth = width
        bitmap_info.bmiHeader.biHeight = -height
        bitmap_info.bmiHeader.biPlanes = 1
        bitmap_info.bmiHeader.biBitCount = 32
        bitmap_info.bmiHeader.biCompression = 0
        buffer = ctypes.create_string_buffer(width * height * 4)
        copied = gdi32.GetDIBits(
            memory_dc,
            bitmap,
            0,
            height,
            buffer,
            ctypes.byref(bitmap_info),
            DIB_RGB_COLORS,
        )
        if copied != height:
            raise RuntimeError(f"GetDIBits copied {copied} rows, expected {height}")
        source = buffer.raw
        rgba = bytearray(width * height * 4)
        for index in range(0, len(source), 4):
            rgba[index] = source[index + 2]
            rgba[index + 1] = source[index + 1]
            rgba[index + 2] = source[index]
            rgba[index + 3] = 255
        return bytes(rgba)
    finally:
        if old_object:
            gdi32.SelectObject(memory_dc, old_object)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory_dc)
        user32.ReleaseDC(hwnd, window_dc)


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def _write_png(path: Path, width: int, height: int, rgba: bytes) -> None:
    stride = width * 4
    filtered = b"".join(b"\x00" + rgba[row * stride:(row + 1) * stride] for row in range(height))
    payload = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(filtered, 9))
        + _png_chunk(b"IEND", b"")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)


def _desktop_frame(rgba: bytes, width: int, height: int,
                   requested_width: int, requested_height: int) -> tuple[int, int, bytes]:
    """Keep the app pixel-for-pixel when Windows caps a window to a small virtual desktop."""
    if min(width, height) < 1 or len(rgba) != width * height * 4:
        raise ValueError("Incomplete capture")
    canvas_width = max(width, requested_width)
    canvas_height = max(height, requested_height)
    if (canvas_width, canvas_height) == (width, height):
        return width, height, rgba

    left = (canvas_width - width) // 2
    top = (canvas_height - height) // 2
    canvas = bytearray((24, 33, 48, 255)) * (canvas_width * canvas_height)
    stride = width * 4
    for row in range(height):
        start = ((top + row) * canvas_width + left) * 4
        canvas[start:start + stride] = rgba[row * stride:(row + 1) * stride]
    return canvas_width, canvas_height, bytes(canvas)


def _validate_pixels(rgba: bytes, width: int, height: int) -> tuple[int, float]:
    """Reject wholly blank captures using sampled colour diversity."""
    colors: set[tuple[int, int, int]] = set()
    different = 0
    sampled = 0
    background = tuple(rgba[0:3])
    for y in range(0, height, 8):
        row = y * width * 4
        for x in range(0, width, 8):
            offset = row + x * 4
            color = tuple(rgba[offset:offset + 3])
            colors.add(color)
            sampled += 1
            if color != background:
                different += 1
    ratio = different / max(1, sampled)
    if len(colors) < 16 or ratio < 0.02:
        raise RuntimeError(
            f"PrintWindow capture appears blank: unique_colors={len(colors)} "
            f"non_background_ratio={ratio:.4f}"
        )
    return len(colors), ratio


def capture(executable: Path, output: Path, width: int, height: int, timeout: float, version: str) -> None:
    if sys.platform != "win32":
        raise RuntimeError("Window capture is only supported on Windows")
    if not executable.is_file():
        raise FileNotFoundError(executable)

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.RedrawWindow.argtypes = [
        wintypes.HWND, ctypes.POINTER(RECT), wintypes.HRGN, wintypes.UINT,
    ]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
        ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
    ]

    if min(width, height, timeout) <= 0:
        raise ValueError("Dimensions and timeout must be positive")
    if not version.strip():
        raise ValueError("Application version must not be empty")
    expected_title = f"Mediatovideo Converter {version}"
    hwnd = None
    process = subprocess.Popen([str(executable)], cwd=str(executable.parent))
    try:
        hwnd, title = _find_process_window(user32, process.pid, timeout, expected_title)
        user32.ShowWindow(hwnd, SW_SHOWNORMAL)
        user32.SetWindowPos(hwnd, 0, 0, 0, width, height, SWP_SHOWWINDOW | SWP_FRAMECHANGED)
        user32.SetForegroundWindow(hwnd)
        user32.UpdateWindow(hwnd)
        time.sleep(1.5)

        rect = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            raise RuntimeError("GetWindowRect failed after sizing")
        actual_width = rect.right - rect.left
        actual_height = rect.bottom - rect.top
        if actual_width < 900 or actual_height < 650:
            raise RuntimeError(f"Window too small for the editor: {actual_width}x{actual_height}")

        # Recheck ownership after resizing so a recycled HWND cannot be captured.
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if process.poll() is not None or owner.value != process.pid or _window_title(user32, hwnd) != expected_title:
            raise RuntimeError("The main window changed before capture")
        rgba = _read_window_pixels(user32, gdi32, hwnd, actual_width, actual_height)
        unique, ratio = _validate_pixels(rgba, actual_width, actual_height)
        # Validate the raw app before adding any background so blank captures still fail.
        _write_png(output, *_desktop_frame(rgba, actual_width, actual_height, width, height))
        digest = hashlib.sha256(output.read_bytes()).hexdigest()
        print(f"WINDOW_TITLE={title}")
        print(f"WINDOW_HWND=0x{hwnd:X}")
        print(f"WINDOW_WIDTH={actual_width}")
        print(f"WINDOW_HEIGHT={actual_height}")
        print(f"UNIQUE_SAMPLED_COLORS={unique}")
        print(f"NON_BACKGROUND_SAMPLE_RATIO={ratio:.4f}")
        print(f"SCREENSHOT_SHA256={digest}")
        print(f"SCREENSHOT_PATH={output}")
    finally:
        if process.poll() is None and hwnd:
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == process.pid:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        try:
            process.wait(timeout=10 if hwnd else 0)
        except subprocess.TimeoutExpired:
            process.terminate()
            process.wait(timeout=15)
        print(f"STOPPED_PID={process.pid} EXIT_CODE={process.returncode}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--executable", type=Path, required=True)
    parser.add_argument("--version", required=True, help="Expected application version shown in the main window title.")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1366)
    parser.add_argument("--height", type=int, default=768)
    parser.add_argument("--timeout", type=float, default=45.0)
    arguments = parser.parse_args()
    try:
        capture(arguments.executable.resolve(), arguments.output.resolve(), arguments.width, arguments.height, arguments.timeout, arguments.version)
    except Exception as error:
        traceback.print_exc()
        print(f"SCREENSHOT_BLOCKER={type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
