"""Tk file editor, export queue and guided setup.

All media decisions live in direct.py. Workers post immutable results to the
main loop. A single coalescing preview worker skips obsolete seek requests.
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

from . import __version__, direct
from .converter import ConversionCancelled
from .distribution import distribution_store_managed

_BG, _PANEL, _FIELD, _LINE = "#10151e", "#171f2c", "#232f41", "#344359"
_TEXT, _MUTED, _BLUE, _GOLD = "#f3f6fc", "#a9bad0", "#70b7ff", "#f5c766"
_INK, _ACCENT, _OK, _ERROR = "#09111d", "#205eab", "#62dcbc", "#ffa49a"
_FONT = "Helvetica Neue" if sys.platform == "darwin" else ("Segoe UI" if os.name == "nt" else "DejaVu Sans")


def _font(size: int = 13, bold: bool = False) -> tuple:
    return (_FONT, -size, "bold" if bold else "normal")


def _label(parent, text="", *, size=13, bold=False, color=_TEXT, **kw):
    """Match the parent fill so text stays legible across native themes."""
    return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color, font=_font(size, bold),
                    anchor=kw.pop("anchor", "w"), borderwidth=0, **kw)


def _button(parent, text, action, style="TButton", **kw):
    return ttk.Button(parent, text=text, command=action, style=style, takefocus=True, **kw)


def _section(parent, text):
    label = _label(parent, text, size=11, bold=True, color=_MUTED)
    label.pack(fill="x", pady=(9, 4))
    return label


def _style(root) -> None:
    """Use a recolourable Tk theme so the camera and file workspaces match."""
    s = ttk.Style(root)
    s.theme_use("clam")
    root.configure(bg=_BG)
    root.option_add("*TCombobox*Listbox.background", _PANEL)
    root.option_add("*TCombobox*Listbox.foreground", _TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", _ACCENT)
    root.option_add("*TCombobox*Listbox.font", _font())
    s.configure(".", background=_BG, foreground=_TEXT, font=_font(), bordercolor=_LINE,
                lightcolor=_LINE, darkcolor=_LINE, troughcolor=_FIELD, focuscolor=_BLUE,
                fieldbackground=_FIELD, selectbackground=_ACCENT, selectforeground=_TEXT)
    s.configure("TLabel", padding=1)
    s.configure("TLabelframe.Label", foreground=_BLUE, font=_font(12, True))
    s.configure("TButton", anchor="center", padding=(11, 8), font=_font(13, True), relief="flat",
                background=_FIELD, foreground=_TEXT, borderwidth=0)
    for name, normal, hover, pressed, fg in (
        ("TButton", _FIELD, _LINE, _ACCENT, _TEXT),
        ("Blue.TButton", "#236ac6", "#317ddc", "#18478d", "white"),
        ("Gold.TButton", _GOLD, "#ffdb8e", "#dba849", _INK),
        ("Nav.TButton", _PANEL, _FIELD, _ACCENT, _TEXT),
        ("Selected.TButton", "#203b5e", "#274970", _ACCENT, _BLUE),
    ):
        s.configure(name, background=normal, foreground=fg)
        s.map(name, background=[("disabled", _FIELD), ("pressed", pressed), ("active", hover)],
              foreground=[("disabled", "#8699af"), ("!disabled", fg)],
              bordercolor=[("focus", _BLUE)])
    for name in ("TEntry", "TCombobox"):
        s.configure(name, padding=6, insertcolor=_TEXT, arrowcolor=_BLUE, font=_font())
        s.map(name, fieldbackground=[("disabled", _PANEL), ("readonly", _FIELD), ("!disabled", _FIELD)],
              foreground=[("disabled", _MUTED), ("!disabled", _TEXT)],
              background=[("active", _LINE), ("!disabled", _FIELD)],
              bordercolor=[("focus", _BLUE), ("!focus", _LINE)])
    s.configure("TCheckbutton", background=_PANEL, font=_font(), indicatorbackground=_FIELD)
    s.map("TCheckbutton", background=[("active", _PANEL)], foreground=[("disabled", _MUTED)],
          indicatorbackground=[("selected", _BLUE)])
    s.configure("Treeview", background=_PANEL, fieldbackground=_PANEL,
                foreground=_TEXT, rowheight=30, borderwidth=0)
    s.map("Treeview", background=[("selected", _ACCENT)], foreground=[("selected", "white")])
    s.configure("Treeview.Heading", background=_FIELD, foreground=_TEXT)
    s.configure("Horizontal.TProgressbar", background=_BLUE, troughcolor=_FIELD,
                borderwidth=0, lightcolor=_BLUE, darkcolor=_BLUE, thickness=6)
    s.configure("Vertical.TScrollbar", background=_LINE, arrowcolor=_MUTED, arrowsize=11)


@dataclass
class _Item:
    """Keep individual cuts with their source even when the queue is reordered."""
    media: direct.Media
    start: str = ""
    end: str = ""
    position: float = 0
    name: str = ""
    status: str = ""
    result: Path | None = None


class StudioPanel:
    """Single desktop shell for file conversion and the camera-folder workspace."""

    def __init__(self, root, *, output, tools_folder, camera_busy, remux, open_folder, log, privacy):
        _style(root)
        self.root, self.output, self.tools_folder = root, output, tools_folder
        self.camera_busy, self.remux, self.open_folder = camera_busy, remux, open_folder
        self.open_log, self.privacy = log, privacy
        self.items: list[_Item] = []
        self.current: _Item | None = None
        self.tools: direct.Tools | None = None
        self.messages = queue.SimpleQueue()
        self.cancel = threading.Event()
        self.busy = ""
        self.closed = False
        self.page = "files"
        self.left_open = self.right_open = True
        self.preview_key = 0
        self.preview_pending = self.preview_timer = self.preview_photo = None
        self.preview_active = False
        self.drag = ""
        self.wizard = None
        self.status = tk.StringVar(value="Checking media tools…")
        self.health = tk.StringVar(value="Checking tools…")
        self.access = tk.StringVar(value="Choose a destination to check write access.")
        self.start, self.end = tk.StringVar(), tk.StringVar()
        self.filename, self.destination = tk.StringVar(), tk.StringVar(value="No folder selected")
        self.kind = tk.StringVar(value="Video")
        self.format = tk.StringVar()
        qualities, sizes, default_quality, default_size = direct.direct_choices()
        self.quality = tk.StringVar(value=default_quality)
        self.size = tk.StringVar(value=default_size)
        self.mute = tk.BooleanVar()
        self._topbar()
        self.body = tk.Frame(root, bg=_BG)
        self.body.pack(fill="both", expand=True)
        self.body.rowconfigure(0, weight=1)
        self.body.columnconfigure(1, weight=1)
        self.camera_host = tk.Frame(self.body, bg=_BG)
        self.left = tk.Frame(self.body, bg=_PANEL, width=220)
        self.left.grid(row=0, column=0, sticky="ns", padx=(0, 1))
        self.left.pack_propagate(False)
        self.middle = tk.Frame(self.body, bg=_BG, padx=18, pady=12)
        self.middle.grid(row=0, column=1, sticky="nsew")
        self.right = tk.Frame(self.body, bg=_PANEL, width=268)
        self.right.grid(row=0, column=2, sticky="ns", padx=(1, 0))
        self.right.pack_propagate(False)
        self._navigation()
        self._editor()
        self._settings(qualities, sizes)
        self._footer()
        self.output.trace_add("write", lambda *_: self._destination_changed())
        self.tools_folder.trace_add("write", lambda *_: self._check_tools())
        for variable in (self.start, self.end):
            variable.trace_add("write", lambda *_: self._draw_range())
        self._bindings()
        self._empty()
        self._check_tools()
        self.poll_id = root.after(40, self._poll)

    def _topbar(self):
        bar = tk.Frame(self.root, bg=_PANEL, padx=15, pady=12)
        bar.pack(fill="x")
        mark = tk.Canvas(bar, width=36, height=34, bg=_PANEL, highlightthickness=0)
        mark.pack(side="left", padx=(0, 7))
        mark.create_polygon(3, 4, 15, 4, 33, 17, 15, 30, 3, 30, 21, 17, fill=_BLUE)
        mark.create_polygon(4, 10, 14, 17, 4, 24, fill=_GOLD)
        _label(bar, "Mediatovideo", size=19, bold=True).pack(side="left")
        _label(bar, f"v{__version__}", size=11, color=_MUTED).pack(side="left", padx=(7, 20))
        self.files_tab = _button(bar, "Convert & trim", lambda: self.studio_switch("files"), "Selected.TButton")
        self.files_tab.pack(side="left")
        self.camera_tab = _button(bar, "Camera folders", lambda: self.studio_switch("camera"), "Nav.TButton")
        self.camera_tab.pack(side="left", padx=4)
        self.setup_button = _button(bar, "Setup & help", self.studio_setup)
        self.setup_button.pack(side="right")
        self.options_button = _button(bar, "Hide settings", lambda: self._toggle("right"), "Nav.TButton")
        self.options_button.pack(side="right", padx=4)
        self.queue_button = _button(bar, "Hide files", lambda: self._toggle("left"), "Nav.TButton")
        self.queue_button.pack(side="right")
        tk.Frame(self.root, bg=_LINE, height=1).pack(fill="x")

    def _navigation(self):
        box = tk.Frame(self.left, bg=_PANEL, padx=14, pady=12)
        box.pack(fill="both", expand=True)
        self.add_button = _button(box, "+   Add files", self._choose_files, "Blue.TButton")
        self.add_button.pack(fill="x", pady=(2, 8))
        self.file_count = _section(box, "FILES   /   0")
        _button(box, "Privacy policy", self.privacy, "Nav.TButton").pack(side="bottom", fill="x")
        self.remux_button = _button(box, "Quick MKV → MP4", self.remux)
        self.remux_button.pack(side="bottom", fill="x", pady=(10, 3))
        tk.Frame(box, bg=_LINE, height=1).pack(side="bottom", fill="x", pady=(12, 0))
        row = tk.Frame(box, bg=_PANEL)
        row.pack(side="bottom", fill="x")
        self.remove_button = _button(row, "Remove", lambda: self._remove(False))
        self.remove_button.pack(side="left", fill="x", expand=True)
        self.clear_button = _button(row, "Clear", lambda: self._remove(True), "Nav.TButton")
        self.clear_button.pack(side="right", padx=(4, 0))
        self.list = tk.Listbox(box, font=_font(), bg=_PANEL, fg=_TEXT, relief="flat",
                               borderwidth=0, highlightthickness=0, selectbackground="#244b78",
                               selectforeground="white", activestyle="none", exportselection=False)
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y", pady=(0, 12))
        self.list.pack(fill="both", expand=True, pady=(0, 12))
        self.list.bind("<<ListboxSelect>>", self._selection)
        self.list.bind("<Delete>", lambda _: self._remove(False))

    def _editor(self):
        self.title = _label(self.middle, "Convert & trim", size=19, bold=True)
        self.title.pack(fill="x")
        self.info = _label(self.middle, color=_MUTED, size=12)
        self.info.pack(fill="x", pady=(4, 12))
        self.preview = tk.Canvas(self.middle, bg="#080d15", highlightthickness=1,
                                 highlightbackground=_LINE, width=200, height=100)
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", lambda _: self._schedule_preview(160))
        self.welcome = tk.Frame(self.preview, bg="#080d15")
        icon = tk.Canvas(self.welcome, width=104, height=78, bg="#080d15", highlightthickness=0)
        icon.pack()
        icon.create_rectangle(32, 10, 97, 54, fill="#152c46", outline="#376089", width=2)
        icon.create_rectangle(10, 20, 82, 68, fill="#193655", outline=_BLUE, width=2)
        icon.create_polygon(40, 32, 40, 56, 59, 44, fill=_GOLD)
        _label(self.welcome, "Start with a file", size=23, bold=True).pack(pady=(9, 6))
        _label(self.welcome, "Trim a clip, change format or extract audio.", color=_MUTED).pack()
        self.prompt_button = _button(self.welcome, "Choose media…", self._choose_files, "Blue.TButton")
        self.prompt_button.pack(pady=(19, 7))
        _button(self.welcome, "Guide me through setup", self.studio_setup, "Nav.TButton").pack()
        timeline_head = tk.Frame(self.middle, bg=_BG)
        timeline_head.pack(fill="x", pady=(13, 2))
        _label(timeline_head, "TRIM", size=11, color=_MUTED, bold=True).pack(side="left")
        self.length_label = _label(timeline_head, color=_GOLD, size=12, bold=True)
        self.length_label.pack(side="right")
        self.timeline = tk.Canvas(self.middle, height=54, width=200, bg=_BG, highlightthickness=0)
        self.timeline.pack(fill="x")
        self.timeline.bind("<Configure>", lambda _: self._draw_range())
        self.timeline.bind("<ButtonPress-1>", self._press)
        self.timeline.bind("<B1-Motion>", self._seek)
        self.timeline.bind("<ButtonRelease-1>", lambda _: setattr(self, "drag", ""))
        row = tk.Frame(self.middle, bg=_BG)
        row.pack(fill="x", pady=(0, 3))
        self.range_fields = []
        for column, label, variable, which in ((0, "Start", self.start, "in"), (1, "End", self.end, "out")):
            row.columnconfigure(column, weight=1)
            group = tk.Frame(row, bg=_BG)
            group.grid(row=0, column=column, sticky="ew", padx=(0, 8))
            _label(group, label, size=12, color=_MUTED).pack(anchor="w", pady=(0, 3))
            field = ttk.Entry(group, textvariable=variable, width=11, font=_font(13))
            field.pack(fill="x")
            field.bind("<Return>", lambda _, edge=which: self._jump(edge))
            field.bind("<FocusOut>", lambda _, edge=which: self._jump(edge))
            self.range_fields.append(field)
        self.reset_button = _button(row, "Reset", self._reset)
        self.reset_button.grid(row=0, column=2, sticky="s")
        row = tk.Frame(self.middle, bg=_BG)
        row.pack(fill="x", pady=(7, 2))
        self.mark_in = _button(row, "Set start  [I]", lambda: self._mark("in"))
        self.mark_in.pack(side="left")
        self.mark_out = _button(row, "Set end  [O]", lambda: self._mark("out"))
        self.mark_out.pack(side="right")
        self.position = _label(row, "00:00:00.000", color=_BLUE, size=13, bold=True, anchor="center")
        self.position.pack(fill="x", expand=True, padx=3, pady=8)

    def _settings(self, qualities, sizes):
        box = tk.Frame(self.right, bg=_PANEL, padx=17, pady=13)
        box.pack(fill="both", expand=True)
        _label(box, "Export settings", size=17, bold=True).pack(fill="x")
        self.combos = []
        for title, var, values in (
            ("EXPORT TYPE", self.kind, ("Video", "Audio", "Animation", "Frame")),
            ("FORMAT", self.format, ()), ("MAXIMUM SIZE", self.size, sizes),
            ("QUALITY", self.quality, qualities),
        ):
            _section(box, title)
            widget = ttk.Combobox(box, textvariable=var, values=values, state="readonly",
                                  font=_font(), width=16, height=14)
            widget.pack(fill="x")
            widget.bind("<<ComboboxSelected>>", lambda _: self._refresh_formats())
            self.combos.append(widget)
        self.mute_button = ttk.Checkbutton(box, text="Remove audio", variable=self.mute)
        self.mute_button.pack(fill="x", pady=(8, 0))
        _section(box, "FILE NAME")
        self.name_entry = ttk.Entry(box, textvariable=self.filename, font=_font())
        self.name_entry.pack(fill="x")
        self.hint = _label(box, color=_MUTED, size=11, wraplength=225, justify="left")
        self.hint.pack(fill="x", pady=(6, 0))
        _section(box, "SAVE TO")
        self.dest_label = _label(box, textvariable=self.destination, color=_BLUE, size=12,
                                 wraplength=228, justify="left")
        self.dest_label.pack(fill="x", pady=(0, 7))
        self.folder_button = _button(box, "Choose folder…", self._choose_folder)
        self.folder_button.pack(fill="x")

    def _footer(self):
        self.footer = tk.Frame(self.root, bg=_PANEL, padx=15, pady=12)
        self.footer.pack(side="bottom", fill="x", before=self.body)
        self.export_all = _button(self.footer, "Export all", lambda: self._export(True), "Blue.TButton")
        self.export_all.pack(side="right")
        self.export_one = _button(self.footer, "Export file", lambda: self._export(False), "Gold.TButton")
        self.export_one.pack(side="right", padx=7)
        self.stop_button = _button(self.footer, "Cancel", self.studio_cancel)
        self.stop_button.pack(side="right")
        self.reveal = _button(self.footer, "Open folder", self.open_folder, "Nav.TButton")
        self.reveal.pack(side="right", padx=(0, 8))
        left = tk.Frame(self.footer, bg=_PANEL)
        left.pack(side="left", fill="both", expand=True, padx=(0, 12))
        _label(left, textvariable=self.status, size=12).pack(fill="x", pady=(0, 6))
        self.progress = ttk.Progressbar(left, maximum=100, mode="determinate")
        self.progress.pack(fill="x")

    def _bindings(self):
        def key(event):
            if (self.page != "files" or self.busy or not self.current or self.wizard
                    or event.widget.winfo_class() in {"Entry", "TEntry", "TCombobox", "Text"}
                    or event.state & (0x4 | 0x8 | 0x10)):
                return
            if event.keysym.lower() in ("i", "o"):
                self._mark("in" if event.keysym.lower() == "i" else "out")
            elif event.keysym in ("Left", "Right"):
                step = 1.0 if event.state & 1 else .1
                self._set_position(self.current.position + (step if event.keysym == "Right" else -step))

        self.root.bind("<KeyPress>", key, add="+")
        mod = "Command" if sys.platform == "darwin" else "Control"
        self.root.bind(f"<{mod}-o>", lambda _: self._choose_files() if self.page == "files" else None)
        self.root.bind(f"<{mod}-e>", lambda _: self._export(False) if self.page == "files" else None)

    def _toggle(self, side):
        if self.page != "files":
            return
        if side == "left":
            self.left_open = not self.left_open
        else:
            self.right_open = not self.right_open
        self._arrange()

    def _arrange(self):
        for frame, show, button, label in ((self.left, self.left_open, self.queue_button, "files"),
                                           (self.right, self.right_open, self.options_button, "settings")):
            frame.grid() if show else frame.grid_remove()
            button.configure(text=("Hide " if show else "Show ") + label)

    def studio_switch(self, page: str) -> None:
        """Switch tools without allowing two conversions to compete for one destination."""
        if self.page == page or self.busy or self.camera_busy():
            return
        self.page = page
        camera = page == "camera"
        self.files_tab.configure(style="Nav.TButton" if camera else "Selected.TButton")
        self.camera_tab.configure(style="Selected.TButton" if camera else "Nav.TButton")
        self._state(self.queue_button, not camera)
        self._state(self.options_button, not camera)
        if camera:
            self.preview_key += 1
            for frame in (self.left, self.middle, self.right):
                frame.grid_remove()
            self.footer.pack_forget()
            self.camera_host.grid(row=0, column=0, columnspan=3, sticky="nsew")
        else:
            self.camera_host.grid_remove()
            self.middle.grid()
            self._arrange()
            self.footer.pack(side="bottom", fill="x", before=self.body)
            self._schedule_preview()

    @staticmethod
    def _state(widget, enabled: bool, *, readonly=False):
        widget.configure(state=("readonly" if readonly else "normal") if enabled else "disabled")

    def _controls(self):
        idle = not self.busy
        selected = bool(self.current) and idle
        for widget in (self.add_button, self.prompt_button):
            self._state(widget, bool(self.tools) and idle)
        for widget in (self.remove_button, self.clear_button, self.name_entry):
            self._state(widget, selected)
        self._state(self.export_one, selected and bool(self.tools))
        for widget in (self.camera_tab, self.remux_button, self.folder_button, self.setup_button):
            self._state(widget, idle)
        self._state(self.stop_button, bool(self.busy) and not self.cancel.is_set())
        self._state(self.reveal, bool(self.output.get()))
        self._state(self.export_all, selected and bool(self.tools) and len(self.items) > 1)
        self._state(self.list, idle)
        self._refresh_formats()

    def _refresh_formats(self):
        profiles = self.tools.profiles if self.tools else ()
        kinds = list(dict.fromkeys(p.kind for p in profiles))
        if self.current:
            media = self.current.media
            kinds = [kind for kind in kinds if (media.audio is not None if kind == "Audio"
                                                else media.video is not None)]
        self.combos[0].configure(values=kinds)
        if kinds and self.kind.get() not in kinds:
            self.kind.set(kinds[0])
        labels = [p.label for p in profiles if p.kind == self.kind.get()]
        self.combos[1].configure(values=labels)
        if self.format.get() not in labels:
            self.format.set(labels[0] if labels else "")
        profile = self._profile()
        idle = bool(self.tools) and not self.busy
        video, frame = self.kind.get() == "Video", self.kind.get() == "Frame"
        adds_audio = video and (not self.current or self.current.media.audio is not None)
        lossy = bool(profile and (profile.video in {"mpeg4", "mpeg2video", "wmv2", "mjpeg",
                                                    "libx264", "libx265", "libvpx-vp9",
                                                    "hevc_videotoolbox", "h264_videotoolbox"}
                                  or profile.audio in {"aac", "libmp3lame", "libopus", "libvorbis",
                                                       "wmav2", "mp2", "ac3"}))
        for widget, enabled in zip(self.combos, (bool(kinds), bool(labels), self.kind.get() != "Audio", lossy)):
            self._state(widget, idle and enabled, readonly=True)
        self._state(self.mute_button, idle and adds_audio)
        for widget in (self.reset_button, self.mark_in, self.range_fields[0]):
            self._state(widget, idle and bool(self.current))
        for widget in (self.mark_out, self.range_fields[1]):
            self._state(widget, idle and bool(self.current) and not frame)
        note = "Existing files are kept. Copies get a number."
        if frame:
            note = "Saves one picture at Start. Use I to mark the current frame."
        elif self.kind.get() == "Animation":
            note = "Silent loop at 12 fps. Original uses a 480p limit."
        elif profile and profile.key in ("prores", "ffv1"):
            note = "Large files. Check free space before exporting."
        self.hint.configure(text=note)
        self._draw_range()

    def _profile(self):
        return next((p for p in self.tools.profiles if p.label == self.format.get()), None) if self.tools else None

    def _destination_changed(self):
        folder = self.output.get()
        self.destination.set(("…" + folder[-36:]) if len(folder) > 37 else folder or "No folder selected")
        self.access.set("Check access to this folder before exporting.")
        self._state(self.reveal, bool(folder))

    def _choose_folder(self):
        if self.busy:
            return False
        value = filedialog.askdirectory(parent=self.wizard or self.root, title="Choose an export folder",
                                        mustexist=True)
        if not value:
            return False
        self.output.set(value)
        return self._check_folder()

    def _check_folder(self):
        if not self.output.get().strip():
            self.access.set("Choose an export folder first.")
            return False
        try:
            folder = Path(self.output.get()).expanduser()
            direct.direct_check_folder(folder)
        except (OSError, ValueError) as error:
            self.access.set(str(error))
            self.status.set("Folder unavailable. Choose a different location.")
            if not self.wizard:
                messagebox.showwarning("Check folder access", str(error), parent=self.root)
            return False
        self.access.set(f"Write access verified\n{folder}")
        self.status.set("Destination ready. Your originals stay in place.")
        return True

    def _check_tools(self):
        self.tools = None
        self.health.set("Checking FFmpeg and FFprobe…")
        self.status.set(self.health.get())
        self._controls()
        folder = self.tools_folder.get()
        self.check_id = getattr(self, "check_id", 0) + 1
        check_id = self.check_id

        def check():
            try:
                value = direct.direct_tools(Path(folder) if folder else None)
            except Exception as error:
                value = error
            self.messages.put(("tools", check_id, value))
        threading.Thread(target=check, daemon=True, name="Media tools check").start()

    def _choose_files(self):
        if self.busy or not self.tools or self.wizard:
            return
        files = filedialog.askopenfilenames(
            parent=self.root, title="Open video or audio files",
            filetypes=[("All files", "*"),
                       ("Video", "*.mp4 *.mov *.mkv *.m4v *.avi *.webm *.mpg *.mpeg *.ts *.mts *.m2ts *.flv *.wmv *.3gp *.mxf *.media *.gif"),
                       ("Audio", "*.m4a *.mp3 *.aac *.flac *.wav *.ogg *.opus *.aif *.aiff *.wma *.ac3 *.caf")])
        self.studio_add(tuple(Path(p) for p in files))

    def studio_add(self, paths: tuple[Path, ...]) -> None:
        """Probe the selected files away from Tk. Preserve all previously loaded items."""
        if not paths or self.busy or not self.tools:
            return
        existing = {item.media.path for item in self.items}
        paths = tuple(dict.fromkeys(p.absolute() for p in paths if p.absolute() not in existing))
        if not paths:
            self.status.set("These files are already in the queue.")
            return
        self._begin("opening", "Reading media…")
        tools = self.tools

        def load():
            errors = []
            for index, path in enumerate(paths):
                if self.cancel.is_set():
                    break
                try:
                    self.messages.put(("loaded", direct.direct_probe(tools, path)))
                except Exception as error:
                    errors.append(str(error))
                self.messages.put(("progress", (index + 1) / len(paths), f"Opening {index + 1} of {len(paths)}"))
            self.messages.put(("done", errors, None))
        threading.Thread(target=load, daemon=True, name="Read media").start()

    def _remember(self):
        if self.current:
            self.current.start, self.current.end = self.start.get(), self.end.get()
            self.current.name = self.filename.get()

    def _selection(self, _event=None):
        choice = self.list.curselection()
        if choice and not self.busy and self.items[choice[0]] is not self.current:
            self._select(choice[0])

    def _select(self, index):
        self._remember()
        self.current = item = self.items[index]
        self.start.set(item.start)
        self.end.set(item.end)
        self.filename.set(item.name)
        title = item.media.path.name
        self.title.configure(text=title if len(title) < 50 else title[:31] + "…" + title[-14:])
        self.info.configure(text=item.media.direct_summary())
        self.welcome.place_forget()
        self.list.selection_clear(0, "end")
        self.list.selection_set(index)
        self.list.see(index)
        self.status.set(f"Saved {item.result.name}" if item.result else "Drag the gold handles or type start and end times.")
        self.preview.delete("all")
        self._controls()
        self._set_position(item.position)

    def _update_list(self):
        self.list.delete(0, "end")
        for item in self.items:
            name = item.media.path.name
            if len(name) > 23:
                name = name[:13] + "…" + name[-8:]
            self.list.insert("end", f" {item.status or '•'}  {name}")
        self.file_count.configure(text=f"FILES   /   {len(self.items)}")
        if self.current and self.current in self.items:
            index = self.items.index(self.current)
            self.list.selection_set(index)
            self.list.see(index)

    def _remove(self, all_files):
        if self.busy or not self.current:
            return
        index = self.items.index(self.current)
        if all_files:
            self.items.clear()
        else:
            self.items.pop(index)
        self.current = None
        self._update_list()
        if self.items:
            self._select(min(index, len(self.items) - 1))
        else:
            self._empty()
            self.status.set("Queue cleared. Files on disk are unchanged.")
        self._controls()

    def _empty(self):
        self.preview_key += 1
        self.current = self.preview_photo = None
        for var in (self.start, self.end, self.filename):
            var.set("")
        self.title.configure(text="Convert & trim")
        self.info.configure(text="One file or a whole batch   ·   Processed on this device")
        self.preview.delete("all")
        self.welcome.place(relx=.5, rely=.5, anchor="center")
        self.position.configure(text="00:00:00.000")
        self.progress.configure(value=0)
        self._draw_range()

    def _draw_range(self):
        canvas = self.timeline
        canvas.delete("all")
        width = max(20, canvas.winfo_width() - 24)
        media = self.current.media if self.current else None
        duration = media.duration if media else 0
        self.length_label.configure(text="Full file" if media else "Add a file to begin", fg=_MUTED)
        canvas.create_rectangle(12, 15, width + 12, 34, fill=_FIELD, outline="")
        if not media:
            return
        try:
            frame = self.kind.get() == "Frame"
            start, end = direct.direct_range(media, self.start.get(), "" if frame else self.end.get())
            length = (end or duration) - start
            text = "Frame at " + direct.direct_time(start) if frame else (
                direct.direct_time(length) + " selected" if length > 0 else "To end of file")
            self.length_label.configure(text=text, fg=_GOLD)
        except ValueError:
            self.length_label.configure(text="Check start and end times", fg=_ERROR)
            start, end = 0, None
        if not duration:
            return
        left = 12 + width * start / duration
        right = 12 + width * (end or duration) / duration
        if not frame:
            canvas.create_rectangle(left, 15, right, 34, fill="#224b76", outline=_GOLD, width=1)
        for i in range(1, 40):
            x = 12 + width * i / 40
            canvas.create_line(x, 17, x, 23 if i % 5 else 29, fill="#54759b")
        for x in ([left] if frame else [left, right]):
            canvas.create_rectangle(x-5, 10, x+5, 39, fill=_GOLD, outline="")
            canvas.create_line(x, 18, x, 31, fill=_INK, width=2)
        x = 12 + self.current.position / duration * width
        canvas.create_line(x, 7, x, 41, fill=_TEXT, width=2)
        canvas.create_polygon(x-5, 4, x+5, 4, x, 12, fill=_TEXT)
        canvas.create_text(12, 47, text="0:00", anchor="w", font=_font(10), fill=_MUTED)
        canvas.create_text(12 + width, 47, text=direct.direct_time(duration), anchor="e",
                           font=_font(10), fill=_MUTED)

    def _press(self, event):
        if self.busy or not self.current or not self.current.media.duration:
            return
        self.timeline.focus_set()
        self.drag = "cursor"
        duration = self.current.media.duration
        try:
            start, end = direct.direct_range(self.current.media, self.start.get(), self.end.get())
        except ValueError:
            start, end = 0, None
        width = max(1, self.timeline.winfo_width() - 24)
        for name, t in (("in", start), ("out", end or duration)):
            if name == "out" and self.kind.get() == "Frame":
                continue
            if abs(event.x - 12 - t / duration * width) <= 9:
                self.drag = name
                break
        self._seek(event)

    def _seek(self, event):
        if not self.current or self.busy or not self.drag:
            return
        duration = self.current.media.duration
        t = min(duration, max(0, (event.x - 12) * duration / max(1, self.timeline.winfo_width() - 24)))
        try:
            if self.drag == "in":
                limit = (direct.direct_seconds(self.end.get()) if self.end.get()
                         and self.kind.get() != "Frame" else duration)
                t = max(0, min(limit - .001, t))
                self.start.set(direct.direct_time(t))
            elif self.drag == "out":
                limit = direct.direct_seconds(self.start.get()) if self.start.get() else 0
                t = min(duration, max(limit + .001, t))
                self.end.set(direct.direct_time(t))
        except ValueError:
            self.status.set("Correct the time fields or use Reset.")
            return
        self._set_position(t)

    def _set_position(self, t):
        item = self.current
        if not item:
            return
        item.position = max(0, min(t, item.media.duration or t))
        self.position.configure(text=direct.direct_time(item.position))
        self._draw_range()
        self._schedule_preview()

    def _jump(self, edge):
        if self.busy or not self.current:
            return
        try:
            left, right = direct.direct_range(self.current.media, self.start.get(),
                                              "" if self.kind.get() == "Frame" else self.end.get())
        except ValueError:
            return
        self._set_position(left if edge == "in" else (right or self.current.media.duration))

    def _mark(self, edge):
        if self.current and not self.busy and not (edge == "out" and self.kind.get() == "Frame"):
            (self.start if edge == "in" else self.end).set(direct.direct_time(self.current.position))

    def _reset(self):
        self.start.set("")
        self.end.set("")
        if self.current and self.current.media.duration:
            self.end.set(direct.direct_time(self.current.media.duration))
        self.start.set(direct.direct_time(0))
        self._set_position(0)

    def _schedule_preview(self, delay=75):
        if self.preview_timer:
            self.root.after_cancel(self.preview_timer)
            self.preview_timer = None
        self.preview_key += 1
        self.preview_pending = None
        if not self.current or self.page != "files" or self.closed or self.busy or not self.tools:
            return
        self.preview_timer = self.root.after(delay, self._request_preview)

    def _request_preview(self):
        self.preview_timer = None
        if not self.current or self.page != "files" or self.busy or self.closed:
            return
        w, h = self.preview.winfo_width()-6, self.preview.winfo_height()-6
        if self.current.media.video is None:
            self.preview.delete("all")
            self.preview.create_text(w/2, h/2, text="Audio   ·   " + self.current.media.audio_codec.upper(),
                                     fill=_BLUE, font=_font(22, True))
            return
        self.preview_pending = (self.preview_key, self.tools, self.current.media, self.current.position, w, h)
        self._start_preview()

    def _start_preview(self):
        if self.preview_active or self.preview_pending is None or self.closed or self.busy:
            return
        key, tools, media, position, w, h = self.preview_pending
        self.preview_pending = None
        self.preview_active = True

        def render():
            try:
                data = direct.direct_preview(tools, media, position, w, h)
            except Exception as error:
                data = error
            self.messages.put(("preview", key, data))
        threading.Thread(target=render, daemon=True, name="Clip preview").start()

    def _show_preview(self, key, data):
        self.preview_active = False
        if key == self.preview_key and self.current and not self.closed:
            self.preview.delete("all")
            x, y = self.preview.winfo_width() // 2, self.preview.winfo_height() // 2
            if isinstance(data, Exception):
                self.preview.create_text(x, y, text="No preview here. Try an earlier frame.",
                                         font=_font(13), fill=_MUTED)
            else:
                self.preview_photo = tk.PhotoImage(data=data, format="PPM")
                self.preview.create_image(x, y, image=self.preview_photo)
        self._start_preview()

    def _begin(self, operation, description):
        self.cancel.clear()
        self.busy = operation
        self.status.set(description)
        self.progress.configure(value=0)
        self._schedule_preview()
        self._controls()

    def _export(self, batch):
        if self.busy or not self.current or not self.tools or self.wizard:
            return
        self._remember()
        profile = self._profile()
        if not profile:
            self.status.set("Choose an export format in settings.")
            return
        if not self.output.get().strip() and not self._choose_folder():
            return
        folder = Path(self.output.get()).expanduser()
        jobs = []
        selected = self.items if batch else [self.current]
        try:
            for item in selected:
                job = direct.direct_plan(
                    self.tools, item.media, folder, profile.key,
                    start=item.start, end=item.end, size=self.size.get(), quality=self.quality.get(),
                    mute=self.mute.get(), name="" if item.name == item.media.path.stem else item.name,
                    reserved=tuple(j.target for _, j in jobs))
                jobs.append((item, job))
        except (OSError, ValueError) as error:
            self.status.set("Check the export settings for " + item.media.path.name)
            messagebox.showwarning("Check export", f"{item.media.path.name}\n\n{error}", parent=self.root)
            return
        self._begin("exporting", f"Preparing {len(jobs)} export{'s' if batch else ''}…")
        tools = self.tools

        def export():
            errors, successes = [], 0
            for index, (item, job) in enumerate(jobs):
                if self.cancel.is_set():
                    break

                def report(fraction):
                    status = f"{index+1} of {len(jobs)}   ·   {round(fraction*100)}%   ·   {job.target.name}"
                    self.messages.put(("progress", (index + fraction) / len(jobs), status))

                try:
                    result = direct.direct_export(tools, job, self.cancel, report)
                    successes += 1
                    self.messages.put(("result", item, result))
                except ConversionCancelled:
                    break
                except Exception as error:
                    self.messages.put(("result", item, None))
                    errors.append(f"{job.target.name}\n{error}")
            self.messages.put(("done", errors, successes))
        # Allow a closing app to clean up any in-flight output before exiting.
        threading.Thread(target=export, daemon=False, name="Export files").start()

    def studio_cancel(self):
        """Stop before the next item and ask FFmpeg to close the current one."""
        if self.busy:
            self.cancel.set()
            self.status.set("Cancelling… Completed files will be kept.")
            self._state(self.stop_button, False)

    def studio_close(self):
        """Cancel pending callbacks. Return False if a running job is to continue."""
        if self.busy and not messagebox.askyesno("Work in progress", "Cancel the current job and quit?",
                                                 parent=self.root):
            return False
        self.closed = True
        self.cancel.set()
        for token in (self.preview_timer, self.poll_id):
            if token:
                self.root.after_cancel(token)
        return True

    def _finish(self, errors, successes):
        self.busy = ""
        self._controls()
        self._update_list()
        if self.items and not self.current:
            self._select(0)
        else:
            self._schedule_preview()
        if successes is None:
            status = "Drag the gold handles to trim. Use I and O to set start and end." if self.items else "No files loaded"
        elif successes == 1 and self.current and self.current.result:
            status = "Saved " + self.current.result.name
        else:
            status = f"{successes} file{'s' if successes != 1 else ''} saved"
        if self.cancel.is_set():
            status = "Cancelled   ·   " + status
        elif errors:
            status += f"   ·   {len(errors)} failed"
        else:
            self.progress.configure(value=100 if successes is not None else 0)
        self.status.set(status)
        if errors:
            more = f"\n\nAnd {len(errors)-3} more." if len(errors) > 3 else ""
            messagebox.showwarning("Some files need attention", "\n\n".join(errors[:3]) + more, parent=self.root)

    def _poll(self):
        """Drain only a bounded number of worker updates per frame."""
        try:
            for _ in range(80):
                name, *args = self.messages.get_nowait()
                if name == "tools":
                    if args[0] != self.check_id:
                        continue
                    value = args[1]
                    if isinstance(value, Exception):
                        self.health.set(str(value))
                        self.status.set("Video tools unavailable. Open Setup & help to fix this.")
                    else:
                        self.tools = value
                        self.health.set(f"FFmpeg {value.version} and FFprobe ready\n{len(value.profiles)} export presets available")
                        self.status.set(f"Ready   ·   {len(value.profiles)} export presets   ·   Files stay on this device")
                    self._controls()
                    self._schedule_preview()
                elif name == "loaded":
                    media = args[0]
                    self.items.append(_Item(media, direct.direct_time(0),
                                            direct.direct_time(media.duration) if media.duration else "",
                                            name=media.path.stem))
                elif name == "result":
                    args[0].result = args[1]
                    args[0].status = "✓" if args[1] else "!"
                elif name == "progress" and not self.cancel.is_set():
                    self.progress.configure(value=args[0] * 100)
                    self.status.set(args[1])
                elif name == "done":
                    self._finish(*args)
                elif name == "preview":
                    self._show_preview(*args)
        except queue.Empty:
            pass
        finally:
            if not self.closed:
                self.poll_id = self.root.after(45, self._poll)

    def studio_setup(self):
        """Guide a new user through the local tools, write test and workflow selection."""
        if self.busy or self.camera_busy():
            return
        if self.wizard:
            self.wizard.lift()
            return
        self.wizard = window = tk.Toplevel(self.root)
        window.title("Setup & help — Mediatovideo Converter")
        window.transient(self.root)
        window.configure(bg=_PANEL)
        window.resizable(False, False)
        window.geometry(f"564x490+{self.root.winfo_rootx()+80}+{self.root.winfo_rooty()+55}")
        window.protocol("WM_DELETE_WINDOW", self._end_setup)
        window.bind("<Escape>", lambda _: self._end_setup())
        window.grab_set()
        self._setup_step(0)

    def _end_setup(self):
        if self.wizard:
            self.wizard.grab_release()
            self.wizard.destroy()
            self.wizard = None

    def _setup_step(self, index):
        window = self.wizard
        for child in window.winfo_children():
            child.destroy()
        pane = tk.Frame(window, bg=_PANEL, padx=26, pady=22)
        pane.pack(fill="both", expand=True)
        _label(pane, f"SETUP    /    {index+1} OF 3", size=11, bold=True, color=_GOLD).pack(fill="x")
        ttk.Progressbar(pane, maximum=3, value=index+1).pack(fill="x", pady=(8, 18))
        _label(pane, ("Check video tools", "Choose where to save", "Choose a workflow")[index],
               size=23, bold=True).pack(fill="x")
        footer = tk.Frame(pane, bg=_PANEL)
        footer.pack(side="bottom", fill="x")
        if index:
            _button(footer, "Back", lambda: self._setup_step(index-1)).pack(side="left")
        _button(footer, "Done" if index == 2 else "Next",
                self._end_setup if index == 2 else lambda: self._setup_step(index+1),
                "Gold.TButton").pack(side="right")
        if index != 2:
            _button(footer, "Close", self._end_setup, "Nav.TButton").pack(side="right", padx=8)

        def paragraph(text, **kw):
            _label(pane, text, size=13, wraplength=500, justify="left", **kw).pack(fill="x", pady=(13, 4))

        if index == 0:
            paragraph("Video and audio are processed on this device. Setup checks the tools used to read and export media.")
            paragraph("", textvariable=self.health, color=_BLUE)
            actions = tk.Frame(pane, bg=_PANEL)
            actions.pack(fill="x", pady=(12, 0))
            _button(actions, "Check again", self._check_tools).pack(side="left")
            _button(actions, "Open diagnostic log", self.open_log).pack(side="left", padx=7)
            if distribution_store_managed():
                paragraph("Missing tools? Reinstall the app from the store you purchased it from. Your media stays in its original folders.", color=_MUTED)
            else:
                def change_tools():
                    folder = filedialog.askdirectory(parent=window, mustexist=True, title="Folder containing FFmpeg and FFprobe")
                    if folder:
                        self.tools_folder.set(folder)
                _button(pane, "Choose video tools folder…", change_tools).pack(anchor="w", pady=12)
        elif index == 1:
            prompt = ("Use the system picker to grant access only to the folder you choose."
                      if sys.platform == "darwin" else
                      "Choose a folder you can write to, such as Videos. Leave Windows protections on."
                      if os.name == "nt" else
                      "Use a folder you own. Check that external drives are mounted read-write.")
            paragraph(prompt + " The access check creates and removes a small temporary file. Existing files are kept.")
            actions = tk.Frame(pane, bg=_PANEL)
            actions.pack(fill="x", pady=12)
            _button(actions, "Choose folder…", self._choose_folder, "Blue.TButton").pack(side="left")
            _button(actions, "Check access", self._check_folder).pack(side="left", padx=7)
            paragraph("", textvariable=self.access, color=_BLUE)
            paragraph("If access expires, choose the folder again. You can skip this step and select one at export.", color=_MUTED)
        else:
            def choose(page):
                self._end_setup()
                self.studio_switch(page)
                if page == "files" and self.tools:
                    self._choose_files()
            paragraph("Use Convert & trim for individual videos or audio. Choose a format, drag the gold handles and export. Each file keeps its own trim points.")
            _button(pane, "Add video or audio files…", lambda: choose("files"), "Blue.TButton").pack(anchor="w", pady=(7, 3))
            paragraph("Use Camera folders for dated .media recordings. Scan the source, review the groups, then convert.")
            _button(pane, "Open camera folders", lambda: choose("camera")).pack(anchor="w", pady=(7, 3))
            paragraph("Timeline shortcuts     ←  →   move 0.1 s     Shift   move 1 s     I / O   set start or end", color=_MUTED)
