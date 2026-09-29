"""태스크 하나의 DB 연결 예산과 lane 별 몫입니다."""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.runtime import DatabasePolicy

BUDGET = {
    "max_connections_per_task": 10,
    "live_share": 4,
    "analysis_share": 2,
    "chat_share": 1,
    "background_share": 1,
    "checkpoint_share": 2,
    "checkpoint_statement_timeout_seconds": 10.0,
    "minimum_idle": 2,
    "max_lifetime_seconds": 1800,
}


def test_몫의_합이_예산을_넘으면_정책을_읽을_때_실패합니다() -> None:
    """설정 모순은 기동 때 한 번만 드러납니다. 실행 중 연결 부족은 대기이지 실패가 아닙니다."""
    with pytest.raises(ValidationError, match="예산"):
        DatabasePolicy.model_validate({**BUDGET, "live_share": 5})


def test_몫의_합이_예산과_같으면_받습니다() -> None:
    assert DatabasePolicy.model_validate(BUDGET).max_connections_per_task == 10


def test_일반_풀_크기는_checkpoint_를_뺀_몫의_합입니다() -> None:
    assert DatabasePolicy.model_validate(BUDGET).engine_connections == 8
