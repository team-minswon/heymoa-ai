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


@pytest.mark.parametrize("call", ["assignments", "project_relations"])
def test_영역_호출_한_번이_한_판_기한을_다_쓰면_거절한다(call: str) -> None:
    """시도 하나가 한 판 기한을 다 쓰면 어댑터 재시도가 설 자리가 없습니다."""
    values = load_policies().meeting_analysis.model_dump()
    values[call]["timeout_seconds"] = values["run_timeout_seconds"]

    with pytest.raises(ValidationError, match="영역 호출"):
        MeetingAnalysisPolicy.model_validate(values)


@pytest.mark.parametrize(
    "call",
    [
        "agenda_prose",
        "meeting_overview",
    ],
)
def test_안건_호출_한_번이_단위_시간을_다_쓰면_거절한다(call: str) -> None:
    values = load_policies().meeting_analysis.model_dump()
    values[call]["timeout_seconds"] = values["agenda_summary"]["unit_timeout_seconds"]

    with pytest.raises(ValidationError, match="안건 요약 호출"):
        MeetingAnalysisPolicy.model_validate(values)


@pytest.mark.parametrize("call", ["candidate", "verify", "agenda", "pairs"])
def test_연결_호출_한_번이_한_판_기한을_다_쓰면_거절합니다(call: str) -> None:
    values = load_policies().meeting_analysis.model_dump()
    values["meeting_links"][call]["timeout_seconds"] = values["run_timeout_seconds"]

    with pytest.raises(ValidationError, match="영역 호출"):
        MeetingAnalysisPolicy.model_validate(values)
