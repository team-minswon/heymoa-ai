"""분석 결과를 알릴 주소와 실을 토큰을 정합니다."""

from collections.abc import Iterable
from dataclasses import dataclass
from http.client import HTTP_PORT, HTTPS_PORT
from typing import Self
from urllib.parse import urlsplit

__all__ = ["CallbackTarget", "Origin", "TrustedOrigins", "parse_origin"]

_DEFAULT_PORTS = {"http": HTTP_PORT, "https": HTTPS_PORT}

type Origin = tuple[str, str, int]
"""scheme · host · port 입니다. 셋이 같으면 같은 출처입니다."""


def parse_origin(url: str) -> Origin | None:
    """URL 에서 출처를 읽습니다.

    Returns:
        출처로 읽을 수 없으면 None 입니다.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    return scheme, parts.hostname, _DEFAULT_PORTS[scheme] if port is None else port


@dataclass(frozen=True, slots=True)
class CallbackTarget:
    """알릴 주소와 실을 토큰입니다. 신뢰 목록 밖의 주소면 `token` 이 None 입니다."""

    url: str
    token: str | None


@dataclass(frozen=True, slots=True)
class TrustedOrigins:
    """내부 토큰을 실어도 되는 출처들입니다."""

    origins: frozenset[Origin]
    token: str

    @classmethod
    def of(cls, urls: Iterable[str], token: str) -> Self:
        origins = set()
        for url in urls:
            origin = parse_origin(url)
            if origin is None:
                raise ValueError(f"출처로 읽을 수 없는 주소입니다: {url}")
            origins.add(origin)
        if not origins:
            raise ValueError("신뢰할 출처가 하나도 없습니다")
        return cls(frozenset(origins), token)

    def trusts(self, url: str) -> bool:
        """받아도 되는 주소인지 판정합니다."""
        origin = parse_origin(url)
        return origin is not None and origin in self.origins

    def target_for(self, url: str) -> CallbackTarget | None:
        """주소로 보낼 대상을 만듭니다.

        Returns:
            주소를 못 읽으면 None 입니다. 신뢰 목록 밖이면 토큰 없이 보냅니다.
        """
        origin = parse_origin(url)
        if origin is None:
            return None
        return CallbackTarget(url, self.token if origin in self.origins else None)
