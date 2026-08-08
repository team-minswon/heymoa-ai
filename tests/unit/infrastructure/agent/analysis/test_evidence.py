"""모델이 답한 줄 번호가 세그먼트 id로 되돌아오는가.

**여기가 근거의 전부입니다.** 표와 번호가 갈리면 항목이 엉뚱한 발화를 가리키고, 그
오류는 조용합니다 — 존재하는 번호라 드롭도 안 되고 로그도 안 남습니다.
"""

import logging
from typing import Any

import pytest
from langchain_core.exceptions import OutputParserException
from langgraph.runtime import Runtime

from heymoa.application.policies.sections import AnalysisLimits, SectionPolicy
from heymoa.domain.entities.analysis import MAX_EVIDENCE, MeetingItem
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.section import SectionItems, build_section_node
from heymoa.infrastructure.agent.analysis.state import SECTIONS, TRANSCRIPT
from heymoa.infrastructure.observability import ANALYSIS, TurnMetrics
from tests.doubles.models import Structured, reply
from tests.doubles.ports import Prompts

TABLE = {1: "01JSEGA", 2: "01JSEGB", 3: "01JSEGC", 4: "01JSEGD"}
"""전사 줄 번호 → 세그먼트 id. 렌더가 내는 표와 같은 모양입니다."""

SECTION = SectionPolicy(key="overview", prompt="analysis/overview", model="m", instruction="i")


class _Model(Structured):
    def __init__(self, response: dict[str, Any]) -> None:
        self._response = response

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, Any]:
        return self._response


async def _run(response: dict[str, Any]) -> tuple[tuple[MeetingItem, ...], AnalysisContext]:
    node = build_section_node(
        SECTION,
        _Model(response),  # type: ignore[arg-type]
        Prompts(),
        AnalysisLimits(retry=0, timeout_seconds=5),
    )
    context = AnalysisContext(
        run_key="r-1",
        metrics=TurnMetrics(feature=ANALYSIS, run_key="r-1"),
        segment_ids=TABLE,
    )
    state = await node({TRANSCRIPT: "회의 전사"}, Runtime(context=context))
    items: tuple[MeetingItem, ...] = state[SECTIONS][SECTION.key]
    return items, context


async def _items(response: dict[str, Any]) -> tuple[MeetingItem, ...]:
    items, _ = await _run(response)
    return items


async def test_줄_번호가_세그먼트_id가_된다() -> None:
    items = await _items(reply("결제 실패율이 올랐다", evidence=[1, 2]))

    assert items[0].evidence == ("01JSEGA", "01JSEGB")


async def test_표에_없는_번호는_버린다() -> None:
    """모델이 전사에 없는 줄을 지어냅니다. 그대로 보내면 server의 FK에서 터집니다."""
    items = await _items(reply("결제 실패율이 올랐다", evidence=[1, 9]))

    assert items[0].evidence == ("01JSEGA",)


async def test_없는_번호를_버린_개수를_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """조용히 버리면 "번호를 못 맞춘 것"과 "근거를 아예 안 낸 것"이 안 갈립니다."""
    with caplog.at_level(logging.WARNING):
        await _items(reply("결제 실패율이 올랐다", evidence=[9]))

    assert any("unknown=1" in record.getMessage() for record in caplog.records)


async def test_중복으로_버린_개수를_따로_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """없는 번호와 사유가 다릅니다. 묶어 세면 무엇을 고쳐야 하는지 모릅니다."""
    with caplog.at_level(logging.WARNING):
        await _items(reply("결제 실패율이 올랐다", evidence=[1, 1]))

    assert any("duplicated=1" in record.getMessage() for record in caplog.records)


async def test_상한을_넘겨_버린_개수를_따로_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """자르는 것 자체는 계약을 지키는 일이지만, 조용하면 개수 지시를 안 따르는 모델을
    운영에서 못 봅니다."""
    with caplog.at_level(logging.WARNING):
        await _items(reply("결제 실패율이 올랐다", evidence=[1, 2, 3, 4]))

    assert any("overflowed=1" in record.getMessage() for record in caplog.records)


async def test_같은_줄을_두_번_대면_한_번만_남긴다() -> None:
    """server가 `UNIQUE (item, segment)`를 걸어서, 중복을 보내면 저장이 통째로 500입니다."""
    items = await _items(reply("결제 실패율이 올랐다", evidence=[1, 1]))

    assert items[0].evidence == ("01JSEGA",)


async def test_근거가_없어도_항목을_버리지_않는다() -> None:
    """근거를 못 찾은 것과 항목이 틀린 것은 다릅니다 (설계 D2)."""
    items = await _items(reply("결제 실패율이 올랐다"))

    assert items[0].content == "결제 실패율이 올랐다"


async def test_없는_번호를_버린_수가_지표로_올라간다() -> None:
    """**로그는 실행 하나를 파고들 때만 봅니다.** 근거가 전량 드롭되는 회귀는 지표가
    "모델이 근거를 안 냄"과 갈라 주지 않으면 아무도 못 봅니다."""
    _, context = await _run(reply("결제 실패율이 올랐다", evidence=[9]))

    assert context.metrics.dropped_unknown == 1


async def test_중복으로_버린_수가_지표로_올라간다() -> None:
    _, context = await _run(reply("결제 실패율이 올랐다", evidence=[1, 1]))

    assert context.metrics.dropped_duplicated == 1


async def test_상한을_넘겨_버린_수가_지표로_올라간다() -> None:
    _, context = await _run(reply("결제 실패율이 올랐다", evidence=[1, 2, 3, 4]))

    assert context.metrics.dropped_overflowed == 1


async def test_버린_것이_없으면_드롭_수가_0이다() -> None:
    _, context = await _run(reply("결제 실패율이 올랐다", evidence=[1, 2]))

    assert context.metrics.dropped_unknown == 0


def test_구조화_출력_스키마가_근거_개수를_막는다() -> None:
    """**가짜 모델을 쓰는 테스트는 스키마를 provider에 안 보냅니다.** 발행되는 모양은
    여기서만 보입니다."""
    schema = SectionItems.model_json_schema()

    assert schema["$defs"]["Item"]["properties"]["evidence"]["maxItems"] == MAX_EVIDENCE


async def test_파싱_실패는_다시_부를_수_있는_예외로_올라간다() -> None:
    """`include_raw=True`는 파싱 실패를 던지지 않고 담아서 줍니다. 여기서 안 올리면
    어긋난 응답이 빈 섹션으로 조용히 성공합니다."""
    broken = {"raw": None, "parsed": None, "parsing_error": OutputParserException("어긋났습니다")}

    with pytest.raises(OutputParserException):
        await _items(broken)
