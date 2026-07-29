from dataclasses import dataclass
from http.client import HTTP_PORT, HTTPS_PORT
from typing import Self
from urllib.parse import urlsplit

__all__ = ["Origin"]

ALLOWED_SCHEMES = {"http": HTTP_PORT, "https": HTTPS_PORT}
"""callback으로 받을 수 있는 scheme과 그 기본 포트입니다."""


@dataclass(frozen=True, slots=True)
class Origin:
    scheme: str
    host: str
    port: int

    @classmethod
    def parse(cls, url: str) -> Self | None:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme not in ALLOWED_SCHEMES or not parts.hostname:
            return None
        try:
            port = parts.port
        except ValueError:
            return None
        # 생략됐을 때만 기본값을 넣습니다. `port or 80`으로 채우면 명시된 `:0`을 삼킵니다.
        return cls(scheme, parts.hostname, ALLOWED_SCHEMES[scheme] if port is None else port)

    def matches(self, url: str) -> bool:
        return self == Origin.parse(url)
