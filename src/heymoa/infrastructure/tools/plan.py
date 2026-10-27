"""오케스트레이터의 계획 도구(`plan_write`, 계약 이름 `plan.write`) 선언입니다. 실행은 계획 갈래가 하고, 여기는 모양과 단계 줄만 갖습니다.

스키마는 strict 라 칸은 provider 가 맞춥니다. enum 칸 옆에 설명을 달면 strict 스키마가 400 으로 깨져서,
enum 의 뜻은 object 설명에 둡니다.
"""

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from langchain_core.tools import BaseTool, StructuredTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel, ConfigDict, Field

from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line

__all__ = [
    "BUNDLE",
    "UNTITLED",
    "WRITE_PLAN",
    "Plan",
    "circled",
    "plan_tool",
    "todo_name",
    "tool_specs",
]

WRITE_PLAN = "plan_write"
"""모델에게 보이는 이름입니다. 계약 이름은 `plan.write` 입니다."""
BUNDLE = "plan.write"

_STRICT = ConfigDict(extra="forbid")


class TodoArgs(BaseModel):
    """할 일 하나입니다. 탐색 하나가 이 할 일 하나를 맡습니다.

    worker 는 맡을 탐색입니다. meetings 는 회의 분석·명제·전사 발언, knowledge 는 선택 프로젝트의 승인 지식,
    workspace 는 할 일·멤버·검토본 같은 워크스페이스의 지금 상태입니다.
    status 는 새로 적는 할 일이면 pending 이고, 다시 계획할 때 이미 끝난 할 일은 계획 절에 적힌 상태(done·failed·blocked)를
    그대로 적습니다. done 으로 적은 할 일은 다시 돌지 않고 발견을 지킵니다.
    """

    model_config = _STRICT

    id: str = Field(description="할 일 번호입니다. 예: t1")
    goal: str = Field(
        description=(
            "원 질문에서 이 탐색이 답할 항목과 범위만 적습니다. 질문에 없는 이유·기한·이력을 "
            "추가하지 않습니다. 예: N1에서 건우 님이 맡은 일"
        )
    )
    headline: str = Field(
        description=(
            "사용자 화면에 서는 한 줄입니다. 회의는 노트 목록의 제목으로 부르고 번호를 쓰지 않습니다. "
            "예: 월요 기획 회의에서 건우 님이 맡은 일"
        )
    )
    worker: Literal["meetings", "knowledge", "workspace"]
    notes: list[str] = Field(
        description='좁힐 회의록 번호입니다. 예: ["N1"]. 좁히지 않으면 빈 목록입니다.'
    )
    depends_on: list[str] = Field(
        description='먼저 끝나야 하는 할 일 번호입니다. 예: ["t1"]. 없으면 빈 목록입니다.'
    )
    status: Literal["pending", "done", "failed", "blocked"]


class Plan(BaseModel):
    """할 일 목록을 적습니다. 다시 부르면 목록을 통째로 바꿉니다(재계획).

    준비된 할 일을 순서대로 실행하고, depends_on 이 있는 할 일은 앞 할 일이 끝난 뒤 돕니다.
    발견은 근거의 계획 절에 할 일마다 붙습니다.
    """

    model_config = _STRICT

    todos: list[TodoArgs] = Field(description="할 일 목록입니다. 목록 순서대로 번호가 붙습니다.")


def plan_tool() -> dict[str, Any]:
    """오케스트레이터에게 바인딩할 계획 도구입니다."""
    tool = convert_to_openai_tool(Plan, strict=True)
    tool["function"]["name"] = WRITE_PLAN
    return tool


def circled(at: int) -> str:
    """할 일 순번 표시입니다. ①부터 ⑳까지이고 그 뒤는 숫자입니다."""
    return chr(0x2460 + at) if 0 <= at < 20 else f"({at + 1})"


def _summarize(args: Mapping[str, Any]) -> str:
    """단계 줄 한 줄입니다. 예: 계획 · 할 일 2개.

    계약상 단계 줄은 한 줄이라 목록은 싣지 않습니다. 할 일 목록은 진행 줄이 마크다운 번호 목록으로 냅니다(`plan_lines`).
    """
    todos = args.get("todos")
    count = sum(isinstance(each, dict) for each in todos) if isinstance(todos, list) else 0
    return (
        card_text("code/chat/card/plan-count", "계획 · 할 일 {count}개").format(count=count)
        if count
        else card_text("code/chat/card/plan", "계획")
    )


def plan_lines(
    todos: Sequence[Mapping[str, Any]], *, phrases: Mapping[str, str] | None = None
) -> str:
    """할 일 목록을 마크다운 번호 목록으로 씁니다. 완료 줄(`1. 완료 — …`)과 같은 번호입니다."""
    return "\n".join(
        f"{at}. {todo_name(each, phrases=phrases)}" for at, each in enumerate(todos, start=1)
    )


UNTITLED = "할 일"
"""사용자용 한 줄이 없는 할 일입니다. 탐색 agent 에게 준 `goal` 은 화면에 싣지 않습니다."""


def todo_name(todo: Mapping[str, Any], *, phrases: Mapping[str, str] | None = None) -> str:
    """할 일이 화면에 서는 이름입니다. 계획 카드와 완료 줄이 같은 이름·같은 번호로 서게 둘이 함께 씁니다."""
    return to_one_line(todo.get("headline")) or (phrases or {}).get(
        "code/chat/card/untitled", UNTITLED
    )


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        def plan_write(todos: list[TodoArgs]) -> str:
            return ""

        return StructuredTool.from_function(
            func=plan_write, name=WRITE_PLAN, description=Plan.__doc__ or "", args_schema=Plan
        )

    return (
        ToolSpec(
            name=BUNDLE,
            bundle=BUNDLE,
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=_summarize,
        ),
    )
