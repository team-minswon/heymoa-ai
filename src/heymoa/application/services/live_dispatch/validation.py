from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.dto.live_dispatch import MeetingDiscovery, SegmentPage
from heymoa.application.interfaces.live.errors import LiveContractError
from heymoa.application.services.live_dispatch.models import ExpectedSnapshot, PendingAttempt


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


def validate_page(discovery: MeetingDiscovery, page: SegmentPage, watermark_sequence: int) -> None:
    if page.note_id != discovery.note_id:
        raise LiveContractError("segments note가 discovery와 다릅니다")
    if (page.meeting_ended, page.boundary_sequence) != (
        discovery.meeting_ended,
        discovery.boundary_sequence,
    ):
        raise LiveContractError("segments 종료 경계가 discovery와 다릅니다")
    sequences = tuple(segment.sequence for segment in page.segments)
    if sequences and (
        sequences[0] != watermark_sequence + 1 or sequences[-1] > discovery.max_sequence
    ):
        raise LiveContractError("segments 범위가 discovery와 다릅니다")


def validate_snapshot(
    pending: PendingAttempt,
    snapshot: ClassificationSnapshot,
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
    snapshot: ClassificationSnapshot,
    expected: ExpectedSnapshot,
) -> None:
    ended = snapshot.boundary_sequence is not None
    if snapshot.meeting_ended != ended or snapshot.max_sequence < pending.to_sequence:
        raise LiveContractError("snapshot 종료 상태가 올바르지 않습니다")
    if ended and snapshot.boundary_sequence != snapshot.max_sequence:
        raise LiveContractError("snapshot 종료 경계가 max sequence와 다릅니다")
    if expected.max_sequence is not None and snapshot.max_sequence != expected.max_sequence:
        raise LiveContractError("snapshot max sequence가 discovery와 다릅니다")
    if snapshot.boundary_sequence != expected.boundary_sequence:
        raise LiveContractError("snapshot 종료 경계가 progress와 다릅니다")
