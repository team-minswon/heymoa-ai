"""안건 요약 세 호출의 어댑터는 번호를 옮기고 새어 나온 명제 번호만 지웁니다. 해석은 하지 않습니다."""

from typing import Any

import pytest
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.runnables import RunnableLambda
from tests.unit.infrastructure.agent.meeting_analysis.test_meeting_model import Model, build

from heymoa.application.dto.meeting_analysis.agenda import (
    AgendaReadingInputDto,
    ConclusionChangeDraftDto,
    DecisionSynthesisInputDto,
    NumberedSentenceDraftDto,
    ReconciliationInputDto,
    TopicLineDraftDto,
    TopicOverviewDto,
)
from heymoa.application.dto.meeting_analysis.input import MeetingInputDto, MeetingProposalDto
from heymoa.application.dto.meeting_analysis.summary import SummarySentenceDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.infrastructure.agent.analysis.agenda import (
    reading_output,
    reconciliation_output,
    synthesis_output,
)


def ordered(meeting: MeetingInputDto) -> tuple[MeetingProposalDto, ...]:
    return meeting.current_items


def reading_input(meeting: MeetingInputDto) -> AgendaReadingInputDto:
    first, second, *_ = meeting.current_items
    return AgendaReadingInputDto(meeting, (first, second))


def sentence(text: str, *labels: str) -> dict[str, Any]:
    return {"text": text, "proposals": list(labels)}


async def test_안건_해석의_번호를_옮기고_문장의_명제_번호를_지웁니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(
        {
            "title": "캐시 도입",
            "description": [sentence("(P1, P2) 반복 조회가 느렸습니다 P2.", "P1", "P2")],
            "conclusions": [sentence("캐시를 도입합니다.", "P1")],
            "open_items": [],
        }
    )

    draft = await build(model).read_agenda(reading_input(meeting), Tsid(9))

    assert (draft.description, draft.conclusions) == (
        (NumberedSentenceDraftDto("반복 조회가 느렸습니다.", (1, 2)),),
        (NumberedSentenceDraftDto("캐시를 도입합니다.", (1,)),),
    )


async def test_결정_종합의_번호를_옮기고_제목의_명제_번호를_지웁니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(
        {
            "headline": "캐시 도입 결정 [D1]",
            "decisions": [sentence("캐시를 도입합니다.", "D1")],
            "topic_lines": [],
        }
    )
    inputs = DecisionSynthesisInputDto(ordered(meeting)[:2], ())

    draft = await build(model).synthesize_decisions(inputs, Tsid(9))

    assert (draft.headline, draft.decisions) == (
        "캐시 도입 결정",
        (NumberedSentenceDraftDto("캐시를 도입합니다.", (1,)),),
    )


async def test_해석_렌더는_단위_명제와_그_인용_발화만_싣습니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model({"title": "t", "description": [], "conclusions": [], "open_items": []})
    inputs = reading_input(meeting)

    await build(model).read_agenda(inputs, Tsid(9))

    rendered = model.messages[-1].content
    cited = {c.segment_id for p in inputs.proposals for c in p.citations}
    texts = [u.text for u in meeting.utterances if u.id in cited]
    others = [u.text for u in meeting.utterances if u.id not in cited]
    assert (
        all(text in rendered for text in texts),
        any(text in rendered for text in others),
        "P3" in rendered,
    ) == (True, False, False)


async def test_스키마에_없는_출력은_구조화_출력_거절입니다(meeting: MeetingInputDto) -> None:
    model = Model(
        {
            "title": "범위 밖",
            "description": [sentence("캐시를 도입합니다.", "P99")],
            "conclusions": [],
            "open_items": [],
        }
    )

    with pytest.raises(ValueError):
        await build(model).read_agenda(reading_input(meeting), Tsid(9))


def pieces(meeting: MeetingInputDto) -> ReconciliationInputDto:
    first, second, *_ = meeting.current_items
    return ReconciliationInputDto(
        (
            (0, SummarySentenceDto("일반 배터리를 씁니다.", (first.reference,))),
            (1, SummarySentenceDto("손 발전기를 씁니다.", (second.reference,))),
        )
    )


