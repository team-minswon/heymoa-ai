import pytest
from pydantic import ValidationError

from heymoa.application.policies.meeting_analysis import MeetingAnalysisPolicy
from heymoa.infrastructure.policies.loading import load_policies


def test_안건_해석_단위_시간이_한_판_기한보다_길면_거절한다() -> None:
    """단위 시간이 한 판 기한을 넘으면 대체 결과가 나오기 전에 요약 전체가 시간 초과로 닫힙니다."""
    values = load_policies().meeting_analysis.model_dump()
    values["agenda_summary"]["unit_timeout_seconds"] = values["run_timeout_seconds"]

    with pytest.raises(ValidationError, match="단위 시간"):
        MeetingAnalysisPolicy.model_validate(values)
