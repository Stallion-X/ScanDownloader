"""Config parsing (raw JSON -> typed Config) and atomic persistence."""

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TypeVar

from scandl.errors import ConfigError
from scandl.types import Config, OutputFormat, ProxyMode, ProxySetting

_E = TypeVar("_E", bound=Enum)

PAGE_WORKERS_RANGE = (1, 16)
DOC_WORKERS_RANGE = (1, 6)
RETRIES_RANGE = (0, 30)
TIMEOUT_RANGE = (5, 600)


@dataclass(frozen=True, slots=True)
class ParsedConfig:
    config: Config
    warnings: tuple[str, ...]


class _Reader:
    """Reads typed fields from a raw mapping, collecting a warning per bad field."""

    def __init__(self, raw: Mapping[str, object]) -> None:
        self._raw = raw
        self.warnings: list[str] = []

    def _get(self, key: str) -> object | None:
        if key not in self._raw:
            self.warnings.append(f"{key}: missing, using default")
            return None
        return self._raw[key]

    def int_range(self, key: str, bounds: tuple[int, int], default: int) -> int:
        value = self._get(key)
        if value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            self.warnings.append(f"{key}: expected integer, using default {default}")
            return default
        clamped = min(max(value, bounds[0]), bounds[1])
        if clamped != value:
            self.warnings.append(f"{key}: {value} out of range, clamped to {clamped}")
        return clamped

    def boolean(self, key: str, default: bool) -> bool:
        value = self._get(key)
        if value is None:
            return default
        if not isinstance(value, bool):
            self.warnings.append(f"{key}: expected boolean, using default {default}")
            return default
        return value

    def text(self, key: str, default: str) -> str:
        value = self._get(key)
        if value is None:
            return default
        if not isinstance(value, str) or not value.strip():
            self.warnings.append(f"{key}: expected non-empty string, using default")
            return default
        return value

    def enum(self, key: str, kind: type[_E], default: _E) -> _E:
        value = self._get(key)
        if value is None:
            return default
        if isinstance(value, str) and value in kind.__members__:
            return kind[value]
        self.warnings.append(f"{key}: unknown value {value!r}, using default {default.name}")
        return default

    def proxy(self, default: ProxySetting) -> ProxySetting:
        value = self._get("proxy")
        if value is None:
            return default
        if not isinstance(value, Mapping):
            self.warnings.append("proxy: expected object, using default")
            return default
        sub = _Reader(value)
        mode = sub.enum("mode", ProxyMode, default.mode)
        url = sub.text("url", default.url)
        self.warnings.extend(f"proxy.{w}" for w in sub.warnings)
        return ProxySetting(mode, url)


def parse_config(raw: Mapping[str, object]) -> ParsedConfig:
    """Parse untrusted raw values; bad fields fall back to defaults with a warning."""
    d = Config()
    r = _Reader(raw)
    out_dir = r.text("output_dir", str(d.output_dir))
    config = Config(
        output_dir=Path(out_dir),
        proxy=r.proxy(d.proxy),
        page_workers=r.int_range("page_workers", PAGE_WORKERS_RANGE, d.page_workers),
        doc_workers=r.int_range("doc_workers", DOC_WORKERS_RANGE, d.doc_workers),
        retries=r.int_range("retries", RETRIES_RANGE, d.retries),
        timeout_s=r.int_range("timeout_s", TIMEOUT_RANGE, d.timeout_s),
        fmt=r.enum("fmt", OutputFormat, d.fmt),
        keep_pages=r.boolean("keep_pages", d.keep_pages),
        resume=r.boolean("resume", d.resume),
        name_template=r.text("name_template", d.name_template),
        lossless=r.boolean("lossless", d.lossless),
        original=r.boolean("original", d.original),
    )
    return ParsedConfig(config, tuple(r.warnings))


def to_raw(config: Config) -> dict[str, object]:
    return {
        "output_dir": str(config.output_dir),
        "proxy": {"mode": config.proxy.mode.name, "url": config.proxy.url},
        "page_workers": config.page_workers,
        "doc_workers": config.doc_workers,
        "retries": config.retries,
        "timeout_s": config.timeout_s,
        "fmt": config.fmt.name,
        "keep_pages": config.keep_pages,
        "resume": config.resume,
        "name_template": config.name_template,
        "lossless": config.lossless,
        "original": config.original,
    }


def load(path: Path) -> ParsedConfig:
    """Read config JSON. Missing file -> defaults; corrupt file -> defaults + warning."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ParsedConfig(Config(), ())
    except OSError as exc:
        return ParsedConfig(Config(), (f"cannot read {path}: {exc}",))
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        return ParsedConfig(Config(), (f"corrupt config {path}: {exc}",))
    if not isinstance(raw, dict):
        return ParsedConfig(Config(), (f"config {path}: top level is not an object",))
    return parse_config(raw)


def write_atomic(text: str, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except OSError:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def fallback_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise ConfigError("APPDATA is not set; cannot use fallback config location")
    return Path(appdata) / "ScanDownloader" / "config.json"


def save(config: Config, path: Path) -> Path:
    """Atomically write config; fall back to %APPDATA% if path is unwritable.

    Returns the path actually written.
    """
    text = json.dumps(to_raw(config), indent=2, ensure_ascii=False)
    try:
        write_atomic(text, path)
        return path
    except OSError:
        pass
    alt = fallback_path()
    try:
        write_atomic(text, alt)
    except OSError as exc:
        raise ConfigError(f"cannot save config to {path} or {alt}: {exc}") from exc
    return alt