async def test_조각_결론_대조의_번호를_옮기고_경위의_결론_번호를_지웁니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model(
        {"changes": [{"earlier": "C1", "later": "C2", "note": "C1 에서 바꿨습니다 (C2)."}]}
    )

    draft = await build(model).reconcile_conclusions(pieces(meeting), Tsid(9))

    assert draft.changes == (ConclusionChangeDraftDto(1, 2, "에서 바꿨습니다."),)


async def test_대조_렌더는_조각마다_결론을_이어_붙인_번호로_싣습니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model({"changes": []})

    await build(model).reconcile_conclusions(pieces(meeting), Tsid(9))

    rendered = model.messages[-1].content
    assert (
        "[조각 1]\nC1 일반 배터리를 씁니다." in rendered,
        "[조각 2]\nC2 손 발전기를 씁니다." in rendered,
    ) == (True, True)


def test_대조_번호는_입력_결론_번호만_고를_수_있습니다() -> None:
    schema = reconciliation_output(2).model_json_schema()
    change = schema["$defs"]["ConclusionChangeOutput"]["properties"]
    assert (change["earlier"]["enum"], change["later"]["enum"]) == (["C1", "C2"], ["C1", "C2"])


def test_해석_근거_번호는_입력_번호만_고르고_빈_배열도_받습니다() -> None:
    """근거가 빈 문장은 application 이 그 문장만 버립니다. 스키마가 막으면 해석 전체가 떨어집니다."""
    schema = reading_output(2).model_json_schema()
    proposals = schema["$defs"]["SentenceOutput"]["properties"]["proposals"]
    assert (proposals["items"]["enum"], "minItems" in proposals) == (["P1", "P2"], False)


def test_결정_목록은_도입_상한까지입니다() -> None:
    schema = synthesis_output(4, 2, 1).model_json_schema()
    assert schema["properties"]["decisions"]["maxItems"] == 2


@pytest.mark.parametrize(
    ("text", "stripped"),
    [
        ("(P1, P2) 캐시를 도입합니다.", "캐시를 도입합니다."),
        ("캐시를 도입합니다 [D3·D4].", "캐시를 도입합니다."),
        ("P12 결정을 따릅니다", "결정을 따릅니다"),
        ("PDF 파일을 공유합니다.", "PDF 파일을 공유합니다."),
    ],
)
async def test_명제_번호만_지우고_다른_글자는_남깁니다(
    meeting: MeetingInputDto, text: str, stripped: str
) -> None:
    model = Model({"title": text, "description": [], "conclusions": [], "open_items": []})

    draft = await build(model).read_agenda(reading_input(meeting), Tsid(9))

    assert draft.title == stripped


class Nested(BaseCallbackHandler):
    """바깥 실행 아래에서 시작한 실행의 이름을 적습니다."""

    def __init__(self) -> None:
        self.names: list[str | None] = []

    def on_chain_start(self, serialized: Any, inputs: Any, **kwargs: Any) -> None:
        if kwargs.get("parent_run_id") is not None:
            self.names.append(kwargs.get("name"))


async def test_그래프_노드_안의_모델_호출은_노드의_trace_아래로_이어집니다(
    meeting: MeetingInputDto,
) -> None:
    model = Model({"title": "t", "description": [], "conclusions": [], "open_items": []})
    generator = build(model)
    nested = Nested()

    async def node(_: object) -> None:
        await generator.read_agenda(reading_input(meeting), Tsid(9))

    await RunnableLambda(node).ainvoke(None, {"callbacks": [nested]})

    assert "generate-meeting-agenda_reading" in nested.names


def test_주제_한_줄은_입력_주제_번호만_고릅니다() -> None:
    schema = synthesis_output(4, 2, 2).model_json_schema()
    assert schema["$defs"]["TopicLineOutput"]["properties"]["topic"]["enum"] == ["T1", "T2"]


async def test_주제_한_줄의_번호를_옮기고_명제_번호를_지웁니다(meeting: MeetingInputDto) -> None:
    model = Model(
        {
            "headline": "캐시",
            "decisions": [],
            "topic_lines": [{"topic": "T1", "text": "반복 조회가 병목이다 (D1)"}],
        }
    )
    topic = TopicOverviewDto(1, "조회 성능", (), ())
    inputs = DecisionSynthesisInputDto(ordered(meeting)[:2], (), (topic,))

    draft = await build(model).synthesize_decisions(inputs, Tsid(9))

    assert draft.topic_lines == (TopicLineDraftDto(1, "반복 조회가 병목이다"),)
