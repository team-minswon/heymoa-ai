"""server·lab 이 내부 경로에 싣는 `X-Internal-Token` 을 확인합니다.

검색 경로는 항상 막고, 기존 경로는 설정을 켰을 때만 막습니다. 꺼져 있는 동안에도 통과하지 못했을
요청을 보고합니다 — 그 수가 0 이 된 것을 보고 켭니다. 먼저 켜면 채팅이 전부 401 이 됩니다
(docs `contracts/server-ai.md` §4).
"""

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
"""헤더 이름입니다(시크릿 값이 아닙니다). ai → server 방향과 같은 헤더입니다."""


type RejectionReason = Literal["missing", "mismatch"]

type ReportRejected = Callable[[str, RejectionReason, bool], None]
"""경로 템플릿·이유·막았는지를 받습니다."""


class InternalTokenRejectedError(Exception):
    """토큰이 없거나 틀려서 막았습니다."""


def _ignore(route: str, reason: RejectionReason, blocked: bool) -> None:
    return None


@dataclass(frozen=True, slots=True)
class InternalAuth:
    """호출자 확인의 설정과 판정입니다. 막는 자리는 `presentation/dependencies.py` 입니다."""

    token: str = ""
    """비어 있으면 어떤 요청도 통과하지 못합니다. 설정 누락이 인증 우회가 되지 않게 합니다."""

    enforced: bool = False
    """기존 경로를 막는지입니다. server·lab 이 헤더를 싣기 전에는 끕니다."""

    report_rejected: ReportRejected = _ignore

    def find_rejection(self, provided: str | None) -> RejectionReason | None:
        """통과하지 못하는 이유입니다. 통과하면 None 입니다."""
        if not provided:
            return "missing"
        if not self.token or not hmac.compare_digest(provided.encode(), self.token.encode()):
            return "mismatch"
        return None
