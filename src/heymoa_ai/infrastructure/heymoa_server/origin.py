"""heymoa-server origin 비교. callback URL이 신뢰 origin인지 판단하는 한 곳입니다.

**토큰을 실을지(notifier)와 요청을 받을지(요청 검증)가 같은 판단을 써야 합니다.** 두 벌로
두면 한쪽만 정규화가 어긋나 — 예컨대 요청 검증은 통과시켰는데 notifier는 다른 origin으로 봐
토큰을 떼는 — 식으로 갈립니다.
"""

from urllib.parse import urlsplit

__all__ = ["same_origin"]

_DEFAULT_PORTS = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str | None, int | None] | None:
    """scheme·host·port로 정규화합니다. 경로·쿼리는 안 봅니다 — callback 경로는 analysisId로 바뀝니다.

    `netloc` 문자열을 그대로 비교하면 HTTP 기준 같은 origin(`host`와 `host:443`, 호스트
    대소문자)도 다르다고 봅니다. `hostname`은 urlsplit이 소문자로 주고, 포트는 **생략됐을
    때만**(`None`) scheme 기본값(80/443)으로 채웁니다 — `port or 기본값`은 명시된 `:0`도
    삼켜서 `http://server:0`을 `http://server`와 같은 origin으로 오판합니다.

    포트가 숫자가 아니거나 범위 밖이면 `.port`가 ValueError를 던집니다. 그대로 새면 라우트가
    400 대신 500을 내므로, 파싱 불가 URL은 `None`(어떤 origin과도 안 같음)으로 좁힙니다.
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
