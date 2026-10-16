from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.analysis.meeting_links import (
    agenda_link_output,
    render_agenda_link,
)


def test_세_단계_판정을_옮깁니다() -> None:
    output = agenda_link_output(1, 3).model_validate(
        {
            "pairs": [
                {"b": "B1", "a": f"A{n}", "grade": grade, "reason": "근거", "against": "반대"}
                for n, grade in enumerate(("바로 앞 단계", "이른 단계", "무관"), start=1)
            ]
        }
    )

    assert output.to_drafts() == (
        AgendaLinkDraftDto(0, 0, True),
        AgendaLinkDraftDto(0, 1, False, True),
        AgendaLinkDraftDto(0, 2, False),
    )


def test_두_단계를_동시에_고를_수_없습니다() -> None:
    with pytest.raises(ValueError, match="동시에"):
        AgendaLinkDraftDto(0, 0, True, True)


def test_같은_회의_후보와_알려진_사슬의_문맥을_보냅니다() -> None:
    sketch = AgendaSketchDto(
        "캐시",
        ("명제 본문",),
        ("캐시 도입",),
        ("상한은?",),
        2,
        1,
        datetime(2026, 10, 17, tzinfo=UTC),
    )
    rendered = render_agenda_link(
        AgendaLinkInputDto((AgendaLinkHereDto(sketch, (1,)),), (sketch, sketch), ((0, 1),))
    )

    assert all(
        value in rendered
        for value in (
            "회의 2차 · 1번째 안건",
            "날짜: 2026-10-17",
            "명제 본문",
            "결론: 캐시 도입",
            "남은 질문: 상한은?",
            "후보: A2",
            "A1 → A2",
        )
    )


async def test_안건_연결의_모델_호출도_SUMMARY로_기록합니다(monkeypatch: Any) -> None:
    call = AsyncMock(return_value={"parsed": {"pairs": []}})
    monkeypatch.setattr("heymoa.infrastructure.agent.analysis.meeting.call_linked", call)
    sketch = AgendaSketchDto("캐시", ("명제",))
    await build(Model({})).link_agendas(
        AgendaLinkInputDto((AgendaLinkHereDto(sketch, (0,)),), (sketch,)),
        Tsid(9),
    )

    assert call.call_args.args[-1]["metadata"]["region"] == "SUMMARY"
