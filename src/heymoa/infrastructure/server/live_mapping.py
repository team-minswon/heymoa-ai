from datetime import UTC

from heymoa.application.dto.live import LiveSnapshot, Proposal, Utterance
from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.identifiers.tsid import Tsid, parse_tsid, validate_tsid_wire
from heymoa.application.interfaces.live.errors import LiveContractError
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.server.schemas.live import (
    CommittedSegmentBody,
    ProposalHeadBody,
    SnapshotBody,
    TranscriptSegmentBody,
)

__all__ = [
    "to_committed_segment",
    "to_wire_tsid",
    "parse_wire_tsid",
    "to_proposal",
    "to_snapshot",
    "to_utterance",
    "validate_boundary",
]


def to_wire_tsid(value: Tsid) -> str:
    try:
        return validate_tsid_wire(value.to_string())
    except (AttributeError, TypeError, ValueError) as error:
        raise LiveContractError("요청 TSID가 canonical 형식이 아닙니다") from error


def parse_wire_tsid(value: str, path: str) -> Tsid:
    try:
        return parse_tsid(value)
    except (TypeError, ValueError) as error:
        raise LiveContractError(_failure_message(path, error)) from error


def validate_boundary(
    path: str,
    meeting_ended: bool,
    boundary_sequence: int | None,
    max_sequence: int | None = None,
) -> None:
    if meeting_ended != (boundary_sequence is not None):
        raise LiveContractError(f"{path}: 회의 종료 상태와 경계가 다릅니다")
    if boundary_sequence is not None and max_sequence is not None:
        if boundary_sequence > max_sequence:
            raise LiveContractError(f"{path}: 종료 경계가 maxSequence를 넘었습니다")


def to_committed_segment(body: CommittedSegmentBody, path: str) -> CommittedSegment:
    return CommittedSegment(
        segment_id=parse_wire_tsid(body.segment_id, path),
        sequence=body.sequence,
        text=body.text,
        finalized_at=body.finalized_at.astimezone(UTC),
    )


def to_utterance(body: TranscriptSegmentBody, path: str) -> Utterance:
    """snapshot 의 발화 한 줄을 표준 모양으로 옮깁니다. 앞 맥락이든 이번 배치든 같습니다."""
    return Utterance(
        segment_id=parse_wire_tsid(body.segment_id, path),
        sequence=body.sequence,
        text=body.text,
        started_at_ms=body.started_at_ms,
    )


def to_proposal(body: ProposalHeadBody, path: str) -> Proposal:
    """명제의 현재 판을 표준 모양으로 옮깁니다. `closeReason` 은 계약의 것이라 여기서 끝납니다."""
    return Proposal(
        id=parse_wire_tsid(body.proposal_id, path),
        revision=body.revision,
        kind=ProposalKind(body.kind),
        content=body.content,
        closed=body.status == ProposalStatus.CLOSED,
        created_sequence=body.created_sequence,
        last_evidence_sequence=body.last_evidence_sequence,
    )


def to_snapshot(
    body: SnapshotBody, path: str, *, context_from_sequence: int | None
) -> LiveSnapshot:
    """스냅샷 응답을 우리 말로 옮깁니다. 계약 필드 이름은 여기서 끝납니다.

    Args:
        context_from_sequence: 앞 맥락을 어디서부터 청했는지. 계약이 required nullable 이라
            기본값을 두지 않습니다 — 안 넘기는 호출자가 생기면 드러나야 합니다.

    Raises:
        SnapshotValidationError: 응답이 분류의 불변식을 어길 때. `LiveSnapshot` 이 올립니다.
    """
    return LiveSnapshot(
        note_id=parse_wire_tsid(body.note_id, path),
        meeting_ended=body.meeting_ended,
        max_sequence=body.max_sequence,
        boundary_sequence=body.boundary_sequence,
        from_sequence=body.batch.from_sequence,
        to_sequence=body.batch.to_sequence,
        context_from_sequence=context_from_sequence,
        window=tuple(to_utterance(item, path) for item in body.before_sequence),
        batch=tuple(to_utterance(item, path) for item in body.batch.segments),
        proposals=tuple(to_proposal(item, path) for item in body.proposals),
    )


def _failure_message(path: str, error: BaseException) -> str:
    return f"{path}: {type(error).__name__}"
