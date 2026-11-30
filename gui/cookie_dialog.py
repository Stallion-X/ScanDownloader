"""Modal dialog that imports a browser session from pasted 'Copy as cURL (bash)' text."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from gui.settings_panel import PAD
from scandl.errors import CookieImportError
from scandl.types import SessionApi

_HOW_TO = (
    "1. 在 Chrome 里打开要下载的网站 (如 gallica.bnf.fr), 等页面验证通过、正常显示。\n"
    "2. 按 F12 打开开发者工具, 切到「网络 / Network」面板, 按 F5 刷新页面。\n"
    "3. 在列表里对该网站的任意请求点右键 -> 复制 -> 复制为 cURL (bash), 粘贴到下面。\n"
    "导入后立即生效, 正在进行的下载从下一次请求起就使用新的 Cookie。Cookie 等同于登录凭据, 请勿外传。"
)


class CookieDialog(tk.Toplevel):
    """On a successful import closes itself, then calls `on_imported(status)`."""

    def __init__(
        self, parent: tk.Misc, sessions: SessionApi, on_imported: Callable[[str], None]
    ) -> None:
        super().__init__(parent)
        self._sessions = sessions
        self._on_imported = on_imported
        self.title("导入浏览器 Cookie")
        self.transient(parent.winfo_toplevel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.bind("<Escape>", lambda _e: self.cancel())
        self._build()
        self.update_idletasks()
        self.error_msg.configure(wraplength=self.text.winfo_reqwidth())
        self._centre_over(parent.winfo_toplevel())
        self.grab_set()
        self.text.focus_set()

    def _build(self) -> None:
        body = ttk.Frame(self, padding=PAD * 2)
        body.grid(row=0, column=0, sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        ttk.Label(body, text=_HOW_TO, justify="left").grid(row=0, column=0, columnspan=2, sticky="w")
        self.text = tk.Text(body, width=80, height=10, wrap="char", undo=True, relief="solid",
                            borderwidth=1, padx=6, pady=4)
        self.text.grid(row=1, column=0, sticky="nsew", pady=(PAD, 0))
        self.text.bind("<Control-Return>", self._on_ctrl_enter)
        bar = ttk.Scrollbar(body, orient="vertical", command=self.text.yview)
        bar.grid(row=1, column=1, sticky="ns", pady=(PAD, 0))
        self.text.configure(yscrollcommand=bar.set)
        self.error_msg = ttk.Label(body, style="Error.TLabel", justify="left")
        self.error_msg.grid(row=2, column=0, columnspan=2, sticky="w", pady=(PAD // 2, 0))
        buttons = ttk.Frame(body)
        buttons.grid(row=3, column=0, columnspan=2, sticky="e", pady=(PAD, 0))
        self.import_btn = ttk.Button(buttons, text="导入", command=self.submit, default="active")
        self.import_btn.grid(row=0, column=0)
        ttk.Button(buttons, text="取消", command=self.cancel).grid(row=0, column=1, padx=(PAD, 0))

    def _centre_over(self, owner: tk.Misc) -> None:
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        left = owner.winfo_rootx() + (owner.winfo_width() - width) // 2
        top = owner.winfo_rooty() + (owner.winfo_height() - height) // 2
        self.minsize(width, height)
        self.geometry(f"+{max(left, 0)}+{max(top, 0)}")

    def _on_ctrl_enter(self, _event: tk.Event) -> str:
        self.submit()
        return "break"

    def submit(self) -> None:
        """Import the pasted text; on CookieImportError show it inline and stay open."""
        try:
            status = self._sessions.import_curl(self.text.get("1.0", "end-1c"))
        except CookieImportError as err:
            self.error_msg.configure(text=err.message)
            self.text.focus_set()
            return
        self.cancel()
        self._on_imported(status)

    def cancel(self) -> None:
        self.grab_release()
        self.destroy()
