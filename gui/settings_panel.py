"""The 设置 area: builds widgets, loads a Config into them, reads a Config back."""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, ttk
from urllib.parse import urlparse

from scandl.config import DOC_WORKERS_RANGE, PAGE_WORKERS_RANGE, RETRIES_RANGE, TIMEOUT_RANGE
from scandl.types import Config, OutputFormat, ProxyMode, ProxySetting

PAD = 6
_PROXY_LABELS = {ProxyMode.NONE: "不使用", ProxyMode.SYSTEM: "系统代理", ProxyMode.CUSTOM: "自定义"}
_FORMAT_LABELS = {
    OutputFormat.ZIP: "图片压缩包(zip)",
    OutputFormat.FOLDER: "图片文件夹",
    OutputFormat.PDF: "PDF",
}
_PROXY_SCHEMES = frozenset({"http", "https", "socks4", "socks5", "socks5h"})
_DEFAULT_PROXY_URL = Config().proxy.url


class FieldError(Exception):
    """Invalid settings input; `widget` is what the window should focus."""

    def __init__(self, field_label: str, message: str, widget: tk.Widget | None = None) -> None:
        super().__init__(f"{field_label}: {message}")
        self.field_label = field_label
        self.message = message
        self.widget = widget


def _valid_proxy_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in _PROXY_SCHEMES and bool(parsed.hostname)


@dataclass(frozen=True, slots=True)
class _IntSpec:
    label: str
    widget: ttk.Spinbox
    bounds: tuple[int, int]


