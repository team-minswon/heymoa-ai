from typing import Any

import pytest

from heymoa.application.dto.meeting_analysis.agenda import AgendaReadingInputDto
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.prose import (
    AgendaProseDraftDto,
    MeetingOverviewDraftDto,
    MeetingOverviewInputDto,
    OverviewAgendaDto,
)
from heymoa.infrastructure.agent.analysis.outputs.prose import MeetingOverviewOutput, prose_output
from heymoa.infrastructure.rendering.meeting_summary import (
    render_agenda_prose,
    render_meeting_overview,
)


def test_안건_핵심의_번호를_옮기고_제목과_요약을_거릅니다() -> None:
    output = prose_output(2).model_validate(
        {
            "title": "[AGENDA] 캐시 도입",
            "agenda_summary": "P1 캐시를 도입합니다. Let me think. {broken",
            "proposals": ["P2", "P1", "P2"],
        }
    )

    assert output.to_draft() == AgendaProseDraftDto("캐시 도입", "캐시를 도입합니다.", (2, 1))


def test_헤드라인과_정리를_거른_뒤_안쪽_이름으로_옮깁니다() -> None:
    output = MeetingOverviewOutput.model_validate(
        {"headline": "T1 캐시 도입", "summary": "[OVERVIEW] 캐시를 도입합니다. }[/OVERVIEW]"}
    )

    assert output.to_draft() == MeetingOverviewDraftDto("캐시 도입", "캐시를 도입합니다.")


@pytest.mark.parametrize("field", ["title", "agenda_summary", "headline", "summary"])
def test_거른_뒤_비는_요약_출력은_거절합니다(field: str) -> None:
    values = (
        {"title": "캐시", "agenda_summary": "캐시를 도입합니다.", "proposals": ["P1"]}
        if field in {"title", "agenda_summary"}
        else {"headline": "캐시", "summary": "캐시를 도입합니다."}
    )
    values[field] = "Let me think."
    schema = prose_output(1) if "title" in values else MeetingOverviewOutput

    with pytest.raises(ValueError, match="거른 뒤"):
        schema.model_validate(values).to_draft()


@pytest.mark.parametrize("proposals", [["P99"], []])
def test_안건_해석은_입력의_근거를_하나_이상_가리켜야_합니다(proposals: Any) -> None:
    with pytest.raises(ValueError):
        prose_output(2).model_validate(
            {"title": "캐시", "agenda_summary": "캐시를 도입합니다.", "proposals": proposals}
        )


def test_안건_해석은_소속_명제와_인용한_발화만_읽습니다(meeting: MeetingInputDto) -> None:
    inputs = AgendaReadingInputDto(meeting, meeting.current_items[:2])
    rendered = render_agenda_prose(inputs)
    cited = {
        citation.segment_id for proposal in inputs.proposals for citation in proposal.citations
    }

    assert (
        all(item.text in rendered for item in meeting.utterances if item.id in cited),
        any(item.text in rendered for item in meeting.utterances if item.id not in cited),
        "P3" in rendered,
        "근거 발화" in rendered,
    ) == (True, False, False, True)


def test_정리는_안건_요약과_안건별_결정_질문을_읽습니다() -> None:
    inputs = MeetingOverviewInputDto(
        (
            OverviewAgendaDto(
                2, "조회 성능", "캐시를 도입합니다.", ("다음 주 배포",), ("용량 상한",)
            ),
        )
    )

    assert render_meeting_overview(inputs) == (
        "[안건]\nT2 조회 성능\n캐시를 도입합니다.\n"
        "[결정·할 일]\nT2 다음 주 배포\n[열린 질문·이슈]\nT2 용량 상한"
    )
