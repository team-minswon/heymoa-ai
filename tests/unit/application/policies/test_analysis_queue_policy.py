"""연장 호출 상한은 연장 주기 안에, 연속 실패 알림은 가시성이 지나기 전에 와야 합니다."""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.runtime import AnalysisQueuePolicy, LeaseRenewalPolicy

RENEWAL = {"ttl_seconds": 75, "every_seconds": 15}
QUEUE = {
    "visibility_seconds": 120,
    "extend_every_seconds": 30,
    "connect_timeout_seconds": 5,
    "read_timeout_seconds": 25,
    "max_attempts": 2,
    "call_timeout_seconds": 10,
    "extend_failures_before_alert": 3,
    "lease_renewal": RENEWAL,
}


def test_연장_호출_상한이_연장_주기_이상이면_거절합니다() -> None:
    with pytest.raises(ValidationError, match="call_timeout_seconds"):
        AnalysisQueuePolicy(**{**QUEUE, "call_timeout_seconds": 30})


def test_연속_실패_알림이_가시성이_지난_뒤에_오면_거절합니다() -> None:
    """4번째 호출(120초)은 이미 메시지가 다시 보인 뒤라 그때 알리면 늦습니다."""
    with pytest.raises(ValidationError, match="extend_failures_before_alert"):
        AnalysisQueuePolicy(**{**QUEUE, "extend_failures_before_alert": 4})


def test_갱신_주기의_세_배가_TTL_을_넘으면_거절합니다() -> None:
    """갱신 두 번을 놓치면 선점됩니다. 루프 정지 · DB 지연 한 번에 살아 있는 실행을 잃습니다."""
    with pytest.raises(ValidationError, match="every_seconds"):
        LeaseRenewalPolicy(ttl_seconds=44, every_seconds=15)


def test_TTL_이_가시성에서_연장_주기를_뺀_값_이상이면_거절합니다() -> None:
    """마지막 갱신이 마지막 연장보다 한 주기 앞서면 재가시 뒤에야 임대가 끝나 120초 격자를 한 칸 더 탑니다."""
    with pytest.raises(ValidationError, match="lease_renewal.ttl_seconds"):
        AnalysisQueuePolicy(**{**QUEUE, "lease_renewal": {"ttl_seconds": 90, "every_seconds": 15}})


def test_확인_불가_판정은_마지막_성공_뒤_TTL_에서_한_주기를_뺀_시간입니다() -> None:
    """60초를 못 늘렸으면 다음 주기(75초)에 임대가 끝나는 것을 모르는 채 쓰지 않습니다. 횟수가 아니라 시간입니다 —
    쓰기가 매번 늦게 실패하면 횟수로는 만료 뒤에도 돕니다."""
    assert LeaseRenewalPolicy(**RENEWAL).unconfirmed_after_seconds == 60


def test_갱신_주기의_세_배와_같은_TTL_은_받습니다() -> None:
    """경계값입니다. 두 번째 주기(30초)까지 못 늘렸으면 세 번째 주기(45초)에 임대가 끝납니다."""
    assert LeaseRenewalPolicy(ttl_seconds=45, every_seconds=15).unconfirmed_after_seconds == 30
