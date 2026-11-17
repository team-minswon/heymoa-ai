from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

__all__ = ["ApprovalDecision", "ApprovalRequestVo", "ApprovalResolutionVo"]


class ApprovalDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class ApprovalRequestVo:
    approval_id: str
    tool_call_id: str
    tool: str
    summary: str | None = None
    card: Mapping[str, Any] | None = None
    """승인 카드의 구조(제목·대상·경고·줄·본문)입니다. 없으면 `summary` 한 줄로 묻습니다."""

    def __post_init__(self) -> None:
        if not (self.approval_id and self.tool_call_id and self.tool):
            raise ValueError("승인 요청에 빈 식별자가 있습니다")


@dataclass(frozen=True, slots=True)
class ApprovalResolutionVo:
    """사람이 답한 승인 결정과 그 승인의 id 입니다."""

    approval_id: str
    decision: ApprovalDecision

    def __post_init__(self) -> None:
        if not self.approval_id:
            raise ValueError("승인 결정에 approval_id가 없습니다")
