"""모델이 답한 줄 번호가 세그먼트 id로 되돌아오는가.

**여기가 근거의 전부입니다.** 표와 번호가 갈리면 항목이 엉뚱한 발화를 가리키고, 그
오류는 조용합니다 — 존재하는 번호라 드롭도 안 되고 로그도 안 남습니다.
"""

import logging
from typing import Any

import pytest
from langchain_core.exceptions import OutputParserException
from langgraph.runtime import Runtime

from heymoa.application.identifiers.ordinals import OrdinalTable
from heymoa.application.policies.sections import AnalysisLimits, SectionPolicy
from heymoa.domain.entities.analysis import MAX_EVIDENCE, MeetingItem
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.section import (
    SectionItems,
    build_section_node,
    section_schema,
)
from heymoa.infrastructure.agent.analysis.state import SECTIONS, TRANSCRIPT
from heymoa.infrastructure.observability import ANALYSIS, TurnMetrics
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.models import Structured, reply
from tests.doubles.ports import Prompts
from tests.factories.policies import limits

TABLE = {1: "01JSEGA", 2: "01JSEGB", 3: "01JSEGC", 4: "01JSEGD"}
"""전사 줄 번호 → 세그먼트 id. 렌더가 내는 표와 같은 모양입니다."""

SECTION = SectionPolicy(key="overview", prompt="analysis/overview", model="test/m", instruction="i")


class _Model(Structured):
    def __init__(self, response: dict[str, Any]) -> None:
        self._response = response

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, Any]:
        return self._response


async def _run(
    response: dict[str, Any],
    max_items: int = 5,
    max_evidence: int = MAX_EVIDENCE,
    segment_texts: dict[str, str] | None = None,
) -> tuple[tuple[MeetingItem, ...], AnalysisContext]:
    node = build_section_node(
        SECTION,
        _Model(response),  # type: ignore[arg-type]
        Prompts(),
        limits(retry=0, timeout_seconds=5, max_items=max_items, max_evidence=max_evidence),
    )
    context = AnalysisContext(
        run_key="r-1",
        metrics=TurnMetrics(feature=ANALYSIS, run_key="r-1"),
        segments=OrdinalTable(TABLE.values()),
        segment_texts=segment_texts or {},
    )
    state = await node({TRANSCRIPT: "회의 전사"}, Runtime(context=context))
    items: tuple[MeetingItem, ...] = state[SECTIONS][SECTION.key]
    return items, context


async def _items(
    response: dict[str, Any], max_items: int = 5, max_evidence: int = MAX_EVIDENCE
) -> tuple[MeetingItem, ...]:
    items, _ = await _run(response, max_items, max_evidence)
    return items


async def test_줄_번호가_세그먼트_id가_된다() -> None:
    items = await _items(reply("결제 실패율이 올랐다", evidence=[1, 2]))

    assert items[0].evidence == ("01JSEGA", "01JSEGB")


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("- **결정** 롤백 기준 확정", "**결정** 롤백 기준 확정"),
        ("## 결제 실패율 4% 롤백 기준 확정", "결제 실패율 4% 롤백 기준 확정"),
        ("1. 첫 줄\n2. 둘째 줄", "첫 줄 둘째 줄"),
    ],
)
async def test_항목_본문의_목록_기호와_제목은_코드가_벗긴다(raw: str, expected: str) -> None:
    """화면이 목록을 따로 그립니다. 형식을 모델에게 시키는 대신 여기서 맞춥니다."""
    items = await _items(reply(raw, evidence=[1]))

    assert items[0].content == expected


async def test_항목의_말을_하나도_안_담은_근거_줄은_떼고_센다() -> None:
    """근거를 잘못 댄 줄은 항목을 남기고 근거만 뗍니다. eval 규칙이 하던 대조를 코드가 합니다."""
    texts = {"01JSEGA": "결제 실패율이 4%로 올랐습니다", "01JSEGB": "점심은 떡볶이로 하죠"}

    items, context = await _run(reply("결제 실패율이 올랐다", evidence=[1, 2]), segment_texts=texts)

    assert (items[0].evidence, context.metrics.dropped_unsupported) == (("01JSEGA",), 1)


async def test_본문_표가_없으면_근거를_대조하지_않는다() -> None:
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


