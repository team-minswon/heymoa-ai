import hashlib
from datetime import UTC

from heymoa.application.dto.live import Proposal, Utterance
from heymoa.application.dto.live.segments import CommittedSegment
from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    SnapshotSegment,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid, validate_tsid_wire
from heymoa.application.interfaces.live.errors import LiveContractError
from heymoa.domain.value_objects.proposal import CloseReason, ProposalKind, ProposalStatus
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
) -> ClassificationSnapshot:
    """**`context_from_sequence`에 기본값을 두지 않습니다.**

    계약이 required nullable이라, 안 넘기는 호출자가 생기면 조용히 `null`이 되는 대신
    드러나야 합니다.

    `snapshot_key` 와 `ordinal` 은 계약에서 사라졌습니다. 안쪽 타입이 아직 요구해서
    응답 바이트의 sha256 과 목록 순서로 채웁니다 — `ClassificationSnapshot`·`CandidateHead`
    가 걷히면 같이 지웁니다.
    """
    return ClassificationSnapshot(
        snapshot_key=hashlib.sha256(body.model_dump_json().encode()).hexdigest(),
        note_id=parse_wire_tsid(body.note_id, path),
        meeting_ended=body.meeting_ended,
        max_sequence=body.max_sequence,
        boundary_sequence=body.boundary_sequence,
        from_sequence=body.batch.from_sequence,
        to_sequence=body.batch.to_sequence,
        context_from_sequence=context_from_sequence,
        batch=tuple(_to_segment(item, path) for item in body.batch.segments),
        before_sequence=tuple(_to_segment(item, path) for item in body.before_sequence),
        candidates=tuple(
            _to_candidate_head(item, ordinal, path)
            for ordinal, item in enumerate(body.proposals, 1)
        ),
    )


def _to_segment(body: TranscriptSegmentBody, path: str) -> SnapshotSegment:
    return SnapshotSegment(
        segment_id=parse_wire_tsid(body.segment_id, path),
        sequence=body.sequence,
        text=body.text,
        started_at_ms=body.started_at_ms,
    )


def _to_candidate_head(body: ProposalHeadBody, ordinal: int, path: str) -> CandidateHead:
    return CandidateHead(
        proposal_id=parse_wire_tsid(body.proposal_id, path),
        ordinal=ordinal,
        revision=body.revision,
        kind=ProposalKind(body.kind),
        status=ProposalStatus(body.status),
        close_reason=CloseReason(body.close_reason) if body.close_reason else None,
        content=body.content,
        created_sequence=body.created_sequence,
        last_evidence_sequence=body.last_evidence_sequence,
        ai_semantic_revision_count=body.ai_semantic_revision_count,
    )


def _failure_message(path: str, error: BaseException) -> str:
    return f"{path}: {type(error).__name__}"
