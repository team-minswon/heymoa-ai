from dataclasses import dataclass
from enum import StrEnum

__all__ = ["ApprovalDecision", "ApprovalRequest"]


class ApprovalDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    """타임아웃 만료가 여기 포함됩니다. 오류가 아닙니다."""


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    approval_id: str
    tool_call_id: str
    tool: str
    summary: str | None = None
