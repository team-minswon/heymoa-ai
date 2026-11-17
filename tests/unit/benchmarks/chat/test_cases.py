"""케이스가 승인 요청에 어떻게 답할지를 읽는지입니다."""

import pytest

from benchmarks.chat.cases import build_case
from heymoa.domain.value_objects.chat.approval import ApprovalDecision


def _case(**fields: object) -> dict[str, object]:
    return {"name": "승인", "why": "승인 답", "profile": "workspace", "turns": [], **fields}


def test_승인하는_케이스는_승인으로_답한다() -> None:
    assert build_case(_case(approves=True)).approval_decision is ApprovalDecision.APPROVED


def test_거절하는_케이스는_거절로_답한다() -> None:
    assert build_case(_case(rejects=True)).approval_decision is ApprovalDecision.REJECTED


def test_아무것도_안_적으면_승인_대기로_남는다() -> None:
    assert build_case(_case()).approval_decision is None


def test_승인과_거절을_같이_적으면_읽지_않는다() -> None:
    with pytest.raises(ValueError, match="승인과 거절"):
        build_case(_case(approves=True, rejects=True))
