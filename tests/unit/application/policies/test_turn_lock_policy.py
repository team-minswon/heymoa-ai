"""턴 상한은 잠금 기한보다 짧아야 합니다. 같으면 기한이 지난 뒤에도 턴이 돌아 다음 턴과 겹칩니다."""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.runtime import TurnLockPolicy

LOCK = {
    "hold_seconds": 300,
    "wait_seconds": 240,
    "poll_initial_seconds": 0.2,
    "poll_max_seconds": 1,
}


def test_턴_상한이_잠금_기한_이상이면_거절합니다() -> None:
    with pytest.raises(ValidationError):
        TurnLockPolicy(**LOCK, turn_timeout_seconds=300)
