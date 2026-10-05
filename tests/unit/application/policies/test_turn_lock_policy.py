"""갱신형 임대는 긴 턴을 허용하되 갱신 실패를 감지할 여유를 남깁니다."""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.runtime import TurnLockPolicy

LOCK = {
    "hold_seconds": 300,
    "wait_seconds": 240,
    "poll_initial_seconds": 0.2,
    "poll_max_seconds": 1,
}


def test_갱신하며_잠금_기한보다_긴_턴을_실행할_수_있습니다() -> None:
    assert TurnLockPolicy(**LOCK, turn_timeout_seconds=600).turn_timeout_seconds == 600


def test_기한_전에_갱신_실패를_감지할_여유가_없으면_거절합니다() -> None:
    with pytest.raises(ValidationError):
        TurnLockPolicy(**LOCK, turn_timeout_seconds=600, renew_seconds=101)
