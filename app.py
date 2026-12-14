"""Application entry point: bootstrap, dependency wiring and the Tk main loop."""

from __future__ import annotations

import ctypes
import logging
import logging.handlers
import os
import sys
import tkinter as tk
from pathlib import Path
from types import TracebackType

from gui.main_window import GuiDeps, MainWindow
from scandl import config
from scandl.errors import ConfigError, PluginLoadError
from scandl.http import make_client
from scandl.packager import package
from scandl.paths import app_dir, config_path, cookies_path, providers_dir
from scandl.plugin_loader import load_plugins
from scandl.provider import ProviderRegistry
from scandl.providers import archive_org, digital_commonwealth, gallica, hgz, kbr, polona, schott
from scandl.runner import QueueRunner, RunnerDeps
from scandl.sessions import SessionStore
from scandl.types import Config, HttpClient, ProxySetting

_log = logging.getLogger("scandl.app")
_LOG_NAME = "scandl.log"
BUILTIN_PROVIDERS = (
    gallica.PROVIDER,
    schott.PROVIDER,
    kbr.PROVIDER,
    polona.PROVIDER,
    archive_org.PROVIDER,
    hgz.PROVIDER,
    digital_commonwealth.PROVIDER,
)


def _ensure_std_streams() -> None:
    """Windowed PyInstaller builds start with sys.stdout and sys.stderr set to None."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _configure_logging(directory: Path) -> None:
    handler = logging.handlers.RotatingFileHandler(
        directory / _LOG_NAME, maxBytes=1_000_000, backupCount=2, encoding="utf-8", delay=True
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(handler)


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        _log.warning("DPI awareness is unavailable; the UI may look blurry on scaled displays")


def _load_config() -> config.ParsedConfig:
    """Read config.json beside the exe; fall back to the %APPDATA% copy that save() may have used."""
    primary = config_path()
    if primary.exists():
        return config.load(primary)
    try:
        return config.load(config.fallback_path())
    except ConfigError:
        return config.load(primary)


def _save_config(cfg: Config) -> Path:
    return config.save(cfg, config_path())


def _build_registry() -> tuple[ProviderRegistry, list[str]]:
    """Built-in providers first, then drop-in plugins; returns the registry and startup notes."""
    registry = ProviderRegistry()
    for builtin in BUILTIN_PROVIDERS:
        registry.register(builtin)
    notes: list[str] = []
    try:
        loaded = load_plugins(providers_dir())
    except OSError as exc:
        notes.append(f"插件目录不可用，已跳过插件: {exc}")
        return registry, notes
    notes.extend(f"插件加载失败: {err.message}" for err in loaded.errors)
    for provider in loaded.providers:
        try:
            registry.register(provider)
        except PluginLoadError as err:
            notes.append(f"插件加载失败: {err.message}")
    return registry, notes


def _log_tk_exception(
    exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None
) -> None:
    _log.error("unhandled error in a Tk callback", exc_info=(exc_type, exc, tb))


def build_app() -> tuple[tk.Tk, MainWindow]:
    parsed = _load_config()
    registry, notes = _build_registry()
    store = SessionStore(cookies_path())

    def client_for(proxy: ProxySetting, timeout_s: int) -> HttpClient:
        return make_client(proxy, timeout_s, store)

    runner = QueueRunner(RunnerDeps(registry.find, client_for, package))
    startup = [f"配置: {warning}" for warning in parsed.warnings] + notes + list(store.warnings)
    root = tk.Tk()
    root.report_callback_exception = _log_tk_exception
    window = MainWindow(root, GuiDeps(runner, parsed.config, _save_config, startup, store))
    window.log_line("info", f"支持的站点: {', '.join(registry.names())}")
    _log.info("started in %s; providers: %s", app_dir(), ", ".join(registry.names()))
    return root, window


def main() -> None:
    _ensure_std_streams()
    _configure_logging(app_dir())
    _enable_dpi_awareness()
    try:
        root, _window = build_app()
        root.mainloop()
    except Exception:
        _log.exception("fatal error")
        logging.shutdown()
        os._exit(1)
    logging.shutdown()
    os._exit(0)  # a download thread blocked on a socket must not keep the process alive


if __name__ == "__main__":
    main()
