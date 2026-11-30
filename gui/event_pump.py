"""Drains the worker->GUI event queue on the Tk thread, a bounded batch per tick."""

from __future__ import annotations

import logging
import queue
import tkinter as tk
from collections.abc import Callable

from scandl.types import EngineEvent, LogLine

_log = logging.getLogger("scandl.gui")


class EventPump:
    """Polls `events_queue` with root.after; handler errors never stop the pump.

    `interval_ms` and `max_per_tick` are plain attributes (tests shrink the interval).
    """

    interval_ms: int = 100
    max_per_tick: int = 200

    def __init__(
        self,
        root: tk.Misc,
        events_queue: queue.Queue[EngineEvent],
        handler: Callable[[EngineEvent], None],
    ) -> None:
        self._root = root
        self._queue = events_queue
        self._handler = handler
        self._after_id: str | None = None

    def start(self) -> None:
        """(Re)schedule polling; safe to call repeatedly."""
        self.stop()
        self._after_id = self._root.after(self.interval_ms, self._tick)

    def stop(self) -> None:
        if self._after_id is not None:
            self._root.after_cancel(self._after_id)
            self._after_id = None

    def _tick(self) -> None:
        self._after_id = None
        for _ in range(self.max_per_tick):
            try:
                event = self._queue.get_nowait()
            except queue.Empty:
                break
            self._dispatch(event)
        self._after_id = self._root.after(self.interval_ms, self._tick)

    def _dispatch(self, event: EngineEvent) -> None:
        try:
            self._handler(event)
        except Exception as exc:  # noqa: BLE001 - the pump must outlive any handler bug
            _log.exception("GUI event handler failed for %r", event)
            self._report(exc)

    def _report(self, exc: Exception) -> None:
        try:
            self._handler(LogLine("error", f"internal GUI error: {exc!r}"))
        except Exception:  # noqa: BLE001 - already logged; never kill the pump
            _log.exception("GUI error reporting failed")
