"""결정 종합의 주제 한 줄을 안건 순번으로 옮깁니다. 못 쓰는 줄은 그 줄만 버리고 회의 한 문장과 결정은 지킵니다."""

from heymoa.application.dto.meeting_analysis.agenda import (
    DecisionSynthesisDraftDto,
    TopicLineDraftDto,
    TopicOverviewDto,
)
from heymoa.application.services.meeting_analysis.agenda.agenda_readings import to_lead_synthesis

TOPICS = (TopicOverviewDto(1, "조회 성능", (), ()), TopicOverviewDto(3, "배포", (), ()))
"""둘째 안건은 해석이 없어 주제에서 빠졌습니다."""


def _lines(*lines: TopicLineDraftDto) -> dict[int, str]:
    draft = DecisionSynthesisDraftDto("회의", (), lines)
    return dict(to_lead_synthesis(draft, (), TOPICS).agenda_lines)


def test_주제_번호를_안건_순번으로_옮깁니다() -> None:
    assert _lines(TopicLineDraftDto(2, "배포 창을 줄인다")) == {3: "배포 창을 줄인다"}


def test_범위_밖_번호는_그_줄만_버립니다() -> None:
    assert _lines(TopicLineDraftDto(3, "없는 주제"), TopicLineDraftDto(1, "캐시")) == {1: "캐시"}


def test_같은_주제의_둘째_줄은_버립니다() -> None:
    assert _lines(TopicLineDraftDto(1, "첫 줄"), TopicLineDraftDto(1, "둘째 줄")) == {1: "첫 줄"}


def test_상한을_넘는_줄은_버립니다() -> None:
    assert _lines(TopicLineDraftDto(1, "가" * 1001)) == {}
