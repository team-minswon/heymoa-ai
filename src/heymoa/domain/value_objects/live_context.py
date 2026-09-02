from collections.abc import Collection
from enum import StrEnum

__all__ = [
    "MAX_CITATIONS",
    "CandidateKind",
    "CandidateStatus",
    "CloseReason",
    "DropReason",
    "EvidenceRole",
    "LineSource",
    "Operation",
    "SelectionChannel",
]


class CandidateKind(StrEnum):
    AGENDA = "AGENDA"
    DECISION = "DECISION"
    ACTION_ITEM = "ACTION_ITEM"
    ISSUE = "ISSUE"
    QUESTION = "QUESTION"
    STATUS_REPORT = "STATUS_REPORT"
    INSIGHT = "INSIGHT"


class Operation(StrEnum):
    CREATE = "CREATE"
    AMEND = "AMEND"
    CORRECT = "CORRECT"
    RETRACT = "RETRACT"
    RESOLVE = "RESOLVE"
    REAFFIRM = "REAFFIRM"

    def accepts_citations(self, roles: "Collection[EvidenceRole]") -> bool:
        """이 변경이 이런 역할의 인용으로 성립하는가입니다. 표는 `_CITATION_ROLES` 입니다."""
        allowed, required_all, required_any = _CITATION_ROLES[self]
        present = frozenset(roles)
        if present - allowed or required_all - present:
            return False
        return not required_any or bool(present & required_any)


class CandidateStatus(StrEnum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


class CloseReason(StrEnum):
    RETRACTED = "RETRACTED"
    RESOLVED = "RESOLVED"


class EvidenceRole(StrEnum):
    SUPPORTS = "SUPPORTS"
    REFUTES = "REFUTES"
    CONDITIONS = "CONDITIONS"
    RETRACTS = "RETRACTS"
    REFERENCES = "REFERENCES"


MAX_CITATIONS = 3
"""변경 하나가 가리킬 수 있는 발화 수입니다."""

_CITATION_ROLES: dict[
    Operation, tuple[frozenset[EvidenceRole], frozenset[EvidenceRole], frozenset[EvidenceRole]]
] = {
    Operation.CREATE: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS}),
        frozenset(),
    ),
    Operation.RESOLVE: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS}),
        frozenset(),
    ),
    Operation.REAFFIRM: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS}),
        frozenset(),
    ),
    Operation.CORRECT: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFUTES, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFUTES}),
        frozenset(),
    ),
    Operation.RETRACT: (
        frozenset({EvidenceRole.RETRACTS}),
        frozenset({EvidenceRole.RETRACTS}),
        frozenset(),
    ),
    Operation.AMEND: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.CONDITIONS, EvidenceRole.REFERENCES}),
        frozenset(),
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.CONDITIONS}),
    ),
}
"""연산마다 (허용 role, 전부 있어야 하는 role, 하나는 있어야 하는 role) 입니다.

우리 검증이 원본입니다. 서버는 APP-547 전까지 같은 표로 거절하지만 그 뒤에는 저장만 합니다.
"""


class LineSource(StrEnum):
    WINDOW = "WINDOW"
    BATCH = "BATCH"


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


class DropReason(StrEnum):
    SCHEMA_INVALID = "SCHEMA_INVALID"
    UNKNOWN_LINE = "UNKNOWN_LINE"
    INVALID_LINE_SOURCE = "INVALID_LINE_SOURCE"
    UNKNOWN_ORDINAL = "UNKNOWN_ORDINAL"
    CLOSED_TARGET = "CLOSED_TARGET"
    INVALID_TARGET_KIND = "INVALID_TARGET_KIND"
    INVALID_TARGET_REVISION = "INVALID_TARGET_REVISION"
    DUPLICATE_TARGET = "DUPLICATE_TARGET"
    INVALID_EVIDENCE_ROLE = "INVALID_EVIDENCE_ROLE"
    OPERATION_INVARIANT = "OPERATION_INVARIANT"
    SEMANTIC_UNIT_LIMIT = "SEMANTIC_UNIT_LIMIT"
