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


def test_고정_루브릭은_기본으로_켜져_있다() -> None:
    assert load_policies().meeting_analysis.evaluation.fixed_rubric is True


def test_관계와_평가는_기본으로_회의_입력을_지시_앞에_둔다() -> None:
    assert load_policies().meeting_analysis.shared_input_first is True


def test_도입_후보_거르기는_기본으로_켜져_있다() -> None:
    assert load_policies().meeting_analysis.agenda_summary.screen_lead_candidates is True


def test_루브릭이_평가_축을_하나라도_빠뜨리면_거절한다() -> None:
    """축 하나의 기준이 없으면 그 축의 관찰은 회의마다 다른 기준으로 나옵니다."""
    values = load_policies().meeting_analysis.model_dump()
    del values["evaluation"]["rubric"]["axes"]["REMAINING_QUESTIONS"]

    with pytest.raises(ValidationError, match="평가 축"):
        MeetingAnalysisPolicy.model_validate(values)
