"""연장 호출 상한은 연장 주기 안에, 연속 실패 알림은 가시성이 지나기 전에 와야 합니다."""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.runtime import AnalysisQueuePolicy

QUEUE = {
    "visibility_seconds": 120,
    "extend_every_seconds": 30,
    "connect_timeout_seconds": 5,
    "read_timeout_seconds": 25,
    "max_attempts": 2,
    "call_timeout_seconds": 10,
    "extend_failures_before_alert": 3,
}


def test_연장_호출_상한이_연장_주기_이상이면_거절합니다() -> None:
    with pytest.raises(ValidationError, match="call_timeout_seconds"):
        AnalysisQueuePolicy(**{**QUEUE, "call_timeout_seconds": 30})


def test_연속_실패_알림이_가시성이_지난_뒤에_오면_거절합니다() -> None:
    """4번째 호출(120초)은 이미 메시지가 다시 보인 뒤라 그때 알리면 늦습니다."""
    with pytest.raises(ValidationError, match="extend_failures_before_alert"):
        AnalysisQueuePolicy(**{**QUEUE, "extend_failures_before_alert": 4})
