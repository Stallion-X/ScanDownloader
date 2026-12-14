"""GUI behaviour against a fake Runner, driving the real Tk widgets."""

from __future__ import annotations

import queue
import tkinter as tk
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from gui.main_window import GuiDeps, MainWindow
from scandl.errors import CookieImportError
from scandl.types import (
    Cancelled, Config, EngineEvent, Failed, Finished, Job, LogLine, Packaging, PageDone,
    Queued, Resolved,
)


class FakeRunner:
    def __init__(self) -> None:
        self.q: queue.Queue[EngineEvent] = queue.Queue()
        self.started: list[tuple[list[Job], Config]] = []
        self.cancels = 0

    def start(self, jobs: Sequence[Job], cfg: Config) -> None:
        self.started.append((list(jobs), cfg))

    def cancel(self) -> None:
        self.cancels += 1

    def events(self) -> queue.Queue[EngineEvent]:
        return self.q


class FakeSessions:
    """Accepts text containing 'curl'; anything else is rejected like the real parser."""

    def __init__(self) -> None:
        self.imported: list[str] = []

    def import_curl(self, text: str) -> str:
        if "curl" not in text:
            raise CookieImportError("没有找到 curl 命令")
        self.imported.append(text)
        return "已导入 gallica.bnf.fr 的 Cookie (2 项)"

    def hosts(self) -> tuple[str, ...]:
        return ("gallica.bnf.fr",) if self.imported else ()


class Rig:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.runner = FakeRunner()
        self.sessions = FakeSessions()
        self.saved: list[Config] = []
        deps = GuiDeps(self.runner, Config(), self.saved.append, ["startup note"], self.sessions)
        self.win = MainWindow(root, deps)
        self.win.pump.interval_ms = 1
        self.win.pump.start()

    def pump(self, until_idle: bool = True, rounds: int = 20000) -> None:
        for _ in range(rounds):
            self.root.update()
            if until_idle and self.runner.q.empty():
                self.root.update()
                return

    def run_jobs(self, urls: str) -> list[Job]:
        self.win.url_text.insert("1.0", urls)
        self.win.start()
        return self.runner.started[-1][0]


@pytest.fixture
def rig() -> Iterator[Rig]:
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk cannot create a root window here: {exc}")
    root.withdraw()
    r = Rig(root)
    yield r
    try:
        r.win.pump.stop()
        root.destroy()
    except tk.TclError:
        pass  # test already closed the window


def test_events_map_to_row_states(rig: Rig) -> None:
    jobs = rig.run_jobs("u1\nu2\nu3\nu4\nu5\nu6\nu7\n")
    ids = [j.job_id for j in jobs]
    put = rig.runner.q.put
    put(Queued(ids[0], "u1"))
    put(Resolved(ids[1], "Titre Deux", 100))
    put(PageDone(ids[1], 37, 100, False))
    put(Resolved(ids[2], "Titre Trois", 10))
    put(Packaging(ids[2]))
    put(Finished(ids[3], Path("out.zip")))
    put(Failed(ids[4], "boom", "network"))
    put(Cancelled(ids[5]))
    rig.pump()
    row = rig.win.queue.row_values
    assert row(ids[0])[1:] == ("排队中", "")
    assert row(ids[1]) == ("Titre Deux", "下载中", "37/100  37%")
    assert row(ids[2])[0] == "Titre Trois" and row(ids[2])[1] == "打包中"
    assert row(ids[3])[1] == "完成"
    assert "失败" in row(ids[4])[1] and "boom" in row(ids[4])[1]
    assert row(ids[5])[1] == "已取消"
    assert row(ids[6])[1] != "完成"
    log = rig.win.log.contents()
    assert "boom" in log and "out.zip" in log


def test_burst_drains_over_ticks_and_stays_responsive(rig: Rig) -> None:
    jobs = rig.run_jobs("u1")
    job_id = jobs[0].job_id
    for done in range(1, 701):
        rig.runner.q.put(PageDone(job_id, done, 700, False))
    rig.root.update()
    rig.win.pump.stop()
    rig.win.pump.start()
    ticks = 0
    while not rig.runner.q.empty() and ticks < 200:
        rig.root.update()
        ticks += 1
    rig.pump()
    assert rig.win.queue.row_values(job_id)[2] == "700/700  100%"
    assert ticks >= 2, "burst should take more than one tick"
    rig.win.cancel()
    assert rig.runner.cancels == 1


def test_empty_input_shows_message_and_does_not_start(rig: Rig) -> None:
    rig.win.url_text.insert("1.0", "  \n\n \n")
    rig.win.start()
    assert rig.win.url_msg.cget("text")
    assert rig.runner.started == []
    assert str(rig.win.start_btn.cget("state")) == "normal"


