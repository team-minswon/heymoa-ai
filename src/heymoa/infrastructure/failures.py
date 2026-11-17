"""바깥 HTTP 응답 상태가 다시 시도할 만한 실패인지 가르는 규칙입니다."""

__all__ = ["TRANSIENT_CLIENT_STATUSES", "is_rejection"]

TRANSIENT_CLIENT_STATUSES = frozenset({408, 429})
"""4xx 가운데 기다리면 답이 달라지는 상태입니다."""


def is_rejection(status: int) -> bool:
    """같은 요청을 다시 보내도 같은 답이 오는 거절인지 판정합니다. 5xx 와 408 · 429 는 거절이 아닙니다."""
    return 400 <= status < 500 and status not in TRANSIENT_CLIENT_STATUSES
