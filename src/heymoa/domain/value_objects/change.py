from collections.abc import Collection
from enum import StrEnum

__all__ = ["MAX_CITATIONS", "MAX_RESOLVE_RESULTS", "CitationRole", "DropReason", "Operation"]


class Operation(StrEnum):
    CREATE = "CREATE"
    AMEND = "AMEND"
    CORRECT = "CORRECT"
    RETRACT = "RETRACT"
    RESOLVE = "RESOLVE"
    REAFFIRM = "REAFFIRM"

    def accepts_citations(self, roles: "Collection[CitationRole]") -> bool:
        """인용 하나에 역할 하나씩 받아, 이 변경이 그 인용들로 성립하는가입니다.

        인용 수는 1~`MAX_CITATIONS` 이고 역할 표는 `_CITATION_ROLES` 입니다.
        """
        if not 1 <= len(roles) <= MAX_CITATIONS:
            return False
        allowed, required_all, required_any = _CITATION_ROLES[self]
        present = frozenset(roles)
        if present - allowed or required_all - present:
            return False
        return not required_any or bool(present & required_any)


class CitationRole(StrEnum):
    SUPPORTS = "SUPPORTS"
    REFUTES = "REFUTES"
    CONDITIONS = "CONDITIONS"
    RETRACTS = "RETRACTS"
    REFERENCES = "REFERENCES"


MAX_CITATIONS = 3
"""변경 하나가 가리킬 수 있는 발화 수입니다."""

MAX_RESOLVE_RESULTS = 3
"""RESOLVE 하나가 실을 수 있는 답의 수입니다 (서버 계약 `results` 1~3)."""

_CITATION_ROLES: dict[
    Operation, tuple[frozenset[CitationRole], frozenset[CitationRole], frozenset[CitationRole]]
] = {
    Operation.CREATE: (
        frozenset({CitationRole.SUPPORTS, CitationRole.REFERENCES}),
        frozenset({CitationRole.SUPPORTS}),
        frozenset(),
    ),
    Operation.RESOLVE: (
        frozenset({CitationRole.SUPPORTS, CitationRole.REFERENCES}),
        frozenset({CitationRole.SUPPORTS}),
        frozenset(),
    ),
    Operation.REAFFIRM: (
        frozenset({CitationRole.SUPPORTS, CitationRole.REFERENCES}),
        frozenset({CitationRole.SUPPORTS}),
        frozenset(),
    ),
    Operation.CORRECT: (
        frozenset({CitationRole.SUPPORTS, CitationRole.REFUTES, CitationRole.REFERENCES}),
        frozenset({CitationRole.SUPPORTS, CitationRole.REFUTES}),
        frozenset(),
    ),
    Operation.RETRACT: (
        frozenset({CitationRole.RETRACTS, CitationRole.REFERENCES}),
        frozenset({CitationRole.RETRACTS}),
        frozenset(),
    ),
    Operation.AMEND: (
        frozenset({CitationRole.SUPPORTS, CitationRole.CONDITIONS, CitationRole.REFERENCES}),
        frozenset(),
        frozenset({CitationRole.SUPPORTS, CitationRole.CONDITIONS}),
    ),
}
"""연산마다 (허용 role, 전부 있어야 하는 role, 하나는 있어야 하는 role) 입니다.

우리 검증이 원본입니다. 서버는 APP-547 뒤로 저장만 하고 거절하지 않습니다. 이 표는 그 spec
의 "AI 가 지키는 것" 에서 `RETRACT` 한 줄만 다릅니다 — 앞 맥락 참조(`REFERENCES`)를 다른 연산과
같이 허용합니다(APP-539). 바꾸려면 `test_operation_citations.py` 의 문장부터 바꿉니다.
"""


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
    SCREENED_ANSWER = "SCREENED_ANSWER"
    """물음 바로 뒤의 대답을 옮긴 새 명제입니다(답변 규칙)."""
    SCREENED_JUDGE = "SCREENED_JUDGE"
    """판정자(Jev)가 문턱 아래로 본 새 명제입니다."""
    SCREENED_PRECISION = "SCREENED_PRECISION"
    """정밀 판정 모델이 버린 새 명제입니다."""
    UNPROCESSABLE = "UNPROCESSABLE"
    """여러 번 들어도 분석하지 못해 변경 없이 닫은 구간입니다. 모델 출력이 아니라 구간 전체의 사유입니다."""
