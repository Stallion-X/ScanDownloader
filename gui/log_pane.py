"""Read-only log pane with level colouring and stick-to-bottom autoscroll."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from gui.styles import AMBER, GREY, RED

_LEVEL_TAGS = {"info": "info", "warning": "warning", "error": "error"}


class LogPane(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.text = tk.Text(
            self, height=5, wrap="word", state="disabled", relief="solid", borderwidth=1,
            padx=6, pady=4, undo=False,
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=bar.set)
        self.text.tag_configure("info", foreground="#222222")
        self.text.tag_configure("warning", foreground=AMBER)
        self.text.tag_configure("error", foreground=RED)
        self.text.tag_configure("time", foreground=GREY)

    def _at_bottom(self) -> bool:
        return self.text.yview()[1] >= 0.999

    def append(self, level: str, line: str) -> None:
        """Add one line; scroll only if the user was already at the bottom."""
        stick = self._at_bottom()
        tag = _LEVEL_TAGS.get(level, "info")
        self.text.configure(state="normal")
        self.text.insert("end", line + "\n", tag)
        self.text.configure(state="disabled")
        if stick:
            self.text.see("end")

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def contents(self) -> str:
        return self.text.get("1.0", "end-1c")
