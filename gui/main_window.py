"""The application window: wires URL box, settings, queue, log and the runner together."""

from __future__ import annotations

import logging
import os
import time
import tkinter as tk
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk
from typing import assert_never

from gui.cookie_dialog import CookieDialog
from gui.event_pump import EventPump
from gui.log_pane import LogPane
from gui.queue_view import QueueView
from gui.settings_panel import PAD, FieldError, SettingsPanel
from gui.styles import apply_style
from scandl.errors import ScanDlError
from scandl.types import (
    Cancelled, Config, EngineEvent, Failed, Finished, Job, LogLine, Packaging, PageDone,
    Queued, Resolved, Runner, SessionApi,
)

_log = logging.getLogger("scandl.gui")
DEFAULT_SIZE = (920, 700)
MIN_SIZE = (760, 560)


@dataclass(frozen=True, slots=True)
class GuiDeps:
    runner: Runner
    initial: Config
    save_config: Callable[[Config], object]
    startup_lines: Sequence[str]
    sessions: SessionApi


def parse_urls(text: str) -> list[str]:
    """One URL per non-blank line, surrounding whitespace stripped."""
    return [line.strip() for line in text.splitlines() if line.strip()]


class MainWindow:
    def __init__(self, root: tk.Tk, deps: GuiDeps) -> None:
        self.root = root
        self._deps = deps
        self._running = False
        self._next_job_id = 1
        self._last_cfg = deps.initial
        apply_style(root)
        root.title("ScanDownloader 扫描件下载器")
        self._build()
        self.settings.load(deps.initial)
        self._set_running(False)
        for line in deps.startup_lines:
            self.log_line("warning", line)
        self._fit_window()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.pump = EventPump(root, deps.runner.events(), self.handle_event)
        self.pump.start()
        self.url_text.focus_set()

    # ---- layout -------------------------------------------------------
    def _build(self) -> None:
        outer = ttk.Frame(self.root, padding=PAD * 2)
        outer.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=5)
        outer.rowconfigure(3, weight=3)
        self._build_top(outer).grid(row=0, column=0, sticky="ew")
        settings_box = ttk.Frame(outer)
        settings_box.grid(row=1, column=0, sticky="ew", pady=(PAD, 0))
        settings_box.columnconfigure(0, weight=1)
        self.settings = SettingsPanel(settings_box)
        self.settings.grid(row=0, column=0, sticky="ew")
        self.settings_msg = ttk.Label(settings_box, style="Error.TLabel")
        self.settings_msg.grid(row=1, column=0, sticky="w")
        self.queue = QueueView(outer)
        self.queue.grid(row=2, column=0, sticky="nsew", pady=(PAD, 0))
        self._build_bottom(outer).grid(row=3, column=0, sticky="nsew", pady=(PAD, 0))

    def _build_top(self, parent: ttk.Frame) -> ttk.Frame:
        top = ttk.Frame(parent)
        top.columnconfigure(0, weight=1)
        ttk.Label(top, text="下载链接 (每行一个):").grid(row=0, column=0, sticky="w")
        self.url_text = tk.Text(top, height=5, wrap="none", undo=True, relief="solid",
                                borderwidth=1, padx=6, pady=4)
        self.url_text.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        self.url_text.bind("<Control-Return>", self._on_ctrl_enter)
        self.url_text.bind("<Tab>", lambda _e: self._focus(self.start_btn))
        self.url_msg = ttk.Label(top, style="Error.TLabel")
        self.url_msg.grid(row=2, column=0, sticky="w")
        buttons = ttk.Frame(top)
        buttons.grid(row=1, column=1, sticky="n", padx=(PAD * 2, 0))
        self.start_btn = ttk.Button(buttons, text="开始", command=self.start, width=10)
        self.start_btn.grid(row=0, column=0, pady=(0, PAD))
        self.cancel_btn = ttk.Button(buttons, text="取消", command=self.cancel, width=10)
        self.cancel_btn.grid(row=1, column=0)
        return top

    def _build_bottom(self, parent: ttk.Frame) -> ttk.Frame:
        bottom = ttk.Frame(parent)
        bottom.columnconfigure(0, weight=1)
        bottom.rowconfigure(0, weight=1)
        self.log = LogPane(bottom)
        self.log.grid(row=0, column=0, sticky="nsew")
        buttons = ttk.Frame(bottom)
        buttons.grid(row=1, column=0, sticky="e", pady=(PAD, 0))
        self.hosts_label = ttk.Label(buttons, style="Hint.TLabel")
        self.hosts_label.grid(row=0, column=0, padx=(0, PAD))
        self.cookie_btn = ttk.Button(buttons, text="导入浏览器 Cookie...",
                                     command=self.open_cookie_dialog)
        self.cookie_btn.grid(row=0, column=1, padx=(0, PAD))
        ttk.Button(buttons, text="清空日志", command=self.log.clear).grid(row=0, column=2)
        self.open_btn = ttk.Button(buttons, text="打开输出文件夹", command=self.open_output)
        self.open_btn.grid(row=0, column=3, padx=(PAD, 0))
        self._refresh_hosts()
        return bottom

    def _refresh_hosts(self) -> None:
        hosts = self._deps.sessions.hosts()
        self.hosts_label.configure(text=f"已导入: {', '.join(hosts)}" if hosts else "未导入")

    def _fit_window(self) -> None:
        self.root.update_idletasks()
        scale = self.root.winfo_fpixels("1i") / 96.0
        min_w, min_h = (round(v * scale) for v in MIN_SIZE)
        width = max(round(DEFAULT_SIZE[0] * scale), self.root.winfo_reqwidth())
        height = max(round(DEFAULT_SIZE[1] * scale), self.root.winfo_reqheight())
        width = min(width, self.root.winfo_screenwidth() - 40)
        height = min(height, self.root.winfo_screenheight() - 100)
        left = (self.root.winfo_screenwidth() - width) // 2
        top = max((self.root.winfo_screenheight() - height) // 3, 0)
        self.root.minsize(min(min_w, width), min(min_h, height))
        self.root.geometry(f"{width}x{height}+{left}+{top}")

    def _focus(self, widget: tk.Widget) -> str:
        widget.focus_set()
        return "break"

    def _on_ctrl_enter(self, _event: tk.Event) -> str:
        self.start()
        return "break"

    # ---- state --------------------------------------------------------
    def _set_running(self, running: bool) -> None:
        self._running = running
        self.start_btn.configure(state="disabled" if running else "normal")
        self.cancel_btn.configure(state="normal" if running else "disabled")
        self.settings.set_enabled(not running)

    def log_line(self, level: str, text: str) -> None:
        _log.log(getattr(logging, level.upper(), logging.INFO), text)
        self.log.append(level, f"{time.strftime('%H:%M:%S')}  {text}")

    # ---- actions ------------------------------------------------------
    def start(self) -> None:
        if self._running:
            return
        self.url_msg.configure(text="")
        self.settings_msg.configure(text="")
        urls = parse_urls(self.url_text.get("1.0", "end"))
        if not urls:
            self.url_msg.configure(text="请先输入至少一个下载链接")
            self.url_text.focus_set()
            return
        try:
            cfg = self.settings.read()
        except FieldError as err:
            self.settings_msg.configure(text=f"{err.field_label}: {err.message}")
            if err.widget is not None:
                err.widget.focus_set()
            return
        self._last_cfg = cfg
        jobs = [Job(self._next_job_id + i, url, None) for i, url in enumerate(urls)]
        try:
            self._deps.runner.start(jobs, cfg)
        except ScanDlError as err:
            self.settings_msg.configure(text=f"无法开始: {err.message}")
            return
        self._next_job_id += len(jobs)
        self.queue.reset(jobs)
        self.log_line("info", f"开始下载 {len(jobs)} 个链接")
        self._set_running(True)

    def cancel(self) -> None:
        if not self._running:
            return
        self._deps.runner.cancel()
        self.cancel_btn.configure(state="disabled")
        self.queue.mark_cancelling()
        self.log_line("warning", "取消中...")

    def open_cookie_dialog(self) -> CookieDialog:
        """Usable while a run is active: an import applies from the next request on."""
        return CookieDialog(self.root, self._deps.sessions, self._on_cookies_imported)

    def _on_cookies_imported(self, status: str) -> None:
        self.log_line("info", status)
        self._refresh_hosts()

    def open_output(self) -> None:
        cfg = self._lenient_config()
        try:
            cfg.output_dir.mkdir(parents=True, exist_ok=True)
            os.startfile(cfg.output_dir)
        except OSError as err:
            self.log_line("error", f"无法打开输出文件夹: {err}")

    def _lenient_config(self) -> Config:
        try:
            self._last_cfg = self.settings.read()
        except FieldError:
            pass
        return self._last_cfg

    def close(self) -> None:
        cfg = self._lenient_config()
        try:
            self._deps.save_config(cfg)
        except (OSError, ScanDlError):
            _log.exception("saving config on close failed")
        self._deps.runner.cancel()
        self.pump.stop()
        self.root.destroy()

    # ---- events -------------------------------------------------------
    def handle_event(self, event: EngineEvent) -> None:
        match event:
            case LogLine(level=level, text=text):
                self.log_line(level, text)
                return
            case Finished(output=output):
                self.log_line("info", f"已完成: {Path(output)}")
            case Failed(message=message):
                self.log_line("error", f"失败: {message}")
            case Cancelled() | Queued() | Resolved() | PageDone() | Packaging():
                pass
            case _:
                assert_never(event)
        self.queue.apply(event)
        if self._running and self.queue.all_terminal:
            self._set_running(False)
            self.log_line("info", f"全部结束: {self.queue.summary.get()}")
