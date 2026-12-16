"""명제 상태·종류와 종료 사유가 맞는지의 규칙입니다."""

import pytest

from heymoa.domain.value_objects.proposals.proposal import CloseReason, ProposalKind, ProposalStatus

OPEN, CLOSED = ProposalStatus.OPEN, ProposalStatus.CLOSED


@pytest.mark.parametrize(
    ("status", "reason", "kind"),
    [
        (OPEN, None, ProposalKind.DECISION),
        (CLOSED, CloseReason.RETRACTED, ProposalKind.DECISION),
        (CLOSED, CloseReason.RESOLVED, ProposalKind.QUESTION),
    ],
)
def test_맞는_종료_사유를_받습니다(
    status: ProposalStatus, reason: CloseReason | None, kind: ProposalKind
) -> None:
    assert status.accepts_close_reason(reason, kind)


@pytest.mark.parametrize(
    ("status", "reason", "kind"),
    [
        (OPEN, CloseReason.RETRACTED, ProposalKind.DECISION),
        (CLOSED, None, ProposalKind.DECISION),
        (CLOSED, CloseReason.RESOLVED, ProposalKind.DECISION),
    ],
)
def test_어긋난_종료_사유를_거절합니다(
    status: ProposalStatus, reason: CloseReason | None, kind: ProposalKind
) -> None:
    assert not status.accepts_close_reason(reason, kind)
