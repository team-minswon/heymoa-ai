from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.change import CitationRole, Operation
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "CandidateReason",
    "CandidateVerdict",
    "DraftQualifier",
    "DraftUnit",
    "SemanticTransition",
    "TranscriptCluster",
    "TranscriptClusterRole",
]


class TranscriptClusterRole(StrEnum):
    NOISE = "NOISE"
    CONTEXT_ONLY = "CONTEXT_ONLY"
    PROPOSITION_CANDIDATE = "PROPOSITION_CANDIDATE"
    UNRESOLVED = "UNRESOLVED"


class CandidateVerdict(StrEnum):
    ACCEPT = "ACCEPT"
    ABSTAIN = "ABSTAIN"
    REJECT = "REJECT"


class CandidateReason(StrEnum):
    NOISE = "NOISE"
    MEETING_META = "MEETING_META"
    DUPLICATE = "DUPLICATE"
    EXAMPLE = "EXAMPLE"
    HYPOTHETICAL = "HYPOTHETICAL"
    UNADOPTED_PROPOSAL = "UNADOPTED_PROPOSAL"
    QUOTED_EXTERNAL = "QUOTED_EXTERNAL"
    JOKE_OR_IRONY = "JOKE_OR_IRONY"
    INFORMATION_REQUEST = "INFORMATION_REQUEST"
    UNSUPPORTED = "UNSUPPORTED"
    AMBIGUOUS_SUBJECT = "AMBIGUOUS_SUBJECT"
    AMBIGUOUS_TARGET = "AMBIGUOUS_TARGET"
    AMBIGUOUS_ACCEPTANCE = "AMBIGUOUS_ACCEPTANCE"
    AMBIGUOUS_BOUNDARY = "AMBIGUOUS_BOUNDARY"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass(frozen=True, slots=True)
class TranscriptCluster:
    """같은 의미 사건을 이루는 이번 호출의 비영속 전사 묶음입니다."""

    ordinal: int
    batch_lines: tuple[int, ...]
    window_lines: tuple[int, ...]
    role: TranscriptClusterRole


@dataclass(frozen=True, slots=True)
class DraftQualifier:
    """정규화 과정에서 보존해야 하는 의미 operand입니다."""

    subject: str | None
    action_or_state: str | None
    target: str | None
    modality: str | None
    condition: str | None
    time: str | None
    scope: str | None


@dataclass(frozen=True, slots=True)
class DraftUnit:
    """원장 변경 전, 독립 검토할 수 있게 정규화한 최소 주장입니다."""

    ordinal: int
    cluster: int
    verdict: CandidateVerdict
    reason: CandidateReason | None
    kind: ProposalKind | None
    content: str | None
    qualifier: DraftQualifier
    evidence: tuple[tuple[int, CitationRole], ...]
    references: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class SemanticTransition:
    """draft 묶음과 한 원장 결과 사이의 비영속 대응입니다."""

    group: int
    result: int
    drafts: tuple[int, ...]
    operation: Operation
    target: int | None
    expected_target_revision: int | None
