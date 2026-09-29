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
        """닫힌 명제만 종료 사유가 있고, RESOLVED 로는 QUESTION 만 닫습니다."""
        if (self is ProposalStatus.OPEN) != (reason is None):
            return False
        return reason is not CloseReason.RESOLVED or kind is ProposalKind.QUESTION


class CloseReason(StrEnum):
    RETRACTED = "RETRACTED"
    RESOLVED = "RESOLVED"


class SelectionChannel(StrEnum):
    """shortlist 가 이 후보를 가장 높게 올린 축입니다.

    세 축 전부를 색인이 잽니다. 이름은 무엇을 재는지를 그대로 말합니다 — 옛 이름
    (`RECENCY`·`KEYWORD`)은 재료가 snapshot 이던 시절의 것이고, 지금 `IDENTIFIER` 는
    후보 근거의 sequence 근접이지 후보가 만들어진 시각이 아닙니다.
    """

    SURFACE = "SURFACE"
    """후보 content 와 현재 배치 텍스트의 trigram 유사도입니다."""

    SEMANTIC = "SEMANTIC"
    """질의 임베딩과 후보 임베딩의 cosine 입니다. 임베딩이 아직 없으면 이 축에 안 섭니다."""

    IDENTIFIER = "IDENTIFIER"
    """후보 근거의 sequence 가 현재 구간에 얼마나 가까운가입니다."""
