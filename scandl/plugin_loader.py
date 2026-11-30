"""Drop-in plugin loading: every top-level `*.py` in the providers folder is isolated."""

import importlib.util
import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

from scandl.errors import PluginLoadError
from scandl.plugin_readme import write_readme_if_missing
from scandl.provider_api import Provider

_log = logging.getLogger("scandl.plugins")


@dataclass(frozen=True)
class PluginLoadResult:
    providers: tuple[Provider, ...]
    errors: tuple[PluginLoadError, ...]


def load_plugins(directory: Path) -> PluginLoadResult:
    directory.mkdir(parents=True, exist_ok=True)
    write_readme_if_missing(directory)
    providers: list[Provider] = []
    errors: list[PluginLoadError] = []
    seen: dict[str, str] = {}
    for path in sorted(directory.glob("*.py"), key=lambda p: p.name):
        if path.name.startswith("_") or not path.is_file():
            continue
        try:
            provider = _load_one(path)
            first = seen.get(provider.name)
            if first is not None:
                raise PluginLoadError(
                    f"{path.name}: duplicate provider name {provider.name!r} (already from {first})"
                )
        except PluginLoadError as exc:
            _log.error("plugin %s rejected: %s", path.name, exc.message)
            errors.append(exc)
            continue
        seen[provider.name] = path.name
        providers.append(provider)
    return PluginLoadResult(tuple(providers), tuple(errors))


def _load_one(path: Path) -> Provider:
    module = _import_file(path)
    return _extract_provider(module, path.name)


def _import_file(path: Path) -> ModuleType:
    module_name = f"scandl_plugin_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise PluginLoadError(f"{path.name}: cannot create an import spec")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as exc:  # untrusted plugin code, incl. sys.exit()
        sys.modules.pop(module_name, None)
        _log.error("plugin %s failed to import", path.name, exc_info=True)
        raise PluginLoadError(f"{path.name}: import failed: {type(exc).__name__}: {exc}") from exc
    return module


def _extract_provider(module: ModuleType, filename: str) -> Provider:
    obj = getattr(module, "PROVIDER", None)
    if obj is None:
        factory = getattr(module, "register", None)
        if factory is None:
            raise PluginLoadError(f"{filename}: defines neither PROVIDER nor register()")
        if not callable(factory):
            raise PluginLoadError(f"{filename}: register is not callable")
        try:
            obj = factory()
        except (Exception, SystemExit) as exc:  # untrusted plugin code
            _log.error("plugin %s register() failed", filename, exc_info=True)
            raise PluginLoadError(
                f"{filename}: register() failed: {type(exc).__name__}: {exc}"
            ) from exc
    if not isinstance(obj, Provider):
        raise PluginLoadError(
            f"{filename}: object of type {type(obj).__name__} does not implement the Provider protocol"
        )
    name = obj.name
    if not isinstance(name, str) or not name.strip():
        raise PluginLoadError(f"{filename}: provider name must be a non-empty string")
    return obj
