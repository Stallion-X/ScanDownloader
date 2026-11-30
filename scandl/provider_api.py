"""Public plugin API. A plugin is a .py file in providers/ defining PROVIDER or register().

    from scandl.provider_api import BaseProvider
    from scandl.types import Document, HttpClient, Page

    class Example(BaseProvider):
        name = "example"
        def matches(self, url: str) -> bool:
            return url.startswith("https://example.org/")
        def resolve(self, url: str, http: HttpClient) -> Document:
            pages = (Page(1, "1", "https://example.org/p1.jpg"),)
            return Document(self.name, "id1", "Title", url, pages)
    PROVIDER = Example()
"""

from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from scandl import jpeg
from scandl.types import Document, HttpClient


@runtime_checkable
class Provider(Protocol):
    name: str

    def matches(self, url: str) -> bool: ...

    def resolve(self, url: str, http: HttpClient) -> Document: ...

    def validate_page(self, data: bytes) -> bool: ...


class BaseProvider(ABC):
    """Subclasses set `name` and implement matches/resolve."""

    name: str

    @abstractmethod
    def matches(self, url: str) -> bool: ...

    @abstractmethod
    def resolve(self, url: str, http: HttpClient) -> Document: ...

    def validate_page(self, data: bytes) -> bool:
        return jpeg.is_valid_jpeg(data)


__all__ = ["BaseProvider", "Provider"]
