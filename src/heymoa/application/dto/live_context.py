import re
from dataclasses import dataclass
from typing import ClassVar, Protocol
from unicodedata import normalize

from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    DropReason,
    EvidenceRole,
    LineSource,
    Operation,
    SelectionChannel,
)

type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class _TextMeasure(Protocol):
    def size_of(self, text: str) -> int: ...


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    segment_id: Tsid
    sequence: int
    text: str


@dataclass(frozen=True, slots=True)
class CandidateHead:
    candidate_id: Tsid
    ordinal: int
    revision: int
    kind: CandidateKind
    status: CandidateStatus
    close_reason: CloseReason | None
    content: str
    created_sequence: int
    last_evidence_sequence: int
    ai_semantic_revision_count: int


@dataclass(frozen=True, slots=True)
class ClassificationSnapshot:
    snapshot_key: str
    note_id: Tsid
    meeting_ended: bool
    max_sequence: int
    boundary_sequence: int | None
    from_sequence: int
    to_sequence: int
    batch: tuple[TranscriptSegment, ...]
    before_sequence: tuple[TranscriptSegment, ...]
    candidates: tuple[CandidateHead, ...]


@dataclass(frozen=True, slots=True)
class RenderedLine:
    line: int
    source: LineSource
    segment_id: Tsid
    sequence: int
    start_offset: int
    end_offset: int
    rendered_text_hash: str


@dataclass(frozen=True, slots=True)
class ShortlistedCandidate:
    ordinal: int
    candidate_id: Tsid
    channel: SelectionChannel


@dataclass(frozen=True, slots=True)
class ResolvedEvidence:
    role: EvidenceRole
    line: RenderedLine


@dataclass(frozen=True, slots=True)
class CreateDelta:
    output_ordinal: int
    result_kind: CandidateKind
    content: str
    evidence: tuple[ResolvedEvidence, ...]
    context_anchors: tuple[RenderedLine, ...]
    operation: ClassVar[Operation] = Operation.CREATE


@dataclass(frozen=True, slots=True)
class AmendDelta:
    output_ordinal: int
    target_candidate_id: Tsid
    expected_target_revision: int
    content: str
    evidence: tuple[ResolvedEvidence, ...]
    context_anchors: tuple[RenderedLine, ...]
    operation: ClassVar[Operation] = Operation.AMEND


@dataclass(frozen=True, slots=True)
class CorrectDelta:
    output_ordinal: int
    target_candidate_id: Tsid
    expected_target_revision: int
    content: str
    evidence: tuple[ResolvedEvidence, ...]
    context_anchors: tuple[RenderedLine, ...]
    operation: ClassVar[Operation] = Operation.CORRECT


@dataclass(frozen=True, slots=True)
class RetractDelta:
    output_ordinal: int
    target_candidate_id: Tsid
    expected_target_revision: int
    evidence: tuple[ResolvedEvidence, ...]
    context_anchors: tuple[RenderedLine, ...]
    operation: ClassVar[Operation] = Operation.RETRACT


@dataclass(frozen=True, slots=True)
class ResolveResult:
    result_ordinal: int
    result_kind: CandidateKind
    content: str
    evidence: tuple[ResolvedEvidence, ...]
    context_anchors: tuple[RenderedLine, ...]


@dataclass(frozen=True, slots=True)
class ResolveDelta:
    output_ordinal: int
    target_candidate_id: Tsid
    expected_target_revision: int
    results: tuple[ResolveResult, ...]
    operation: ClassVar[Operation] = Operation.RESOLVE


@dataclass(frozen=True, slots=True)
class ReaffirmDelta:
    output_ordinal: int
    target_candidate_id: Tsid
    expected_target_revision: int
    evidence: tuple[ResolvedEvidence, ...]
    context_anchors: tuple[RenderedLine, ...]
    operation: ClassVar[Operation] = Operation.REAFFIRM


type ResolvedDelta = (
    CreateDelta | AmendDelta | CorrectDelta | RetractDelta | ResolveDelta | ReaffirmDelta
)


@dataclass(frozen=True, slots=True)
class DroppedDelta:
    output_ordinal: int
    reason: DropReason
    raw_delta: JsonValue