async def test_근거_상한을_낮추면_그_수만큼만_남긴다() -> None:
    """**손잡이를 내려도 계약 상수로 자르면 안 듣습니다.**

    스키마는 상한을 실어 보내지만 모델이 그것을 어긴 답이 나오고, 그때 자르는 자리가
    설정을 안 보면 손잡이가 한쪽 경로에서만 있는 셈이 됩니다.
    """
    items = await _items(reply("결제 실패율이 올랐다", evidence=[1, 2, 3]), max_evidence=2)

    assert items[0].evidence == ("01JSEGA", "01JSEGB")


async def test_근거_상한을_낮춰_버린_수도_같이_센다() -> None:
    """자른 것을 안 세면 상한을 내린 뒤 무엇이 사라졌는지 운영에서 못 봅니다."""
    _, context = await _run(reply("결제 실패율이 올랐다", evidence=[1, 2, 3]), max_evidence=2)

    assert context.metrics.dropped_overflowed == 1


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


async def test_근거가_전량_드롭되면_근거_수가_0으로_남는다() -> None:
    """드롭 수와 짝을 이뤄야 "우리가 버렸다"가 읽힙니다. 근거 수만 보면 모델이 안 낸
    것과 같은 그림입니다."""
    _, context = await _run(reply("결제 실패율이 올랐다", evidence=[9]))

    assert context.metrics.evidence == 0


async def test_모델이_근거를_안_내면_드롭_수도_0이다() -> None:
    """근거 수 0이 같아도 드롭 수가 갈라 줍니다. 이 둘이 같은 값을 내면 성공 기준 1이
    무너집니다."""
    _, context = await _run(reply("결제 실패율이 올랐다"))

    assert context.metrics.dropped_unknown == 0


async def test_한_섹션의_드롭_수가_사유별로_따로_쌓인다() -> None:
    """한 응답이 세 사유를 같이 냅니다. 합쳐 세면 어디를 고칠지 모릅니다."""
    _, context = await _run(reply("결제 실패율이 올랐다", evidence=[1, 1, 2, 3, 4, 9]))
    metrics = context.metrics

    assert (metrics.dropped_unknown, metrics.dropped_duplicated, metrics.dropped_overflowed) == (
        1,
        1,
        1,
    )


async def test_항목이_여럿이면_드롭_수를_합해_센다() -> None:
    """항목마다 따로 되돌리므로, 마지막 항목 것만 남기는 실수가 여기서 드러납니다."""
    _, context = await _run(reply("항목 하나", "항목 둘", evidence=[9]))

    assert context.metrics.dropped_unknown == 2


def test_구조화_출력_스키마가_근거_개수를_막는다() -> None:
    """**가짜 모델을 쓰는 테스트는 스키마를 provider에 안 보냅니다.** 발행되는 모양은
    여기서만 보입니다."""
    schema = section_schema(limits()).model_json_schema()

    assert schema["$defs"]["Item"]["properties"]["evidence"]["maxItems"] == MAX_EVIDENCE


def test_구조화_출력_스키마가_항목_개수를_막는다() -> None:
    """개수를 프롬프트에만 적으면 모델이 무시해도 아무도 빨개지지 않습니다."""
    schema = section_schema(limits(max_items=5)).model_json_schema()

    assert schema["properties"]["items"]["maxItems"] == 5


def test_배포_정책이_개요는_다섯_실행항목은_열둘_결정은_열여섯까지_보존한다() -> None:
    """긴 회의의 결정이 상한을 채우면 뒤의 MUST가 구조적으로 사라집니다. 100발화 넘는 회의가
    결정 12개에서 포화했습니다(eval long-commerce-release)."""
    policy = load_policies().analysis

    actual = {
        section.key: section_schema(policy.limits_for(section)).model_json_schema()["properties"][
            "items"
        ]["maxItems"]
        for section in policy.sections
    }

    assert actual == {"overview": 5, "action_items": 12, "decisions": 16}


def test_근거를_넷_댄_응답도_파싱은_통과한다() -> None:
    """스키마는 막고 파싱은 관대합니다. 검증으로 걸면 지시를 조금 어긴 답 하나에 섹션이
    통째로 재시도되고, 자르기 폴백과 `overflowed` 계수기가 도달 불가가 됩니다."""
    parsed = SectionItems.model_validate(
        {"items": [{"content": "본문", "evidence": [1, 2, 3, 4], "source_candidates": []}]}
    )

    assert len(parsed.items[0].evidence) == 4


