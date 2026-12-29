"""Exercise the shipped GUI and video pipeline using only generated media."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any


def _self_test_run(command: list[str]) -> str:
    """Run a real video command with a deadline and include failure diagnostics."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, creationflags=flags)
    if result.returncode:
        raise RuntimeError(f'{Path(command[0]).name} failed: {result.stderr[-4000:]}')
    return result.stdout


def _self_test_gui() -> dict[str, Any]:
    """Run the file, clip, setup and camera workflows inside the shipped Tk process."""
    import time
    import tkinter as tk
    from tkinter import messagebox
    from . import direct
    from .WEB_UI import MediaToVideoApp, MkvToMp4Dialog

    root = tk.Tk()
    # Avoid hanging headless CI on a modal error. A real error must still fail
    # the test and its complete text must reach the machine-readable report.
    failures = []
    original = messagebox.showwarning, messagebox.showerror

    def record(title, detail, **_):
        failures.append(f'{title}: {detail}')

    def wait_for(predicate, what, seconds=35):
        until = time.monotonic() + seconds
        while True:
            root.update()
            if failures:
                raise RuntimeError(failures[0])
            if predicate():
                break
            if time.monotonic() >= until:
                raise RuntimeError(f'Timed out waiting for {what}. {studio.status.get()} {studio.health.get()}')
            time.sleep(.02)

    messagebox.showwarning = messagebox.showerror = record
    try:
        app = MediaToVideoApp(root)
        studio = app.studio
        wait_for(lambda: studio.tools is not None and app.ready_announced, 'media tools')
        for button in (studio.add_button, studio.export_one, studio.setup_button, studio.folder_button):
            if not button.winfo_viewable() or button.winfo_height() < 12:
                raise RuntimeError(f'Missing or clipped file control: {button.cget("text")}')
        studio.studio_setup()
        root.update()
        if not studio.wizard or not studio.wizard.winfo_viewable():
            raise RuntimeError('The setup guide did not open.')
        studio._setup_step(1)
        tools = studio.tools
        with tempfile.TemporaryDirectory(prefix='mediatovideo-editor-') as folder:
            studio.output.set(folder)
            if not studio._check_folder():
                raise RuntimeError(studio.access.get())
            studio._setup_step(2)
            studio._end_setup()
            source = Path(folder) / 'Small test.mov'
            _self_test_run([tools.ffmpeg, '-hide_banner', '-v', 'error', '-nostdin',
                            '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000',
                            '-t', '2', '-c:v', 'mpeg4', '-c:a', 'pcm_s16le', str(source)])
            studio.studio_add((source,))
            wait_for(lambda: not studio.busy and studio.preview_photo is not None, 'a preview frame')
            studio._set_position(.4)
            studio.mark_in.invoke()
            studio._set_position(1.6)
            studio.mark_out.invoke()
            if direct.direct_seconds(studio.start.get()) != .4 or direct.direct_seconds(studio.end.get()) != 1.6:
                raise RuntimeError('The trim handles did not retain their positions.')
            studio.export_one.invoke()
            wait_for(lambda: not studio.busy, 'the trimmed export', 65)
            if not studio.current.result or not source.is_file():
                raise RuntimeError('Missing original or trimmed copy.')
            clip = direct.direct_probe(tools, studio.current.result)
            if (clip.video_codec, clip.audio_codec) != ('h264', 'aac') or abs(clip.duration - 1.2) > .1:
                raise RuntimeError(f'Unexpected trimmed export: {clip.direct_summary()}')
            studio._toggle('right')
            studio._toggle('left')
            root.update()
            if studio.right.winfo_ismapped() or studio.left.winfo_ismapped():
                raise RuntimeError('A side panel did not collapse.')
            studio._toggle('left')
            studio._toggle('right')
            studio._remove(True)
        studio.studio_switch('camera')
        root.update()
        labels: dict[str, tk.Widget] = {}
        pending = list(studio.camera_host.winfo_children())
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            try:
                labels[str(widget.cget('text'))] = widget
            except tk.TclError:
                continue
        expected = ('Source', 'Output', '1. Scan source', '2. Convert videos', 'Open diagnostic log')
        for label in expected:
            widget = labels.get(label)
            if widget is None or not widget.winfo_viewable() or widget.winfo_width() <= 1:
                raise RuntimeError(f'The camera view did not realize its {label!r} control.')
        MkvToMp4Dialog(root)
        root.update()
        dialogs = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
        if not dialogs or not dialogs[0].winfo_viewable():
            raise RuntimeError('The MKV to MP4 dialog did not open.')
        return {'main_controls': list(expected), 'mkv_dialog': True, 'setup': True,
                'tk': root.tk.call('package', 'require', 'Tk'), 'preview': True,
                'trimmed_duration': clip.duration, 'formats': [p.key for p in tools.profiles]}
    finally:
        messagebox.showwarning, messagebox.showerror = original
        root.destroy()


