from heymoa.application.dto.live.dispatch import LiveProgress, MeetingDiscovery
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.dto.live.snapshot import LiveSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import LiveContractError
from heymoa.application.services.live_dispatch.attempt import ExpectedSnapshot, PendingAttempt


def validate_discovery(discovery: MeetingDiscovery) -> None:
    if discovery.meeting_ended != (discovery.boundary_sequence is not None):
        raise LiveContractError("discovery 종료 상태와 경계가 다릅니다")
    if discovery.max_sequence < 0:
        raise LiveContractError("discovery max sequence가 음수입니다")
    if (
        discovery.boundary_sequence is not None
        and discovery.boundary_sequence != discovery.max_sequence
    ):
        raise LiveContractError("discovery 종료 경계가 max sequence와 다릅니다")


def validate_stored_boundary(discovery: MeetingDiscovery, progress: LiveProgress | None) -> None:
    """저장해 둔 종료 경계와 discovery 가 맞나입니다. 모양은 `validate_discovery` 가 이미 봤습니다."""
    boundary = progress.boundary_sequence if progress is not None else None
    if boundary is not None and (
        not discovery.meeting_ended
        or discovery.boundary_sequence != boundary
        or discovery.max_sequence != boundary
    ):
        raise LiveContractError("discovery가 저장된 종료 경계와 다릅니다")


def validate_page(note_id: Tsid, page: SegmentPage, progress: LiveProgress) -> None:
    if page.note_id != note_id:
        raise LiveContractError("segments note가 요청과 다릅니다")
    ended = page.boundary_sequence is not None
    if page.meeting_ended != ended:
        raise LiveContractError("segments 종료 상태와 경계가 다릅니다")
    sequences = tuple(segment.sequence for segment in page.segments)
    if sequences and (
        sequences[0] != progress.watermark_sequence + 1
        or sequences[0] <= 0
        or sequences != tuple(range(sequences[0], sequences[-1] + 1))
    ):
        raise LiveContractError("segments sequence가 올바르지 않습니다")
    boundary = progress.boundary_sequence
    observed = page.boundary_sequence
    if observed is not None and progress.watermark_sequence > observed:
        raise LiveContractError("segments 종료 경계가 watermark보다 작습니다")
    if boundary is not None and (not ended or observed != boundary):
        raise LiveContractError("segments가 저장된 종료 경계와 다릅니다")
    if observed is not None and sequences and sequences[-1] > observed:
        raise LiveContractError("segments가 종료 경계를 넘습니다")
    if observed is not None and progress.watermark_sequence < observed and not sequences:
        raise LiveContractError("종료 경계까지 남은 segments가 없습니다")


def validate_snapshot(
    pending: PendingAttempt,
    snapshot: LiveSnapshot,
    expected: ExpectedSnapshot,
) -> None:
    if snapshot.note_id != pending.note_id:
        raise LiveContractError("snapshot note가 attempt와 다릅니다")
    if (snapshot.from_sequence, snapshot.to_sequence) != (
        pending.from_sequence,
        pending.to_sequence,
    ):
        raise LiveContractError("snapshot 범위가 attempt와 다릅니다")
    _validate_snapshot_state(pending, snapshot, expected)


def _validate_snapshot_state(
    pending: PendingAttempt,
    snapshot: LiveSnapshot,
    expected: ExpectedSnapshot,
) -> None:
    ended = snapshot.boundary_sequence is not None
    if snapshot.meeting_ended != ended or snapshot.max_sequence < max(
        pending.to_sequence, expected.minimum_max_sequence
    ):
        raise LiveContractError("snapshot 종료 상태가 올바르지 않습니다")
    if ended and snapshot.boundary_sequence != snapshot.max_sequence:
        raise LiveContractError("snapshot 종료 경계가 max sequence와 다릅니다")
    boundary = expected.boundary_sequence
    if boundary is not None and (
        not ended or snapshot.boundary_sequence != boundary or snapshot.max_sequence != boundary
    ):
        raise LiveContractError("snapshot이 저장된 종료 경계와 다릅니다")
