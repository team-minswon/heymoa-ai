from enum import StrEnum

__all__ = ["CloseReason", "ProposalKind", "ProposalStatus", "SelectionChannel"]


class ProposalKind(StrEnum):
    AGENDA = "AGENDA"
    DECISION = "DECISION"
    ACTION_ITEM = "ACTION_ITEM"
    ISSUE = "ISSUE"
    QUESTION = "QUESTION"
    STATUS_REPORT = "STATUS_REPORT"
    INSIGHT = "INSIGHT"


class ProposalStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"

    def accepts_close_reason(self, reason: "CloseReason | None", kind: ProposalKind) -> bool:
        """이 상태와 종료 사유가 맞는지 판정합니다. 닫힌 명제만 종료 사유가 있고, `RESOLVED` 로는 `QUESTION` 만 닫습니다."""
        if (self is ProposalStatus.OPEN) != (reason is None):
            return False
        return reason is not CloseReason.RESOLVED or kind is ProposalKind.QUESTION


class CloseReason(StrEnum):
    RETRACTED = "RETRACTED"
    RESOLVED = "RESOLVED"


class SelectionChannel(StrEnum):
    """shortlist 가 이 후보를 가장 높게 올린 축입니다."""

    SURFACE = "SURFACE"
    """후보 content 와 현재 배치 텍스트의 trigram 유사도입니다."""

    SEMANTIC = "SEMANTIC"
    """질의 임베딩과 후보 임베딩의 cosine 입니다. 임베딩이 아직 없으면 이 축에 서지 않습니다."""

    IDENTIFIER = "IDENTIFIER"
    """후보 근거의 sequence 가 현재 구간에 얼마나 가까운지입니다."""
