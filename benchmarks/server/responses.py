"""데이터셋에서 서버 응답 본문을 만듭니다.

**제품 스키마로 만듭니다.** 사전을 손으로 쌓으면 계약이 바뀔 때 목이 조용히 낡고, 그때
실험은 통과하는데 배포는 죽습니다. 여기서 pydantic 을 통과시키면 계약을 어긴 응답이
실험에 들어오지 않습니다.
"""

from pydantic import BaseModel

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.live.ledger import LedgerProposal
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.server.schemas.envelope import SuccessResponse
from heymoa.infrastructure.server.schemas.live import (
    ProposalHeadBody,
    SnapshotBody,
    TranscriptBatchBody,
    TranscriptSegmentBody,
)

__all__ = ["note_id_of", "snapshot_body", "success"]

_SEGMENT_MS = 4_000
"""발화 하나가 차지하는 구간입니다. 데이터셋이 구간을 안 들고 있어 겹치지 않게만 만듭니다."""


def note_id_of(session: TranscriptSession) -> Tsid:
    """세션 하나가 노트 하나입니다. 실시간 lane 이 노트 단위로 돌기 때문입니다."""
    return segment_id_of(session.session_id, 0)


def snapshot_body(
    session: TranscriptSession,
    *,
    from_sequence: int,
    to_sequence: int,
    context_from_sequence: int | None,
    proposals: tuple[LedgerProposal, ...],
) -> SnapshotBody:
    """분류기가 한 번 볼 구간입니다.

    배치는 요청 구간 그대로이고 앞 맥락은 `context_from_sequence` 부터 배치 직전까지입니다.
    서버가 그렇게 답하므로 어댑터가 그 일치를 검사합니다 — 여기서 어긋나면 실험이 아니라
    목이 틀린 것입니다.

    Args:
        proposals: 앞 배치까지 쌓인 명제입니다. 서버처럼 열린 명제만 넘깁니다.
    """
    lines = {line.sequence: line.text for line in session.utterances}
    before: tuple[TranscriptSegmentBody, ...] = ()
    if context_from_sequence is not None:
        before = _segments(session, lines, context_from_sequence, from_sequence - 1)
    # 회의가 끝났으면 어디까지가 확정인지 함께 답합니다. 안 실으면 스냅숏이 불변식에서 걸립니다.
    ended = to_sequence >= max(lines)
    return SnapshotBody(
        noteId=note_id_of(session).to_string(),
        meetingEnded=ended,
        maxSequence=max(lines),
        boundarySequence=max(lines) if ended else None,
        batch=TranscriptBatchBody(
            fromSequence=from_sequence,
            toSequence=to_sequence,
            segments=_segments(session, lines, from_sequence, to_sequence),
        ),
        beforeSequence=before,
        proposals=tuple(_proposal_head(head) for head in proposals),
    )


def _proposal_head(head: LedgerProposal) -> ProposalHeadBody:
    return ProposalHeadBody.model_validate(
        {
            "proposalId": head.id.to_string(),
            "revision": head.revision,
            "kind": head.kind.value,
            "status": head.status.value,
            "closeReason": None if head.close_reason is None else head.close_reason.value,
            "content": head.content,
            "createdSequence": head.created_sequence,
            "lastEvidenceSequence": head.last_evidence_sequence,
            "aiSemanticRevisionCount": head.semantic_revisions,
        }
    )


def success[B: BaseModel](body: B) -> dict[str, object]:
    """계약의 성공 봉투에 담습니다."""
    return SuccessResponse[B](success=True, data=body, error=None).model_dump(
        by_alias=True, mode="json"
    )


def _segments(
    session: TranscriptSession, lines: dict[int, str], first: int, last: int
) -> tuple[TranscriptSegmentBody, ...]:
    return tuple(
        _segment(session, lines[sequence], sequence)
        for sequence in range(first, last + 1)
        if sequence in lines
    )


def _segment(session: TranscriptSession, text: str, sequence: int) -> TranscriptSegmentBody:
    started = sequence * _SEGMENT_MS
    return TranscriptSegmentBody(
        segmentId=segment_id_of(session.session_id, sequence).to_string(),
        sequence=sequence,
        text=text,
        startedAtMs=started,
        endedAtMs=started + _SEGMENT_MS,
    )
