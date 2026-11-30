"""Typed exception hierarchy. `kind` is a short stable machine string used by the GUI."""


class ScanDlError(Exception):
    """Base class for every expected failure."""

    def __init__(self, message: str, kind: str) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind


class ConfigError(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "config")


class UnsupportedUrl(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "unsupported_url")


class ResolveError(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "resolve")


class NetworkError(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "network")


class HttpStatusError(ScanDlError):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message, "http_status")
        self.status = status

    @property
    def blocked(self) -> bool:
        """The site refused this client (Cloudflare block or rate limit); retrying rarely helps."""
        return self.status in (403, 429)


class InvalidPageError(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "invalid_page")


class PackageError(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "package")


class PluginLoadError(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "plugin_load")


class CookieImportError(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "cookie_import")


class DownloadFailed(ScanDlError):
    def __init__(self, message: str) -> None:
        super().__init__(message, "download_failed")