def test_근거_상한을_낮추면_스키마도_따라_내려간다() -> None:
    """설정을 손잡이로 뺐는데 스키마가 `MAX_EVIDENCE`를 그대로 보고 있으면, 값을 내려도
    모델은 3개를 냅니다. 기본값이 3이라 다른 테스트는 이것을 못 가릅니다."""
    tight = AnalysisLimits(retry=0, timeout_seconds=5, max_items=5, max_evidence=2)

    schema = section_schema(tight).model_json_schema()

    assert schema["$defs"]["Item"]["properties"]["evidence"]["maxItems"] == 2


async def test_지은_스키마로_온_응답도_파싱을_통과한다() -> None:
    """**섹션마다 스키마를 지으면서 가장 조용해진 자리입니다.** 진짜 모델은 지은 타입으로
    답하는데, `_parsed`가 모듈 상수만 보면 모든 섹션이 파싱 실패로 떨어집니다."""
    built = section_schema(limits()).model_validate(
        {"items": [{"content": "결제 실패율이 올랐다", "evidence": [1], "source_candidates": []}]}
    )

    items = await _items({"raw": None, "parsed": built, "parsing_error": None})

    assert items[0].evidence == ("01JSEGA",)


async def test_항목이_상한을_넘으면_자른다() -> None:
    """스키마가 막아도 모델이 더 낼 수 있습니다. 안 자르면 계약에 없는 개수가 그대로
    server로 나갑니다."""
    items = await _items(reply("항목 하나", "항목 둘", "항목 셋", evidence=[1]), max_items=2)

    assert len(items) == 2


async def test_항목을_자른_수를_로그에_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """조용히 자르면 상한이 너무 낮아 긴 회의가 반쪽만 남는 것을 운영에서 못 봅니다."""
    with caplog.at_level(logging.WARNING):
        await _items(reply("항목 하나", "항목 둘", evidence=[1]), max_items=1)

    assert any("items_over=1" in record.getMessage() for record in caplog.records)


async def test_항목을_안_자르면_로그를_안_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """정상 응답마다 WARN이 뜨면 진짜 절단이 로그에 묻힙니다."""
    with caplog.at_level(logging.WARNING):
        await _items(reply("항목 하나", "항목 둘", evidence=[1]), max_items=2)

    assert not caplog.records


async def test_항목이_정확히_상한을_채우면_포화로_센다() -> None:
    """초과 절단이 없어도 상한과 같으면 뒤 항목이 눌렸는지 운영에서 다시 봐야 합니다."""
    _, context = await _run(reply("항목 하나", "항목 둘", evidence=[1]), max_items=2)

    assert context.metrics.saturated_sections == 1


async def test_잘린_항목은_항목_수_지표에_안_들어간다() -> None:
    """지표가 낸 것을 세면 잘린 만큼이 부풀어 callback과 어긋납니다."""
    _, context = await _run(reply("항목 하나", "항목 둘", evidence=[1]), max_items=1)

    assert context.metrics.items == 1


async def test_파싱_실패는_다시_부를_수_있는_예외로_올라간다() -> None:
    """`include_raw=True`는 파싱 실패를 던지지 않고 담아서 줍니다. 여기서 안 올리면
    어긋난 응답이 빈 섹션으로 조용히 성공합니다."""
    broken = {"raw": None, "parsed": None, "parsing_error": OutputParserException("어긋났습니다")}

    with pytest.raises(OutputParserException):
        await _items(broken)


async def test_파싱에_실패한_호출의_id도_남는다() -> None:
    """**응답 값이 어떻든 부른 값은 치렀습니다.**

    실패한 호출이 비용 귀속에서 빠지면, 게이트웨이 기록의 그 호출을 아무 자리에도
    못 붙입니다. 재시도로 값을 두 번 치르는 자리라 오히려 여기가 봐야 할 자리입니다.
    """
    broken = {
        **reply("무시됩니다", response_id="gen-1"),
        "parsed": None,
        "parsing_error": OutputParserException("어긋났습니다"),
    }
    node = build_section_node(SECTION, _Model(broken), Prompts(), limits(retry=0))  # type: ignore[arg-type]
    context = AnalysisContext(
        run_key="r-1",
        metrics=TurnMetrics(feature=ANALYSIS, run_key="r-1"),
        segments=OrdinalTable(TABLE.values()),
    )

    with pytest.raises(OutputParserException):
        await node({TRANSCRIPT: "회의 전사"}, Runtime(context=context))

    assert context.metrics.provider_request_ids == ["gen-1"]
