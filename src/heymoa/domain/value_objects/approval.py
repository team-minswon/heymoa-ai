from dataclasses import dataclass
from enum import StrEnum

__all__ = ["ApprovalDecision", "ApprovalRequest"]


class ApprovalDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    """대기 시간이 지난 것도 거절입니다."""


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    approval_id: str
    tool_call_id: str
    tool: str
    summary: str | None = None

    def __post_init__(self) -> None:
        if not (self.approval_id and self.tool_call_id and self.tool):
            raise ValueError("승인 요청에 빈 식별자가 있습니다")
