"""모델에게 보이는 핸드오프 선언과 이름 규약.

이름 규약이 여기 하나입니다. 라우팅도 이벤트 변환도 이 함수들로 판정해서, 접두사를
바꿔도 고칠 자리가 이 파일뿐입니다.
"""

import re
from collections.abc import Collection, Mapping

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import Field, create_model

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import ToolCall
from heymoa.infrastructure.rendering.data_tags import fence, neutralize

__all__ = [
    "build_handoff_tool",
    "is_handoff",
    "is_valid_call",
    "provider_from_tool",
    "to_intent_brief",
    "tool_name",
]

PREFIX = "handoff_"


def tool_name(provider: str) -> str:
    return f"{PREFIX}{provider}"


def is_handoff(name: str) -> bool:
    return name.startswith(PREFIX)


def provider_from_tool(name: str) -> str | None:
    return name.removeprefix(PREFIX) if is_handoff(name) else None


def is_valid_call(call: ToolCall, spec: ProviderSpec) -> bool:
    """인자가 쓸 만한가. 틀리면 이 갈래가 맡지 않습니다.

    스키마의 `pattern`·`min_length`가 있어도 모델이 그것을 어긴 호출을 냅니다.
    맡아 놓고 안에서 터지면 `prep`이 예외를 내고 턴이 통째로 죽습니다.
    """
    args = call.get("args")
    if not isinstance(args, dict):
        return False
    return args.get("intent") in spec.intents and bool(str(args.get("task", "")).strip())


_FIELDS = ("target", "task", "expected")
"""하위 agent 가 읽는 칸입니다. 제목은 문구 파일의 `chat/handoff/<칸>` 이고 provider 프롬프트가 그 제목으로 칸을 가리킵니다."""

BACKGROUND = "background"
"""근거 요약 칸입니다. 회의에서 옮긴 말이라 지시 칸과 달리 자료 태그로 감쌉니다."""


def to_intent_brief(call: ToolCall, phrases: Mapping[str, str]) -> tuple[str, str]:
    """`(intent, 하위 agent 가 읽을 글)`입니다. `is_valid_call`을 통과한 호출에만 씁니다.

    옛 checkpoint 의 호출은 `task` 하나뿐이라 「할 일」 칸만 섭니다. 칸 안의 꺾쇠는 바꿔서
    오케스트레이터가 옮긴 말이 태그를 만들지 못하게 합니다.
    """
    args = call["args"]
    sections = [
        f"## {phrases[f'chat/handoff/{key}']}\n{neutralize(text)}"
        for key in _FIELDS
        if (text := str(args.get(key) or "").strip())
    ]
    if background := str(args.get(BACKGROUND) or "").strip():
        sections.append(f"## {phrases['chat/handoff/background']}\n{fence(BACKGROUND, background)}")
    return str(args["intent"]), "\n\n".join(sections)


def build_handoff_tool(provider: str, intents: Collection[str]) -> BaseTool:
    choices = tuple(intents)
    pattern = "^(?:" + "|".join(re.escape(intent) for intent in choices) + ")$"
    schema = create_model(
        f"{provider.title()}Handoff",
        intent=(str, Field(pattern=pattern, description=f"허용값: {', '.join(choices)}")),
        target=(str, Field(description="대상입니다. 팀·저장소·이슈를 이름으로 적습니다.")),
        task=(
            str,
            Field(
                min_length=1,
                description="할 일입니다. 만들거나 바꿀 내용(제목·본문·담당·기한)을 풀어 적습니다.",
            ),
        ),
        expected=(str, Field(description="기대 결과입니다. 돌려받을 것을 한 줄로 적습니다.")),
        background=(
            str,
            Field(
                default="",
                description="근거 요약입니다. 할 일에 필요한 회의 내용만 몇 줄로 옮깁니다.",
            ),
        ),
    )

    def handoff(intent: str, target: str, task: str, expected: str, background: str = "") -> str:
        return f"{provider}:{intent}:{task}"

    return StructuredTool.from_function(
        func=handoff,
        name=tool_name(provider),
        description=(
            f"{provider} 작업(조회·만들기·고치기)을 하위 agent에 넘깁니다. "
            "하위 agent는 이 대화를 못 보고 칸만 읽으니 번호표(N3·K7) 대신 내용을 풀어 적습니다. "
            "쓰기는 사용자가 승인해야 실행되고, 결과는 요약으로 돌아옵니다."
        ),
        args_schema=schema,
    )
