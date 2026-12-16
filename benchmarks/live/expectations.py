"""실시간 데이터셋의 기대값(`expect/<session_id>.json`)을 읽습니다.

필드의 뜻은 데이터셋 카드(`datasets/cards/synthetic-live-meetings-22.yaml`)가 정합니다. 모르는 키는
거절합니다 — 조용히 버리면 기대값에 더한 조건이 대조에서 빠진 채 통과합니다.

모델이 여럿인 것은 기대값 JSON 하나의 중첩을 그대로 옮겨서입니다.
"""

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from benchmarks.datasets.loading import sample_file_name
from heymoa.domain.value_objects.proposals.change import CitationRole, Operation
from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

__all__ = [
    "ExpectedAnswer",
    "ExpectedCitation",
    "ExpectedEvent",
    "ExpectedFinal",
    "Mentions",
    "SessionExpectation",
    "load_expectation",
    "load_expectations",
]


class Mentions(BaseModel):
    """명제 내용의 의미 조건입니다. 표현 변형과 동의 표현을 허용한다고 카드가 정합니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    must_mention: tuple[str, ...]
    must_not_mention: tuple[str, ...] = ()


class ExpectedCitation(BaseModel):
    """반드시 있어야 하는 인용 쌍입니다. 연산이 받는 역할 안에서 더 인용해도 됩니다."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sequence: int = Field(ge=1)
    role: CitationRole


class ExpectedAnswer(Mentions):
    """RESOLVE 가 세우는 답 명제 하나입니다."""

    kind: ProposalKind
    citations: tuple[ExpectedCitation, ...]
    proposal_id: str


class ExpectedEvent(Mentions):
    """그 발화까지 읽었을 때 성립하는 의미 변화 하나입니다."""

    at_sequence: int = Field(ge=1)
    operation: Operation
    kind: ProposalKind
    citations: tuple[ExpectedCitation, ...]
    proposal_id: str
    """기대값 안의 명제 식별자입니다. 산출 id 와 같을 필요가 없습니다."""
    results: tuple[ExpectedAnswer, ...] = ()


class ForbiddenSpan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    from_sequence: int = Field(ge=1)
    to_sequence: int = Field(ge=1)
    rule: str = Field(min_length=1)
    reject_unexpected: bool = False
    """기대 사건에 대응하지 않은 산출을 이 구간의 위반으로 셉니다."""


class ExpectedFinal(Mentions):
    """추적한 명제의 마지막 상태입니다."""

    proposal_id: str
    kind: ProposalKind
    status: ProposalStatus
    close_reason: CloseReason | None


class SessionExpectation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str = Field(min_length=1)
    why: str
    coverage: tuple[str, ...]
    events: tuple[ExpectedEvent, ...]
    forbid: tuple[ForbiddenSpan, ...]
    final: tuple[ExpectedFinal, ...]


def load_expectation(path: Path) -> SessionExpectation:
    """기대값 파일 하나를 읽습니다.

    Raises:
        pydantic.ValidationError: 모르는 키가 있거나 값이 어휘를 벗어났습니다.
    """
    return SessionExpectation.model_validate_json(path.read_text(encoding="utf-8"))


def load_expectations(
    folder: Path,
    case_ids: Sequence[str] | None = None,
    expected_sha256: Mapping[str, str] | None = None,
) -> dict[str, SessionExpectation]:
    """폴더의 기대값을 세션 id 로 엮습니다."""
    paths = (
        tuple(folder / sample_file_name(case_id) for case_id in case_ids)
        if case_ids is not None
        else tuple(sorted(folder.glob("*.json")))
    )
    loaded = {}
    for path in paths:
        body = path.read_bytes()
        if expected_sha256 is not None and hashlib.sha256(body).hexdigest() != expected_sha256.get(
            path.stem
        ):
            raise ValueError(f"candidate expectation SHA가 다릅니다: {path.stem}")
        expectation = SessionExpectation.model_validate_json(body)
        loaded[expectation.session_id] = expectation
    return loaded
