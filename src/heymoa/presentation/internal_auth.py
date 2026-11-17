"""server·lab 이 내부 경로에 싣는 `X-Internal-Token` 을 확인합니다."""

import hmac
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

__all__ = [
    "INTERNAL_TOKEN_HEADER",
    "InternalAuth",
    "InternalTokenRejectedError",
]

INTERNAL_TOKEN_HEADER = "X-Internal-Token"  # noqa: S105
"""내부 토큰을 싣는 헤더 이름입니다."""


type RejectionReason = Literal["missing", "mismatch"]

type ReportRejected = Callable[[str, RejectionReason, bool], None]
"""막힌 요청을 보고합니다. 경로 템플릿 · 이유 · 실제로 막았는지를 받습니다."""


class InternalTokenRejectedError(Exception):
    """토큰이 없거나 틀려서 막았습니다."""


def _ignore(route: str, reason: RejectionReason, blocked: bool) -> None:
    return None


@dataclass(frozen=True, slots=True)
class InternalAuth:
    """내부 호출자를 확인하는 설정과 판정입니다."""

    token: str = ""
    """기대하는 토큰입니다. 비어 있으면 어떤 요청도 통과하지 못합니다."""

    enforced: bool = False
    """기존 경로까지 막는지 나타냅니다."""

    report_rejected: ReportRejected = _ignore

    def find_rejection(self, provided: str | None) -> RejectionReason | None:
        """토큰이 통과하지 못하는 이유를 찾습니다.

        Returns:
            통과하면 None 입니다.
        """
        if not provided:
            return "missing"
        if not self.token or not hmac.compare_digest(provided.encode(), self.token.encode()):
            return "mismatch"
        return None
