"""분석 결과를 어디로, 무엇을 실어 알릴지 정합니다."""

from collections.abc import Iterable
from dataclasses import dataclass
from http.client import HTTP_PORT, HTTPS_PORT
from typing import Self
from urllib.parse import urlsplit

__all__ = ["CallbackTarget", "Origin", "TrustedOrigins", "parse_origin"]

_DEFAULT_PORTS = {"http": HTTP_PORT, "https": HTTPS_PORT}

type Origin = tuple[str, str, int]
"""scheme · host · port입니다. 셋이 같으면 같은 출처입니다."""


def parse_origin(url: str) -> Origin | None:
    """출처로 읽을 수 없으면 None입니다."""
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in _DEFAULT_PORTS or not parts.hostname:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    # 생략됐을 때만 기본값을 넣습니다. `port or 80`으로 채우면 명시된 `:0`을 삼킵니다.
    return scheme, parts.hostname, _DEFAULT_PORTS[scheme] if port is None else port


@dataclass(frozen=True, slots=True)
class CallbackTarget:
    """알릴 주소입니다. `token`이 없으면 신뢰 목록 밖이라 싣지 않은 것입니다."""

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
        """받아도 되는 주소인가.

        **여기서 안 막으면 회의 요약이 임의 서버로 발송됩니다.** 토큰을 안 싣는 것으로는
        모자랍니다. 내용 자체가 나가기 때문입니다.
        """
        origin = parse_origin(url)
        return origin is not None and origin in self.origins

    def target_for(self, url: str) -> CallbackTarget | None:
        """주소를 못 읽으면 None입니다. 읽히기만 하면 토큰 없이라도 보냅니다.

        받을지 말지는 `trusts`가 정합니다. 이 메서드는 받기로 한 것을 어떻게 보낼지만
        봅니다. 신뢰 목록이 설정에서 어긋나도 알림이 통째로 끊기지는 않게 둡니다.
        """
        origin = parse_origin(url)
        if origin is None:
            return None
        return CallbackTarget(url, self.token if origin in self.origins else None)