def _self_test_video() -> dict[str, Any]:
    """Encode a synthetic MKV, convert via the app API, and probe the output."""
    from .converter import (
        converter_convert, converter_convert_mkv_to_mp4, converter_find_tools,
        converter_h264_arguments, converter_verify_tools,
    )
    from .models import ConversionOptions, GroupingMode, NamingMode, OutputLayout, VideoFormat
    from .scanner import scanner_scan

    ffmpeg, ffprobe = converter_find_tools()
    tools_report = converter_verify_tools(ffmpeg, ffprobe)
    with tempfile.TemporaryDirectory(prefix='mediatovideo-smoke-') as temporary:
        source = Path(temporary) / 'generated.mkv'
        output = Path(temporary) / 'converted.mp4'
        _self_test_run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=blue:s=160x120:r=10', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100', '-t', '0.5', *converter_h264_arguments(), '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(source)])
        converter_convert_mkv_to_mp4(source, output)
        probe = json.loads(_self_test_run([ffprobe, '-v', 'error', '-show_streams', '-of', 'json', str(output)]))
        codecs = {stream['codec_name'] for stream in probe['streams']}
        if not {'h264', 'aac'}.issubset(codecs) or output.stat().st_size == 0:
            raise RuntimeError('Generated MP4 is missing H.264 video or AAC audio.')
        clips = Path(temporary) / 'camera' / '2026' / '10' / '05'
        clips.mkdir(parents=True)
        for name in ('001.media', '002.media'):
            (clips / name).write_bytes(source.read_bytes())
        scan = scanner_scan(Path(temporary) / 'camera', GroupingMode.DAY)
        summary = converter_convert(scan.groups, ConversionOptions(output_root=Path(temporary) / 'joined', output_layout=OutputLayout.MIRROR_DATES, video_format=VideoFormat.MKV_COPY, naming_mode=NamingMode.MONTH_DAY))
        if summary.failed_groups or len(summary.completed) != 1:
            raise RuntimeError(f'Generated folder conversion failed: {summary.failed_groups}')
        joined = json.loads(_self_test_run([ffprobe, '-v', 'error', '-show_format', '-of', 'json', str(summary.completed[0])]))
        duration = float(joined['format']['duration'])
        if duration < 0.9:
            raise RuntimeError('Folder output did not contain both generated clips.')
        return {'ffmpeg': ffmpeg, 'ffprobe': ffprobe, 'codecs': sorted(codecs), 'output_bytes': output.stat().st_size, 'folder_duration': duration, 'tools': tools_report}


def self_test_main(report_path: Path | None = None) -> int:
    """Write a machine-readable result; callers impose an overall GUI deadline."""
    from . import __version__
    from .runtime import runtime_check
    from .diagnostics import diagnostics_start, diagnostics_info, diagnostics_log_path, diagnostics_exception

    report: dict[str, Any] = {'version': __version__, 'python': sys.version, 'frozen': bool(getattr(sys, 'frozen', False)), 'path': os.environ.get('PATH', ''), 'ok': False}
    diagnostics_start()
    session_marker = uuid.uuid4().hex
    diagnostics_info('Application startup', version=__version__, mode='self-test',
                     self_test_id=session_marker)
    try:
        runtime_report = runtime_check()
        diagnostics_info('Runtime compatibility check passed', **runtime_report)
        report['gui'] = _self_test_gui()
        report['video'] = _self_test_video()
        video_tools = report['video']['tools']['tools']
        diagnostics_info('Video tools verified',
                         ffmpeg_version=video_tools['ffmpeg']['version'],
                         ffprobe_version=video_tools['ffprobe']['version'])
        diagnostics_info('Generated video self-test passed', **report['video'])
        log_path = diagnostics_log_path()
        if log_path is None:
            raise RuntimeError('The diagnostic log could not be created during the self-test.')
        saved_log = log_path.read_text(encoding='utf-8')
        # Restrict checks to this test's marker so an earlier successful launch
        # cannot mask missing readiness or version records in the current run.
        marker_index = saved_log.find(session_marker)
        if marker_index < 0:
            raise RuntimeError('The diagnostic log is missing this self-test session.')
        saved_log = saved_log[saved_log.rfind('\n', 0, marker_index) + 1:]
        for marker in ('Application startup', 'Application window initialized',
                       __version__, str(runtime_report['python_version']),
                       str(report['gui']['tk'])):
            if marker not in saved_log:
                raise RuntimeError(f'The diagnostic log is missing {marker!r}.')
        report['diagnostics'] = {'log_path': str(log_path), 'startup_logged': True,
                                 'gui_ready_logged': True, 'runtime_versions_logged': True}
        report['ok'] = True
    except Exception as error:
        diagnostics_exception('Application self-test failed', error)
        report['error'] = f'{type(error).__name__}: {error}'
    result = json.dumps(report, indent=2)
    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(result + '\n', encoding='utf-8')
    if sys.stdout:
        print(result)
    return 0 if report['ok'] else 1
