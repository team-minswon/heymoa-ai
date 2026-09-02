"""변경 하나가 지켜야 하는 규칙입니다. 어기면 그 출력 하나만 버립니다.

role 표는 **우리 검증**입니다. 서버는 APP-547 전까지 같은 표로 거절하지만 그 뒤에는
저장만 합니다. 이 표가 원본입니다.
"""

from collections.abc import Mapping, Sequence
from unicodedata import normalize

from heymoa.application.dto.live.citation import Citation
from heymoa.application.dto.live.model_input import ModelInput
from heymoa.application.dto.live.proposal import Proposal
from heymoa.application.dto.live.proposal_output import CitedLine
from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposal
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import DropReason, EvidenceRole, Operation

__all__ = [
    "MAX_CITATIONS",
    "InvalidChangeError",
    "cite",
    "target_of",
    "validate_content",
    "validate_roles",
]

MAX_CITATIONS = 3
"""변경 하나가 가리킬 수 있는 발화 수입니다. 서버 계약(`CitationRule.count`)과 같습니다."""

_ROLES: Mapping[Operation, tuple[frozenset[EvidenceRole], frozenset[EvidenceRole]]] = {
    Operation.CREATE: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS}),
    ),
    Operation.RESOLVE: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS}),
    ),
    Operation.REAFFIRM: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS}),
    ),
    Operation.CORRECT: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFUTES, EvidenceRole.REFERENCES}),
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.REFUTES}),
    ),
    Operation.RETRACT: (frozenset({EvidenceRole.RETRACTS}), frozenset({EvidenceRole.RETRACTS})),
    Operation.AMEND: (
        frozenset({EvidenceRole.SUPPORTS, EvidenceRole.CONDITIONS, EvidenceRole.REFERENCES}),
        frozenset(),
    ),
}
"""연산마다 (허용 role, 필수 role) 입니다. AMEND 는 SUPPORTS 나 CONDITIONS 중 하나가 있어야 합니다."""


class InvalidChangeError(Exception):
    def __init__(self, reason: DropReason) -> None:
        self.reason = reason


def cite(model_input: ModelInput, lines: Sequence[CitedLine]) -> tuple[Citation, ...]:
    """모델이 적은 줄 번호를 발화로 바꿉니다. 없는 줄이면 버립니다."""
    citations: dict[tuple[int, EvidenceRole], Citation] = {}
    for item in lines:
        utterance = model_input.utterance_at(item.line)
        if utterance is None:
            raise InvalidChangeError(DropReason.UNKNOWN_LINE)
        # 같은 발화에 같은 역할을 두 번 달아도 하나입니다. 서버는 중복이면 run 전체를 거절합니다.
        citations.setdefault((item.line, item.role), Citation(utterance, item.role))
    return tuple(citations.values())


def target_of(model_input: ModelInput, slot: int) -> ShortlistedProposal:
    """모델이 적은 슬롯 번호의 명제입니다. 없거나 닫혔으면 버립니다."""
    shortlisted = model_input.proposal_at(slot)
    if shortlisted is None:
        raise InvalidChangeError(DropReason.UNKNOWN_ORDINAL)
    if shortlisted.proposal.closed:
        raise InvalidChangeError(DropReason.CLOSED_TARGET)
    return shortlisted


def validate_roles(operation: Operation, citations: Sequence[Citation]) -> None:
    allowed, required = _ROLES[operation]
    roles = {item.role for item in citations}
    if roles - allowed or required - roles:
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)
    if operation is Operation.AMEND and not roles & {
        EvidenceRole.SUPPORTS,
        EvidenceRole.CONDITIONS,
    }:
        raise InvalidChangeError(DropReason.INVALID_EVIDENCE_ROLE)


def validate_content(
    value: str,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
    unchanged_from: Proposal | None = None,
) -> str:
    """내용이 예산 안이고, 기존 명제를 바꾸는 것이면 실제로 달라야 합니다."""
    content = normalize("NFC", value)
    if (
        not content
        or len(content) > policy.max_candidate_codepoints
        or tokenizer.size_of(content) > policy.max_candidate_tokens
    ):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    if unchanged_from is not None and content == normalize("NFC", unchanged_from.content):
        raise InvalidChangeError(DropReason.OPERATION_INVARIANT)
    return content
