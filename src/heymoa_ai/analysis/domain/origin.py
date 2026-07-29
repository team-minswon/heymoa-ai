"""origin 비교. callback URL이 신뢰 origin인지 판단하는 **한 곳**입니다.

`urllib`만 씁니다 — heymoa-server도 HTTP도 모르는 순수 규칙이라 domain에 있습니다.

토큰을 실을지(notifier)와 요청을 받을지(검증)가 같은 판단을 써야 합니다. 두 벌로 두면
한쪽만 정규화가 어긋나 검증은 통과했는데 토큰이 안 실리는 식으로 갈립니다.
"""

from urllib.parse import urlsplit

__all__ = ["same_origin"]

_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str | None, int | None] | None:
    """scheme·host·port로 정규화합니다. 경로는 안 봅니다 — callback 경로는 analysisId로 바뀝니다.

    함정 둘이 있습니다. `netloc`을 그대로 비교하면 `host`와 `host:443`이 달라지고,
    포트를 `port or 기본값`으로 채우면 명시된 `:0`을 삼켜 `http://server:0`을
    `http://server`와 같다고 봅니다. 그래서 **생략됐을 때만** 기본값을 넣습니다.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    try:
        port = parts.port
    except ValueError:
        # 포트가 숫자가 아니면(`http://x:abc`) `parts.port`가 터집니다. 여기서 안 잡으면
        # 요청이 준 callbackUrl 하나로 접수가 500이 됩니다 — 400으로 거절할 자리입니다.
        return None
    return (scheme, parts.hostname, _DEFAULT_PORTS.get(scheme) if port is None else port)


def same_origin(a: str, b: str) -> bool:
    """두 URL이 scheme·host·port 기준으로 같은 origin인가. 어느 쪽이든 파싱 불가면 False입니다."""
    origin_a = _origin(a)
    return origin_a is not None and origin_a == _origin(b)
