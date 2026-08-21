from dataclasses import dataclass
from typing import ClassVar, Protocol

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
    from heymoa.application.dto.snapshot_validation import validate_snapshot as validate

    validate(snapshot, tokenizer)