class SettingsPanel(ttk.LabelFrame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, text="设置", padding=PAD)
        self._dir = tk.StringVar()
        self._proxy_mode = tk.StringVar()
        self._proxy_url = tk.StringVar()
        self._fmt = tk.StringVar()
        self._keep = tk.BooleanVar()
        self._resume = tk.BooleanVar()
        self._lossless = tk.BooleanVar()
        self._original = tk.BooleanVar()
        self._template = tk.StringVar()
        self._ints = {k: tk.StringVar() for k in ("page", "doc", "retries", "timeout")}
        self._specs: dict[str, _IntSpec] = {}
        self.columnconfigure(1, weight=1, uniform="f")
        self.columnconfigure(3, weight=1, uniform="f")
        self._build_paths()
        self._build_numbers()
        self._build_options()

    def _row_label(self, text: str, row: int, col: int = 0) -> None:
        ttk.Label(self, text=text).grid(row=row, column=col, sticky="w", padx=(0, PAD), pady=3)

    def _build_paths(self) -> None:
        self._row_label("保存目录", 0)
        box = ttk.Frame(self)
        box.grid(row=0, column=1, columnspan=3, sticky="ew", pady=3)
        box.columnconfigure(0, weight=1)
        self.dir_entry = ttk.Entry(box, textvariable=self._dir)
        self.dir_entry.grid(row=0, column=0, sticky="ew")
        self.browse_btn = ttk.Button(box, text="浏览...", command=self._browse)
        self.browse_btn.grid(row=0, column=1, padx=(PAD, 0))
        self._row_label("代理", 1)
        proxy = ttk.Frame(self)
        proxy.grid(row=1, column=1, columnspan=3, sticky="ew", pady=3)
        proxy.columnconfigure(1, weight=1)
        self.proxy_combo = ttk.Combobox(
            proxy, textvariable=self._proxy_mode, state="readonly", width=10,
            values=list(_PROXY_LABELS.values()),
        )
        self.proxy_combo.grid(row=0, column=0)
        self.proxy_combo.bind("<<ComboboxSelected>>", lambda _e: self._sync_proxy_state())
        self.proxy_entry = ttk.Entry(proxy, textvariable=self._proxy_url)
        self.proxy_entry.grid(row=0, column=1, sticky="ew", padx=(PAD, 0))

    def _spin(self, key: str, label: str, bounds: tuple[int, int]) -> ttk.Spinbox:
        spin = ttk.Spinbox(
            self, from_=bounds[0], to=bounds[1], textvariable=self._ints[key], width=8
        )
        self._specs[key] = _IntSpec(label, spin, bounds)
        return spin

    def _build_numbers(self) -> None:
        self._row_label("单文档并发页数", 2)
        self.page_spin = self._spin("page", "单文档并发页数", PAGE_WORKERS_RANGE)
        self.page_spin.grid(row=2, column=1, sticky="w", pady=3)
        self._row_label("同时下载文档数", 2, 2)
        self.doc_spin = self._spin("doc", "同时下载文档数", DOC_WORKERS_RANGE)
        self.doc_spin.grid(row=2, column=3, sticky="w", pady=3)
        self._row_label("重试次数", 3)
        self.retries_spin = self._spin("retries", "重试次数", RETRIES_RANGE)
        self.retries_spin.grid(row=3, column=1, sticky="w", pady=3)
        self._row_label("超时(秒)", 3, 2)
        self.timeout_spin = self._spin("timeout", "超时(秒)", TIMEOUT_RANGE)
        self.timeout_spin.grid(row=3, column=3, sticky="w", pady=3)

    def _build_options(self) -> None:
        self._row_label("输出格式", 4)
        self.fmt_combo = ttk.Combobox(
            self, textvariable=self._fmt, state="readonly", width=16,
            values=list(_FORMAT_LABELS.values()),
        )
        self.fmt_combo.grid(row=4, column=1, sticky="w", pady=3)
        checks = ttk.Frame(self)
        checks.grid(row=4, column=2, columnspan=2, sticky="w", pady=3)
        self.keep_check = ttk.Checkbutton(checks, text="保留页面文件夹", variable=self._keep)
        self.keep_check.grid(row=0, column=0)
        self.resume_check = ttk.Checkbutton(checks, text="断点续传", variable=self._resume)
        self.resume_check.grid(row=0, column=1, padx=(PAD * 2, 0))
        self._row_label("图片版本", 5)
        versions = ttk.Frame(self)
        versions.grid(row=5, column=1, columnspan=3, sticky="w", pady=3)
        self.lossless_check = ttk.Checkbutton(versions, text="无损 PNG(体积约 3 到 10 倍)", variable=self._lossless)
        self.lossless_check.grid(row=0, column=0)
        self.original_check = ttk.Checkbutton(versions, text="原始文件(JP2)", variable=self._original)
        self.original_check.grid(row=0, column=1, padx=(PAD * 2, 0))
        hints = (
            "无损 PNG: Gallica、Polona、archive.org",
            "原始文件: archive.org、Digital Commonwealth",
            "同时勾选时用原始文件;其他站点不受影响",
            "Polona 的 PNG 生成很慢(每页约 1.5 到 3 分钟),建议把超时调到 300 秒以上",
        )
        for row, text in enumerate(hints, start=6):
            ttk.Label(self, text=text, foreground="#666666").grid(row=row, column=1, columnspan=3, sticky="w")
        template_row = 6 + len(hints)
        self._row_label("文件名模板", template_row)
        self.template_entry = ttk.Entry(self, textvariable=self._template)
        self.template_entry.grid(row=template_row, column=1, columnspan=3, sticky="ew", pady=3)
        ttk.Label(
            self, text="可用占位符: {title} 标题, {doc_id} 文档编号, {provider} 来源",
            foreground="#666666",
        ).grid(row=template_row + 1, column=1, columnspan=3, sticky="w")

    def _browse(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self._dir.get() or None, parent=self)
        if chosen:
            self._dir.set(str(Path(chosen)))

    def _sync_proxy_state(self) -> None:
        custom = self._proxy_mode.get() == _PROXY_LABELS[ProxyMode.CUSTOM]
        self.proxy_entry.configure(state="normal" if custom else "disabled")

    def set_enabled(self, enabled: bool) -> None:
        """Lock the panel while a run is active."""
        for widget in (self.dir_entry, self.template_entry, self.page_spin, self.doc_spin,
                       self.retries_spin, self.timeout_spin, self.browse_btn,
                       self.keep_check, self.resume_check, self.lossless_check, self.original_check):
            widget.configure(state="normal" if enabled else "disabled")
        for combo in (self.proxy_combo, self.fmt_combo):
            combo.configure(state="readonly" if enabled else "disabled")
        if enabled:
            self._sync_proxy_state()
        else:
            self.proxy_entry.configure(state="disabled")

    def load(self, cfg: Config) -> None:
        self._dir.set(str(cfg.output_dir))
        self._proxy_mode.set(_PROXY_LABELS[cfg.proxy.mode])
        self._proxy_url.set(cfg.proxy.url)
        self._ints["page"].set(str(cfg.page_workers))
        self._ints["doc"].set(str(cfg.doc_workers))
        self._ints["retries"].set(str(cfg.retries))
        self._ints["timeout"].set(str(cfg.timeout_s))
        self._fmt.set(_FORMAT_LABELS[cfg.fmt])
        self._keep.set(cfg.keep_pages)
        self._resume.set(cfg.resume)
        self._lossless.set(cfg.lossless)
        self._original.set(cfg.original)
        self._template.set(cfg.name_template)
        self._sync_proxy_state()

    def _int(self, key: str) -> int:
        spec = self._specs[key]
        try:
            value = int(self._ints[key].get().strip())
        except ValueError:
            raise FieldError(spec.label, "请输入整数", spec.widget) from None
        low, high = spec.bounds
        if not low <= value <= high:
            raise FieldError(spec.label, f"取值范围 {low} - {high}", spec.widget)
        return value

    def _proxy(self) -> ProxySetting:
        mode = next(m for m, text in _PROXY_LABELS.items() if text == self._proxy_mode.get())
        url = self._proxy_url.get().strip()
        if mode is ProxyMode.CUSTOM and not _valid_proxy_url(url):
            raise FieldError("代理", "请输入有效的代理地址, 如 http://127.0.0.1:10809", self.proxy_entry)
        return ProxySetting(mode, url or _DEFAULT_PROXY_URL)

    def read(self) -> Config:
        """Parse the widgets into a Config or raise FieldError."""
        out = self._dir.get().strip()
        if not out:
            raise FieldError("保存目录", "不能为空", self.dir_entry)
        template = self._template.get().strip()
        if not template:
            raise FieldError("文件名模板", "不能为空", self.template_entry)
        fmt = next(f for f, text in _FORMAT_LABELS.items() if text == self._fmt.get())
        return Config(
            output_dir=Path(out),
            proxy=self._proxy(),
            page_workers=self._int("page"),
            doc_workers=self._int("doc"),
            retries=self._int("retries"),
            timeout_s=self._int("timeout"),
            fmt=fmt,
            keep_pages=self._keep.get(),
            resume=self._resume.get(),
            name_template=template,
            lossless=self._lossless.get(),
            original=self._original.get(),
        )
