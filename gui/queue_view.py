"""Queue table (one Treeview row per job), overall progress bar and summary line."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Sequence
from dataclasses import dataclass
from tkinter import ttk
from typing import assert_never

from gui.styles import GREEN, GREY, RED
from scandl.types import Cancelled, Failed, Finished, Job, Packaging, PageDone, Queued, Resolved

JobEvent = Queued | Resolved | PageDone | Packaging | Finished | Failed | Cancelled

_COLUMNS = (("title", "标题 / 链接", 340, "w"), ("state", "状态", 280, "w"),
            ("progress", "进度", 110, "e"))


@dataclass(frozen=True, slots=True)
class _Row:
    """Column values to change; None leaves the column as it is."""

    state: str | None = None
    title: str | None = None
    progress: str | None = None


class QueueView(ttk.Frame):
    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            self, columns=[c[0] for c in _COLUMNS], show="headings", selectmode="browse", height=8
        )
        for key, heading, width, anchor in _COLUMNS:
            self.tree.heading(key, text=heading, anchor="w")
            self.tree.column(key, width=width, anchor=anchor, stretch=key == "title")
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.tag_configure("failed", foreground=RED)
        self.tree.tag_configure("finished", foreground=GREEN)
        self.tree.tag_configure("cancelled", foreground=GREY)
        foot = ttk.Frame(self)
        foot.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        foot.columnconfigure(0, weight=1)
        self.bar = ttk.Progressbar(foot, maximum=100.0, mode="determinate")
        self.bar.grid(row=0, column=0, sticky="ew")
        self.summary = tk.StringVar(value="")
        ttk.Label(foot, textvariable=self.summary, width=26, anchor="e").grid(
            row=0, column=1, padx=(8, 0)
        )
        self._fraction: dict[int, float] = {}
        self._totals: dict[int, int] = {}
        self._finished: set[int] = set()
        self._failed: set[int] = set()
        self._cancelled: set[int] = set()

    def reset(self, jobs: Sequence[Job]) -> None:
        self.tree.delete(*self.tree.get_children())
        self._fraction = {j.job_id: 0.0 for j in jobs}
        self._totals.clear()
        self._finished.clear()
        self._failed.clear()
        self._cancelled.clear()
        for job in jobs:
            self.tree.insert("", "end", iid=str(job.job_id), values=(job.url, "等待中", ""))
        self._refresh_summary()

    @property
    def all_terminal(self) -> bool:
        ended = len(self._finished) + len(self._failed) + len(self._cancelled)
        return bool(self._fraction) and ended == len(self._fraction)

    def _is_terminal(self, job_id: int) -> bool:
        return job_id in self._finished or job_id in self._failed or job_id in self._cancelled

    def mark_cancelling(self) -> None:
        for job_id in self._fraction:
            if not self._is_terminal(job_id):
                self._set(job_id, _Row(state="取消中..."))

    def row_values(self, job_id: int) -> tuple[str, str, str]:
        title, state, progress = (str(v) for v in self.tree.item(str(job_id), "values"))
        return title, state, progress

    def _set(self, job_id: int, row: _Row) -> None:
        for key in ("title", "state", "progress"):
            value = getattr(row, key)
            if value is not None:
                self.tree.set(str(job_id), key, value)

    def _end(self, job_id: int, bucket: set[int], tag: str) -> None:
        self._fraction[job_id] = 1.0
        bucket.add(job_id)
        self.tree.item(str(job_id), tags=(tag,))

    def apply(self, event: JobEvent) -> None:
        job_id = event.job_id
        if job_id not in self._fraction or self._is_terminal(job_id):
            return
        match event:
            case Queued():
                self._set(job_id, _Row(state="排队中"))
            case Resolved(title=title, total=total):
                self._totals[job_id] = total
                self._set(job_id, _Row("下载中", title, f"0/{total}  0%"))
            case PageDone(done=done, total=total):
                pct = done * 100 // total if total else 0
                self._fraction[job_id] = done / total if total else 0.0
                self._set(job_id, _Row("下载中", progress=f"{done}/{total}  {pct}%"))
            case Packaging():
                self._set(job_id, _Row(state="打包中"))
            case Finished():
                total = self._totals.get(job_id, 0)
                progress = f"{total}/{total}  100%" if total else ""
                self._set(job_id, _Row("完成", progress=progress))
                self._end(job_id, self._finished, "finished")
            case Failed(message=message):
                self._set(job_id, _Row(state=f"失败: {message}"))
                self._end(job_id, self._failed, "failed")
            case Cancelled():
                self._set(job_id, _Row(state="已取消"))
                self._end(job_id, self._cancelled, "cancelled")
            case _:
                assert_never(event)
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        total = len(self._fraction)
        if not total:
            self.bar["value"] = 0.0
            self.summary.set("")
            return
        self.bar["value"] = 100.0 * sum(self._fraction.values()) / total
        text = f"{len(self._finished)}/{total} 完成, {len(self._failed)} 失败"
        if self._cancelled:
            text += f", {len(self._cancelled)} 已取消"
        self.summary.set(text)
