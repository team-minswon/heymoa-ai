import re
from typing import Protocol
from unicodedata import normalize

from heymoa.application.dto.live_context import CandidateHead, ClassificationSnapshot
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class SnapshotValidationError(ValueError):
    """server snapshot이 분류 계약의 불변식을 어겼습니다."""


class TextMeasure(Protocol):
    def size_of(self, text: str) -> int: ...


def validate_snapshot(snapshot: ClassificationSnapshot, tokenizer: TextMeasure) -> None:
    if _SHA256.fullmatch(snapshot.snapshot_key) is None:
        raise SnapshotValidationError("snapshot key는 lowercase SHA-256이어야 합니다")
    _validate_boundary(snapshot)
    _validate_batch(snapshot)
    _validate_before_sequence(snapshot)
    _validate_candidates(snapshot, tokenizer)


def _validate_boundary(snapshot: ClassificationSnapshot) -> None:
    if snapshot.meeting_ended and snapshot.boundary_sequence is None:
        raise SnapshotValidationError("종료된 회의에는 종료 경계가 필요합니다")
    if not snapshot.meeting_ended and snapshot.boundary_sequence is not None:
        raise SnapshotValidationError("진행 중 회의에는 종료 경계가 없어야 합니다")


def _validate_batch(snapshot: ClassificationSnapshot) -> None:
    upper_bound = snapshot.boundary_sequence if snapshot.meeting_ended else snapshot.max_sequence
    if (
        snapshot.from_sequence < 1
        or snapshot.to_sequence < snapshot.from_sequence
        or not snapshot.batch
    ):
        raise SnapshotValidationError("batch 범위와 segment가 올바르지 않습니다")
    if (
        upper_bound is None
        or snapshot.to_sequence > upper_bound
        or upper_bound > snapshot.max_sequence
    ):
        raise SnapshotValidationError("batch와 종료 경계가 snapshot 범위를 벗어났습니다")
    expected_sequences = tuple(range(snapshot.from_sequence, snapshot.to_sequence + 1))
    actual_sequences = tuple(segment.sequence for segment in snapshot.batch)
    if actual_sequences != expected_sequences:
        raise SnapshotValidationError("batch sequence는 빠짐없이 연속이어야 합니다")
    if any(not segment.text for segment in snapshot.batch):
        raise SnapshotValidationError("확정 전사는 비어 있을 수 없습니다")


def _validate_before_sequence(snapshot: ClassificationSnapshot) -> None:
    before_sequences = tuple(segment.sequence for segment in snapshot.before_sequence)
    if before_sequences != tuple(sorted(set(before_sequences))) or any(
        sequence >= snapshot.from_sequence for sequence in before_sequences
    ):
        raise SnapshotValidationError("이전 전사의 sequence가 올바르지 않습니다")
    if any(segment.sequence < 1 or not segment.text for segment in snapshot.before_sequence):
        raise SnapshotValidationError("이전 전사의 sequence와 text가 올바르지 않습니다")


def _validate_candidates(snapshot: ClassificationSnapshot, tokenizer: TextMeasure) -> None:
    ordinals = tuple(candidate.ordinal for candidate in snapshot.candidates)
    candidate_ids = tuple(candidate.candidate_id for candidate in snapshot.candidates)
    if len(set(ordinals)) != len(ordinals) or len(set(candidate_ids)) != len(candidate_ids):
        raise SnapshotValidationError("candidate ordinal과 ID는 snapshot 안에서 유일해야 합니다")
    for candidate in snapshot.candidates:
        _validate_candidate(candidate, tokenizer)


def _validate_candidate(candidate: CandidateHead, tokenizer: TextMeasure) -> None:
    content = normalize("NFC", candidate.content)
    if (
        not content
        or content != candidate.content
        or len(content) > 500
        or tokenizer.size_of(content) > 512
    ):
        raise SnapshotValidationError("candidate content가 허용 범위를 벗어났습니다")
    if (
        candidate.ordinal < 1
        or candidate.revision < 1
        or candidate.created_sequence < 1
        or candidate.last_evidence_sequence < 1
        or candidate.ai_semantic_revision_count < 0
    ):
        raise SnapshotValidationError("candidate 숫자 필드가 허용 범위를 벗어났습니다")
    if candidate.status is CandidateStatus.OPEN and candidate.close_reason is not None:
        raise SnapshotValidationError("OPEN candidate에는 close reason이 없어야 합니다")
    if candidate.status is CandidateStatus.CLOSED and candidate.close_reason is None:
        raise SnapshotValidationError("CLOSED candidate에는 close reason이 필요합니다")
    if (
        candidate.close_reason is CloseReason.RESOLVED
        and candidate.kind is not CandidateKind.QUESTION
    ):
        raise SnapshotValidationError("QUESTION만 RESOLVED 상태가 될 수 있습니다")
