from dataclasses import dataclass
from typing import Self
from urllib.parse import urlsplit

__all__ = ["Origin"]

_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True, slots=True)
class Origin:
    scheme: str
    host: str | None
    port: int | None

    @classmethod
    def parse(cls, url: str) -> Self | None:
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        try:
            port = parts.port
        except ValueError:
            return None
        # 생략됐을 때만 기본값을 넣습니다. `port or 80`으로 채우면 명시된 `:0`을 삼킵니다.
        resolved = _DEFAULT_PORTS.get(scheme) if port is None else port
        return cls(scheme=scheme, host=parts.hostname, port=resolved)

    def matches(self, url: str) -> bool:
        return self == Origin.parse(url)
