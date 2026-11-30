"""Dev-only: open MainWindow against a scripted fake runner (never shipped).

    python tests/gui_demo.py              # interactive; Start plays a scripted run
    python tests/gui_demo.py --shots DIR  # save gui_idle / gui_running / gui_cookie .png and exit
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes
import queue
import struct
import sys
import threading
import tkinter as tk
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from gui.main_window import GuiDeps, MainWindow  # noqa: E402
from scandl.errors import CookieImportError  # noqa: E402
from scandl.types import (  # noqa: E402
    Cancelled, Config, EngineEvent, Failed, Finished, Job, LogLine, Packaging, PageDone,
    Queued, Resolved,
)

URLS = "\n".join(f"https://gallica.bnf.fr/ark:/12148/btv1b52528902{i}" for i in range(1, 8))


class ScriptedRunner:
    """Plays a scripted run on a worker thread; `frozen=True` instead posts a mixed snapshot."""

    def __init__(self, frozen: bool) -> None:
        self._queue: queue.Queue[EngineEvent] = queue.Queue()
        self._cancel = threading.Event()
        self._frozen = frozen

    def events(self) -> queue.Queue[EngineEvent]:
        return self._queue

    def cancel(self) -> None:
        self._cancel.set()

    def start(self, jobs: Sequence[Job], cfg: Config) -> None:
        self._cancel.clear()
        if self._frozen:
            self._snapshot()
            return
        threading.Thread(target=self._play, args=(list(jobs),), daemon=True).start()

    def _snapshot(self) -> None:
        put = self._queue.put
        put(LogLine("info", "已加载 1 个插件: gallica"))
        put(Queued(2, "u2"))
        put(Resolved(3, "Quatuor à cordes en sol mineur", 100))
        put(PageDone(3, 37, 100, False))
        put(Resolved(4, "Symphonie fantastique, partition d'orchestre", 80))
        put(Packaging(4))
        put(Resolved(5, "Pelléas et Mélisande", 12))
        put(Finished(5, Path("C:/out/Pelleas_btv1b5.zip")))
        put(Failed(6, "代理不可用: proxy unreachable 127.0.0.1:10809", "network"))
        put(Cancelled(7))
        put(LogLine("warning", "第 12 页校验失败, 重试 (3/12)"))
        put(LogLine("error", "文档 6 下载失败: proxy unreachable"))
        put(LogLine("info", "文档 3: 37/100 页完成"))

    def _play(self, jobs: list[Job]) -> None:
        for job in jobs:
            if self._cancel.is_set():
                self._queue.put(Cancelled(job.job_id))
                continue
            self._queue.put(Queued(job.job_id, job.url))
            self._queue.put(Resolved(job.job_id, f"Recueil de partitions n°{job.job_id}", 40))
            for done in range(1, 41):
                if self._cancel.wait(0.05):
                    break
                self._queue.put(PageDone(job.job_id, done, 40, False))
            if self._cancel.is_set():
                self._queue.put(Cancelled(job.job_id))
                continue
            self._queue.put(Packaging(job.job_id))
            self._queue.put(Finished(job.job_id, Path(f"C:/out/doc{job.job_id}.zip")))


class DemoSessions:
    """Accepts any text that mentions a cf_clearance cookie; rejects the rest."""

    def __init__(self) -> None:
        self._hosts: tuple[str, ...] = ()

    def import_curl(self, text: str) -> str:
        if "cf_clearance" not in text:
            raise CookieImportError(
                "没有找到 gallica.bnf.fr 的 Cookie。请先在浏览器里打开该网站并通过验证, 再复制这个请求"
            )
        self._hosts = ("gallica.bnf.fr",)
        return "已导入 gallica.bnf.fr 的 Cookie (3 项)"

    def hosts(self) -> tuple[str, ...]:
        return self._hosts


def spin(root: tk.Misc, rounds: int) -> None:
    for _ in range(rounds):
        root.update()


def settle(root: tk.Misc, ms: int) -> None:
    done = tk.BooleanVar(root, False)
    root.after(ms, lambda: done.set(True))
    root.wait_variable(done)
    spin(root, 10)


def grab(root: tk.Misc, path: Path) -> None:
    """Save the window via PrintWindow so other windows on top cannot leak into the PNG."""
    from PIL import Image

    settle(root, 600)
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    hwnd = user32.GetParent(root.winfo_id())
    width, height = root.winfo_width(), root.winfo_height()
    rect = ctypes.wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    full_w, full_h = rect.right - rect.left, rect.bottom - rect.top
    hdc = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, full_w, full_h)
    gdi32.SelectObject(mem, bmp)
    user32.PrintWindow(hwnd, mem, 2)  # PW_RENDERFULLCONTENT
    info = struct.pack("<IiiHHIIiiII", 40, full_w, -full_h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(full_w * full_h * 4)
    gdi32.GetDIBits(mem, bmp, 0, full_h, buf, info, 0)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(0, hdc)
    image = Image.frombuffer("RGBA", (full_w, full_h), bytes(buf), "raw", "BGRA", 0, 1)
    client_x, client_y = root.winfo_rootx() - rect.left, root.winfo_rooty() - rect.top
    image.convert("RGB").crop((client_x, client_y, client_x + width, client_y + height)).save(path)

def take_shots(root: tk.Tk, window: MainWindow, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    settle(root, 900)
    window.url_text.delete("1.0", "end")  # stray desktop keystrokes must not leak into the shot
    window.url_msg.configure(text="")
    grab(root, out / "gui_idle.png")
    window.url_text.delete("1.0", "end")
    window.url_text.insert("1.0", URLS)
    window.start()
    window.pump.interval_ms = 5
    window.pump.start()
    for _ in range(300):
        root.update()
    grab(root, out / "gui_running.png")
    dialog = window.open_cookie_dialog()
    dialog.text.insert("1.0", "curl 'https://gallica.bnf.fr/' -H 'accept: text/html'")
    dialog.submit()
    grab(dialog, out / "gui_cookie.png")
    dialog.cancel()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shots", type=Path)
    args = parser.parse_args()
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    runner = ScriptedRunner(frozen=args.shots is not None)
    notes = ["配置: retries 超出范围, 已调整为 30"]
    deps = GuiDeps(runner, Config(), lambda cfg: None, notes, DemoSessions())
    window = MainWindow(root, deps)
    if args.shots is None:
        root.mainloop()
        return
    take_shots(root, window, args.shots)
    root.destroy()


if __name__ == "__main__":
    main()