def test_invalid_settings_show_field_error_and_do_not_start(rig: Rig) -> None:
    rig.win.settings._ints["retries"].set("abc")
    rig.win.url_text.insert("1.0", "u1")
    rig.win.start()
    assert rig.win.settings_msg.cget("text")
    assert rig.runner.started == []
    rig.win.settings._ints["retries"].set("5")
    rig.win.settings._ints["page"].set("999")
    rig.win.start()
    assert rig.runner.started == []


def test_start_passes_jobs_and_form_config(rig: Rig) -> None:
    rig.win.settings._ints["page"].set("7")
    jobs = rig.run_jobs("a\n\n  b  \n")
    assert [(j.url, j.name) for j in jobs] == [("a", None), ("b", None)]
    assert jobs[1].job_id > jobs[0].job_id
    cfg = rig.runner.started[0][1]
    assert cfg.page_workers == 7
    assert str(rig.win.start_btn.cget("state")) == "disabled"
    assert str(rig.win.cancel_btn.cget("state")) == "normal"
    panel = rig.win.settings
    locked = (panel.dir_entry, panel.browse_btn, panel.keep_check, panel.resume_check,
              panel.lossless_check, panel.original_check)
    for widget in locked:
        assert str(widget.cget("state")) == "disabled"
    rig.win.start()
    assert len(rig.runner.started) == 1


def test_image_version_checkboxes_reach_the_config(rig: Rig) -> None:
    rig.run_jobs("a")
    assert rig.runner.started[0][1].lossless is False and rig.runner.started[0][1].original is False
    rig.win.settings._lossless.set(True)
    rig.win.settings._original.set(True)
    assert rig.win.settings.read().lossless is True and rig.win.settings.read().original is True


def test_start_reenabled_only_after_all_terminal(rig: Rig) -> None:
    jobs = rig.run_jobs("a\nb")
    a, b = jobs[0].job_id, jobs[1].job_id
    rig.runner.q.put(Finished(a, Path("a.zip")))
    rig.pump()
    assert str(rig.win.start_btn.cget("state")) == "disabled"
    rig.win.cancel()
    assert rig.runner.cancels == 1
    assert rig.win.queue.row_values(b)[1] == "取消中..."
    rig.runner.q.put(Cancelled(b))
    rig.pump()
    assert str(rig.win.start_btn.cget("state")) == "normal"
    assert str(rig.win.cancel_btn.cget("state")) == "disabled"


def test_handler_error_does_not_kill_pump(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs = rig.run_jobs("a")

    def explode(_event: EngineEvent) -> None:
        raise RuntimeError("handler bug")

    monkeypatch.setattr(rig.win.queue, "apply", explode)
    rig.runner.q.put(Queued(jobs[0].job_id, "a"))
    rig.runner.q.put(LogLine("info", "still alive"))
    rig.pump()
    log = rig.win.log.contents()
    assert "handler bug" in log
    assert "still alive" in log


SECRET_CURL = "curl 'https://gallica.bnf.fr/x' -b 'cf_clearance=SECRET123'"


def test_cookie_import_during_run_closes_dialog_and_logs_status(rig: Rig) -> None:
    assert rig.win.hosts_label.cget("text") == "未导入"
    rig.run_jobs("u1")
    assert rig.win.cookie_btn.instate(["!disabled"])
    dialog = rig.win.open_cookie_dialog()
    rig.root.update()
    assert rig.root.grab_current() is dialog
    dialog.text.insert("1.0", SECRET_CURL)
    dialog.import_btn.invoke()
    rig.root.update()
    assert rig.sessions.imported == [SECRET_CURL]
    assert not dialog.winfo_exists()
    assert rig.root.grab_current() is None
    log = rig.win.log.contents()
    assert "已导入 gallica.bnf.fr 的 Cookie" in log and "SECRET123" not in log
    assert rig.win.hosts_label.cget("text") == "已导入: gallica.bnf.fr"


def test_cookie_import_error_shows_inline_and_stays_open(rig: Rig) -> None:
    dialog = rig.win.open_cookie_dialog()
    dialog.text.insert("1.0", "not a command")
    dialog.import_btn.invoke()
    rig.root.update()
    assert dialog.winfo_exists()
    assert dialog.error_msg.cget("text") == "没有找到 curl 命令"
    assert rig.root.grab_current() is dialog
    assert rig.win.hosts_label.cget("text") == "未导入"
    dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))  # the title-bar close button
    rig.root.update()
    assert not dialog.winfo_exists()
    assert rig.sessions.imported == []


def test_close_saves_cancels_and_destroys(rig: Rig) -> None:
    rig.win.settings._ints["retries"].set("oops")
    rig.win.close()
    assert len(rig.saved) == 1 and rig.runner.cancels == 1
    with pytest.raises(tk.TclError):
        rig.root.winfo_children()

