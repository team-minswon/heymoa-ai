"""모델에게 보이는 핸드오프 선언과 이름 규약.

이름 규약이 여기 하나입니다. 라우팅도 이벤트 변환도 이 함수들로 판정해서, 접두사를
바꿔도 고칠 자리가 이 파일뿐입니다.
"""

import re
from collections.abc import Collection

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import Field, create_model

from heymoa.application.policies.chat import ProviderSpec
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import ToolCall

__all__ = [
    "build_handoff_tool",
    "is_handoff",
    "is_valid_call",
    "provider_from_tool",
    "to_intent_task",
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


def to_intent_task(call: ToolCall) -> tuple[str, str]:
    """`(intent, task)`입니다. `is_valid_call`을 통과한 호출에만 씁니다."""
    args = call["args"]
    return str(args["intent"]), str(args.get("task", "")).strip()


def build_handoff_tool(provider: str, intents: Collection[str]) -> BaseTool:
    choices = tuple(intents)
    pattern = "^(?:" + "|".join(re.escape(intent) for intent in choices) + ")$"
    schema = create_model(
        f"{provider.title()}Handoff",
        intent=(str, Field(pattern=pattern, description=f"허용값: {', '.join(choices)}")),
        task=(
            str,
            Field(
                min_length=1,
                description=(
                    "하위 agent가 이 대화와 근거 없이 이것만 읽고 수행할 작업입니다. "
                    "번호표(N3·K7) 대신 내용을 풀어 대상·바꿀 내용·기대 결과를 적습니다."
                ),
            ),
        ),
    )

    def handoff(intent: str, task: str) -> str:
        return f"{provider}:{intent}:{task}"

    return StructuredTool.from_function(
        func=handoff,
        name=tool_name(provider),
        description=(
            f"{provider} 작업(조회·만들기·고치기)을 하위 agent에 넘깁니다. "
            "쓰기는 사용자가 승인해야 실행되고, 결과는 요약으로 돌아옵니다."
        ),
        args_schema=schema,
    )
