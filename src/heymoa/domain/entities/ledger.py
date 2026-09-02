"""회의 중에 쌓인 후보 원장입니다. 분석의 **보조 입력**이고 정본은 전사입니다.

원장이 없거나 이 회의의 것이 아니면 분석은 전사만으로 갑니다. 원장 때문에 분석이 실패하지
않습니다 — 이 파일의 판정이 전부 `bool`인 이유입니다.
"""

from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = ["CandidateLedger", "LedgerCandidate", "LedgerEvidence", "LedgerRejection"]

MAX_CONTENT_CODE_POINTS = 500
"""계약이 정한 값이고 여기가 그 사본입니다 (APP-452 `spec.md`)."""


class LedgerRejection(StrEnum):
    """원장을 통째로 안 쓰는 사유입니다.

    **값을 늘리지 않습니다.** 지표에 그대로 실리는 축이라 종류가 늘면 세는 쪽이 못 따라갑니다.
    어느 후보가 걸렸는지는 로그가 아니라 재현으로 찾습니다 — 본문은 전사이고 개인정보입니다.
    """

    MISSING_FIELD = "MISSING_FIELD"
    MALFORMED_FIELD = "MALFORMED_FIELD"
    UNKNOWN_SEGMENT = "UNKNOWN_SEGMENT"
    STATE_MISMATCH = "STATE_MISMATCH"
    FIELD_OUT_OF_RANGE = "FIELD_OUT_OF_RANGE"


@dataclass(frozen=True, slots=True)
class LedgerEvidence:
    """후보가 나온 전사 세그먼트입니다."""

    segment_id: str
    sequence: int
    role: CitationRole


@dataclass(frozen=True, slots=True)
class LedgerCandidate:
    """회의 중에 판정한 항목 하나입니다. **사람이 승인한 지식이 아니라 AI 가설입니다.**"""

    candidate_id: str
    revision: int
    kind: ProposalKind
    status: ProposalStatus
    close_reason: CloseReason | None
    content: str
    evidence: tuple[LedgerEvidence, ...] = ()

    @property
    def settled(self) -> bool:
        """상태와 사유가 짝이 맞는가. 열려 있으면 사유가 없고 닫혔으면 있어야 합니다.

        `RESOLVED`는 `QUESTION`에만 허용합니다 — 계약이 그렇게 정했고(APP-452), 그것을
        어긴 원장은 다른 서비스가 만든 것이거나 우리가 모르는 규칙으로 만들어진 것입니다.
        """
        if (self.close_reason is None) != (self.status is ProposalStatus.OPEN):
            return False
        resolved = self.close_reason is CloseReason.RESOLVED
        return not resolved or self.kind is ProposalKind.QUESTION

    @property
    def in_range(self) -> bool:
        """값이 계약이 정한 범위 안인가. **발행 스키마가 엄격해도 런타임은 관대해서**
        여기서 한 번 더 봅니다. 어기면 거절이 아니라 원장 전체를 안 씁니다."""
        return (
            self.revision >= 1
            and bool(self.content)
            and len(self.content) <= MAX_CONTENT_CODE_POINTS
        )


@dataclass(frozen=True, slots=True)
class CandidateLedger:
    candidates: tuple[LedgerCandidate, ...]

    snapshot_key: str | None = None
    """어느 원장을 받았는지 되짚는 값입니다. 같은 분석을 다시 재현할 때 씁니다."""

    def rejection(self, segment_ids: Collection[str]) -> LedgerRejection | None:
        """이 전사와 **함께 쓸 수 없다면 그 사유**를, 쓸 수 있으면 `None`을 냅니다.

        하나라도 어긋나면 원장 전체를 안 씁니다. 일부만 믿으면 어느 항목이 검토된 것인지가
        모호해지고, 그 모호함은 사용자에게 설명할 수 없습니다.

        **거절이 아니라 격리입니다.** 요청은 그대로 202이고 분석은 전사만으로 갑니다.
        """
        known = set(segment_ids)
        for candidate in self.candidates:
            if not candidate.settled:
                return LedgerRejection.STATE_MISMATCH
            if not candidate.in_range:
                return LedgerRejection.FIELD_OUT_OF_RANGE
            if any(link.segment_id not in known for link in candidate.evidence):
                return LedgerRejection.UNKNOWN_SEGMENT
        return None

    def usable_with(self, segment_ids: Collection[str]) -> bool:
        """`rejection`이 없는가. 사유가 필요 없는 자리가 씁니다."""
        return self.rejection(segment_ids) is None
