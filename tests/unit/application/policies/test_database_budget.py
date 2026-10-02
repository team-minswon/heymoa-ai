"""태스크 하나의 DB 연결 예산입니다."""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.runtime import DatabasePolicy

BUDGET = {
    "max_connections_per_task": 10,
    "pool_size": 4,
    "max_overflow": 4,
    "checkpoint_share": 2,
    "checkpoint_statement_timeout_seconds": 10.0,
    "minimum_idle": 2,
    "max_lifetime_seconds": 1800,
}


def test_풀_크기의_합이_예산을_넘으면_정책을_읽을_때_실패합니다() -> None:
    """설정 모순은 기동 때 한 번만 드러납니다. 실행 중 연결 부족은 대기이지 실패가 아닙니다."""
    with pytest.raises(ValidationError, match="예산"):
        DatabasePolicy.model_validate({**BUDGET, "max_overflow": 5})


def test_풀_크기의_합이_예산과_같으면_받습니다() -> None:
    assert DatabasePolicy.model_validate(BUDGET).max_connections_per_task == 10


def test_일반_풀_크기는_쉬는_연결과_넘침의_합입니다() -> None:
    assert DatabasePolicy.model_validate(BUDGET).engine_connections == 8


def test_넘침이_0_이면_일반_풀_최대는_풀_크기와_같습니다() -> None:
    assert DatabasePolicy.model_validate({**BUDGET, "max_overflow": 0}).engine_connections == 4


@pytest.mark.parametrize("pool_size", [0, -1])
def test_풀_크기가_1_미만이면_받지_않습니다(pool_size: int) -> None:
    with pytest.raises(ValidationError):
        DatabasePolicy.model_validate({**BUDGET, "pool_size": pool_size})


def test_넘침이_음수면_받지_않습니다() -> None:
    with pytest.raises(ValidationError):
        DatabasePolicy.model_validate({**BUDGET, "max_overflow": -1})


def test_일반_풀이_예산을_다_써서_checkpoint_몫이_넘치면_거절합니다() -> None:
    with pytest.raises(ValidationError, match="예산"):
        DatabasePolicy.model_validate({**BUDGET, "max_overflow": 6, "checkpoint_share": 1})