@dataclass(frozen=True, slots=True)
class ClassificationResult:
    raw_delta_count: int
    deltas: tuple[ResolvedDelta, ...]
    drops: tuple[DroppedDelta, ...]
    line_map: tuple[RenderedLine, ...]
    shortlist: tuple[ShortlistedCandidate, ...]
    partial_invalid: bool
    semantic_unit_count: int
    raw_delta_saturated: bool
    semantic_unit_saturated: bool
    model_version: str
    prompt_version: str
    tokenizer_version: str
    shortlist_version: str


def validate_snapshot(snapshot: ClassificationSnapshot, tokenizer: _TextMeasure) -> None:
    if _SHA256.fullmatch(snapshot.snapshot_key) is None:
        raise ValueError("snapshot key는 lowercase SHA-256이어야 합니다")
    if snapshot.meeting_ended and snapshot.boundary_sequence is None:
        raise ValueError("종료된 회의에는 종료 경계가 필요합니다")
    if not snapshot.meeting_ended and snapshot.boundary_sequence is not None:
        raise ValueError("진행 중 회의에는 종료 경계가 없어야 합니다")
    upper_bound = snapshot.boundary_sequence if snapshot.meeting_ended else snapshot.max_sequence
    if (
        snapshot.from_sequence < 1
        or snapshot.to_sequence < snapshot.from_sequence
        or not snapshot.batch
    ):
        raise ValueError("batch 범위와 segment가 올바르지 않습니다")
    if (
        upper_bound is None
        or snapshot.to_sequence > upper_bound
        or upper_bound > snapshot.max_sequence
    ):
        raise ValueError("batch와 종료 경계가 snapshot 범위를 벗어났습니다")
    expected_sequences = tuple(range(snapshot.from_sequence, snapshot.to_sequence + 1))
    actual_sequences = tuple(segment.sequence for segment in snapshot.batch)
    if actual_sequences != expected_sequences:
        raise ValueError("batch sequence는 빠짐없이 연속이어야 합니다")
    if any(not segment.text for segment in snapshot.batch):
        raise ValueError("확정 전사는 비어 있을 수 없습니다")
    before_sequences = tuple(segment.sequence for segment in snapshot.before_sequence)
    if before_sequences != tuple(sorted(set(before_sequences))) or any(
        sequence >= snapshot.from_sequence for sequence in before_sequences
    ):
        raise ValueError("이전 전사의 sequence가 올바르지 않습니다")
    if any(segment.sequence < 1 or not segment.text for segment in snapshot.before_sequence):
        raise ValueError("이전 전사의 sequence와 text가 올바르지 않습니다")
    ordinals = tuple(candidate.ordinal for candidate in snapshot.candidates)
    candidate_ids = tuple(candidate.candidate_id for candidate in snapshot.candidates)
    if len(set(ordinals)) != len(ordinals) or len(set(candidate_ids)) != len(candidate_ids):
        raise ValueError("candidate ordinal과 ID는 snapshot 안에서 유일해야 합니다")
    for candidate in snapshot.candidates:
        _validate_candidate(candidate, tokenizer)


def _validate_candidate(candidate: CandidateHead, tokenizer: _TextMeasure) -> None:
    content = normalize("NFC", candidate.content)
    if (
        not content
        or content != candidate.content
        or len(content) > 500
        or tokenizer.size_of(content) > 512
    ):
        raise ValueError("candidate content가 허용 범위를 벗어났습니다")
    if (
        candidate.ordinal < 1
        or candidate.revision < 1
        or candidate.created_sequence < 1
        or candidate.last_evidence_sequence < 1
        or candidate.ai_semantic_revision_count < 0
    ):
        raise ValueError("candidate 숫자 필드가 허용 범위를 벗어났습니다")
    if candidate.status is CandidateStatus.OPEN and candidate.close_reason is not None:
        raise ValueError("OPEN candidate에는 close reason이 없어야 합니다")
    if candidate.status is CandidateStatus.CLOSED and candidate.close_reason is None:
        raise ValueError("CLOSED candidate에는 close reason이 필요합니다")
    if (
        candidate.close_reason is CloseReason.RESOLVED
        and candidate.kind is not CandidateKind.QUESTION
    ):
        raise ValueError("QUESTION만 RESOLVED 상태가 될 수 있습니다")
