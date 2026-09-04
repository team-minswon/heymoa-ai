"""읽는 쪽이 모르는 기록을 조용히 넘기지 않는지 봅니다.

스크립트가 모르는 모양을 `None` 처럼 지나치면 지목 비율이 그만큼 줄어든 분모로 나오고,
그 숫자가 왜 낮은지 아무도 못 봅니다. 실패는 큰 소리로 나야 합니다.
"""

import pytest
from pydantic import ValidationError
from scripts.live_cycles import _RECORD

from heymoa.application.dto.live.cycle_record import CycleRecordFailure

RECORD = {
    "schema_version": 1,
    "window": [],
    "batch": [],
    "proposals": [],
    "unindexed": 0,
    "over_budget": 0,
    "changes": [],
    "drops": [],
    "produced_by": {"model": "m", "prompt": "p", "shortlist": "s"},
}


def test_모르는_모양_버전은_거절한다() -> None:
    with pytest.raises(ValidationError):
        _RECORD.validate_python(RECORD | {"schema_version": 2})


def test_모르는_키가_있으면_거절한다() -> None:
    with pytest.raises(ValidationError):
        _RECORD.validate_python(RECORD | {"analysis": "모델의 생각"})


def test_조립에_실패한_주기는_기록으로_읽힌다() -> None:
    """실패 기록은 정상 기록과 다른 모양이지만 읽기는 됩니다. 비율에서만 빠집니다."""
    record = _RECORD.validate_python({"schema_version": 1, "error": "RuntimeError"})

    assert isinstance(record, CycleRecordFailure)
