"""Theme, fonts and the few colours the GUI uses (one owner for look & feel)."""

from __future__ import annotations

import tkinter as tk
from tkinter import font, ttk

FONT_FAMILY = "Microsoft YaHei UI"
FONT_SIZE = 9
RED = "#c62828"
GREEN = "#2e7d32"
GREY = "#757575"
BLUE = "#1565c0"
AMBER = "#b26a00"


def apply_style(root: tk.Misc) -> None:
    """Pick the vista (or clam) theme and set the font on every widget kind."""
    style = ttk.Style(root)
    style.theme_use("vista" if "vista" in style.theme_names() else "clam")
    families = set(font.families(root))
    family = FONT_FAMILY if FONT_FAMILY in families else "Segoe UI"
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
        font.nametofont(name).configure(family=family, size=FONT_SIZE)
    font.nametofont("TkFixedFont").configure(family=family, size=FONT_SIZE)
    metrics = font.nametofont("TkDefaultFont").metrics("linespace")
    style.configure("Treeview", rowheight=metrics + 8)
    style.configure("Treeview.Heading", padding=(6, 3))
    style.configure("Error.TLabel", foreground=RED)
    style.configure("Hint.TLabel", foreground=GREY)
    style.configure("TButton", padding=(10, 3))
