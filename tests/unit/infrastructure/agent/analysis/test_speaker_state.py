"""화자 상태가 섹션 지시까지 흐르는가 (APP-423).

**틀린 담당자가 박히는 것이 담당자가 비는 것보다 나쁩니다.** 화자를 모르는 전사에
「담당자를 뽑아라」 하면 모델이 「배포는 제가 할게요」의 「제가」에 앞 문맥의 이름을
끌어다 붙입니다. 그것을 막는 문단이 실제로 실려 나가는지를 여기서 봅니다.

**붙는 자리도 함께 봅니다.** 전사보다 앞에 두면 세 섹션이 같은 전사를 쓰고도 프롬프트
캐시 접두사가 갈립니다 — 기능은 멀쩡한데 비용만 세 배가 되고, 응답만 봐서는 안 보입니다.
"""

from typing import Any

import pytest
from langchain_core.messages import BaseMessage
from langgraph.runtime import Runtime

from heymoa.application.policies.sections import SectionPolicy
from heymoa.domain.value_objects.speaker_state import SpeakerState
from heymoa.infrastructure.agent.analysis.runtime import AnalysisContext
from heymoa.infrastructure.agent.analysis.section import build_section_node
from heymoa.infrastructure.agent.analysis.state import TRANSCRIPT
from heymoa.infrastructure.observability import ANALYSIS, TurnMetrics
from tests.doubles.models import Structured, reply
from tests.doubles.ports import Prompts

TRANSCRIPT_TEXT = "[1] 김민수: 배포는 제가 할게요"

SECTION = SectionPolicy(
    key="action_items",
    prompt="analysis/action_items",
    model="test/m",
    instruction="위 회의에서 나온 실행 항목을 뽑아라.",
    speaker_instructions={
        SpeakerState.NONE: "담당자는 본문에 이름이 명시된 경우에만 적는다.",
        SpeakerState.LABELED: "담당자에 화자 라벨을 그대로 적는다.",
        SpeakerState.NAMED: "담당자에 화자 이름을 적는다.",
    },
)


class _Recorder(Structured):
    """무엇을 어떤 순서로 보냈는지 붙잡습니다."""

    def __init__(self) -> None:
        self.messages: list[BaseMessage] = []

    async def ainvoke(self, messages: object, config: object = None) -> dict[str, Any]:
        assert isinstance(messages, list)
        self.messages = messages
        return reply("배포 스크립트 수정")


async def _sent(speaker_state: SpeakerState) -> list[BaseMessage]:
    from tests.factories.policies import limits

    model = _Recorder()
    node = build_section_node(
        SECTION,
        model,  # type: ignore[arg-type]
        Prompts(),
        limits(retry=0, timeout_seconds=5),
    )
    context = AnalysisContext(
        run_key="r-1",
        metrics=TurnMetrics(feature=ANALYSIS, run_key="r-1"),
        speaker_state=speaker_state,
    )
    await node({TRANSCRIPT: TRANSCRIPT_TEXT}, Runtime(context=context))
    return model.messages


@pytest.mark.parametrize(
    ("speaker_state", "expected"),
    [
        (SpeakerState.NONE, "본문에 이름이 명시된 경우에만"),
        (SpeakerState.LABELED, "화자 라벨을 그대로"),
        (SpeakerState.NAMED, "화자 이름을 적는다"),
    ],
)
async def test_상태마다_다른_문단이_실린다(speaker_state: SpeakerState, expected: str) -> None:
    messages = await _sent(speaker_state)

    assert expected in str(messages[-1].content)


async def test_문단은_전사보다_뒤에_붙는다() -> None:
    """**여기가 급소입니다.** 앞에 두면 세 섹션의 프롬프트 캐시가 통째로 죽습니다.

    캐시 적중 자체는 provider가 세는 값이라 가짜 모델로 못 잽니다. 그 대신 접두사가
    갈리지 않는다는 것 — 화자 문단이 **마지막** 메시지에만 있다는 것 — 을 지킵니다.
    """
    messages = await _sent(SpeakerState.NAMED)

    transcript_at = next(i for i, m in enumerate(messages) if TRANSCRIPT_TEXT in str(m.content))
    speaker_at = next(i for i, m in enumerate(messages) if "화자 이름을 적는다" in str(m.content))

    assert speaker_at > transcript_at
    assert speaker_at == len(messages) - 1


async def test_기본_상태는_추측을_막는_문단이다() -> None:
    """`AnalysisContext`를 그냥 만들면 `NONE`입니다. 옛 heymoa-server가 그 경로입니다."""
    from tests.factories.policies import limits

    model = _Recorder()
    node = build_section_node(SECTION, model, Prompts(), limits(retry=0, timeout_seconds=5))  # type: ignore[arg-type]
    await node(
        {TRANSCRIPT: TRANSCRIPT_TEXT},
        Runtime(
            context=AnalysisContext(
                run_key="r-1", metrics=TurnMetrics(feature=ANALYSIS, run_key="r-1")
            )
        ),
    )

    assert "본문에 이름이 명시된 경우에만" in str(model.messages[-1].content)
