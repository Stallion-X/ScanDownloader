"""ProviderRegistry: ordered provider lookup by URL. Registration order is priority."""

import logging

from scandl.errors import PluginLoadError, UnsupportedUrl
from scandl.provider_api import Provider

_log = logging.getLogger("scandl.registry")


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: list[Provider] = []

    def register(self, provider: Provider) -> None:
        name = getattr(provider, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise PluginLoadError("provider has an empty or non-string name")
        if name in self.names():
            raise PluginLoadError(f"duplicate provider name: {name!r}")
        self._providers.append(provider)

    def names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self._providers)

    def find(self, url: str) -> Provider:
        if not isinstance(url, str) or not url.strip():
            raise UnsupportedUrl("empty URL")
        text = url.strip()
        if any(ch.isspace() for ch in text):
            raise UnsupportedUrl(f"malformed URL (contains whitespace): {text!r}")
        for provider in self._providers:
            if self._matches(provider, text):
                return provider
        raise UnsupportedUrl(f"no provider supports this URL: {text}")

    @staticmethod
    def _matches(provider: Provider, url: str) -> bool:
        try:
            return bool(provider.matches(url))
        except Exception:  # plugin code is untrusted; isolate and log
            _log.warning("provider %r failed in matches(); skipped", provider.name, exc_info=True)
            return False
