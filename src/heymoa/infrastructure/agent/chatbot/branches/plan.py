"""계획 갈래. 오케스트레이터의 `plan_write` 을 할 일 목록으로 두고, 의존이 풀린 할 일을 탐색 agent 에 나눠 보냅니다.

```
accept ──▶ dispatch ─┬─ 풀린 할 일 ──▶ worker_<탐색> (함께, 상한까지) ──▶ dispatch
                     └─ 없음 ──▶ 끝 (오케스트레이터가 계획 절을 읽고 다시 돕니다)
```

목록은 그래프 상태(`PLAN`)에 두고 메시지 이력에 쌓지 않습니다. 탐색의 원 도구 결과는 탐색 안에서만 살고,
할 일에는 보고한 발견 줄만 붙습니다. 실행 순서는 코드가 정하고(`services/chat_plan`), 무엇을 할지는 모델이 정합니다.
"""

from collections.abc import Mapping, Sequence
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Overwrite, Send
from pydantic import ValidationError

from heymoa.application.dto.chat_plan import Todo
from heymoa.application.policies.chat import PlanSpec
from heymoa.application.services.chat.plan import UNAVAILABLE, ready, revise_plan, settle
from heymoa.infrastructure.agent.chatbot.branches.explore import TodoGraph, to_brief
from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.state import (
    HANDOFF,
    MESSAGES,
    PLAN,
    REPLANS,
    TODO_RESULTS,
    Handoff,
    PlanIO,
    PlanState,
)
from heymoa.infrastructure.agent.chatbot.tool_output import refuse_call
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.tools.plan import WRITE_PLAN, Plan
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["DISPATCH", "NODE", "build_branch", "worker_node"]

NODE = "planning"
ACCEPT = "accept"
DISPATCH = "dispatch"

ACCEPTED = "할 일 {count}개를 받았습니다. 발견은 근거의 계획 절에 할 일마다 붙습니다."
INVALID = "계획 칸을 읽지 못했습니다. todos 의 칸을 다 채워 다시 부릅니다."
TOO_MANY = "할 일이 {count}개라 실행하지 않았습니다. {limit}개 이하로 묶어 다시 계획합니다."
NO_MORE_REPLANS = (
    "이 턴에는 계획을 더 고칠 수 없어 실행하지 않았습니다. 계획 절에 붙은 발견으로 답합니다."
)
ONE_PLAN = "한 응답에는 계획을 하나만 받습니다. 앞의 계획으로 실행합니다."


def worker_node(explorer: str) -> str:
    return f"worker_{explorer}"


def build_branch(
    workers: Mapping[str, TodoGraph], spec: PlanSpec, *, unavailable: str = UNAVAILABLE
) -> Branch:
    """`workers` 는 할 일을 맡을 탐색 agent 이름과 그 그래프입니다. 이 범위에서 맡길 수 있는 것만 옵니다."""
    graph = StateGraph(
        PlanState, context_schema=AgentContext, input_schema=PlanIO, output_schema=PlanIO
    )
    graph.add_node(ACCEPT, _build_accept(spec))
    graph.add_node(DISPATCH, _build_dispatch(frozenset(workers), unavailable))
    for name, worker in workers.items():
        graph.add_node(worker_node(name), worker)
        graph.add_edge(worker_node(name), DISPATCH)
    graph.add_edge(START, ACCEPT)
    graph.add_edge(ACCEPT, DISPATCH)
    routes = [END, *(worker_node(name) for name in workers)]
    graph.add_conditional_edges(DISPATCH, lambda state: _send_ready(state, spec), routes)
    return Branch(
        name=NODE,
        # 탐색에 승인 대기가 없어 재개할 일이 없습니다. 목록은 오케스트레이터 상태로 돌아가 거기서 남습니다.
        graph=graph.compile(checkpointer=False),
        claims_call=_claims_call,
    )


def _claims_call(call: ToolCall) -> bool:
    return call.get("name") == WRITE_PLAN


def _build_accept(spec: PlanSpec) -> Any:
    def accept(state: PlanState) -> dict[str, Any]:
        """첫 계획 호출을 목록으로 받습니다. 상한을 넘거나 칸이 틀리면 목록을 그대로 두고 그렇다고 답합니다."""
        last = state[MESSAGES][-1]
        calls = (
            [each for each in last.tool_calls if each["name"] == WRITE_PLAN]
            if isinstance(last, AIMessage)
            else []
        )
        first, *rest = calls
        extra = [refuse_call(each, ONE_PLAN) for each in rest]
        revisions = state.get(REPLANS, 0)
        try:
            asked = Plan.model_validate(first["args"]).todos
        except ValidationError:
            return {MESSAGES: [refuse_call(first, INVALID), *extra]}
        if revisions > spec.max_replans:
            return {MESSAGES: [refuse_call(first, NO_MORE_REPLANS), *extra]}
        if len(asked) > spec.max_todos:
            text = TOO_MANY.format(count=len(asked), limit=spec.max_todos)
            return {MESSAGES: [refuse_call(first, text), *extra]}
        todos = [
            Todo(
                id=each.id,
                goal=each.goal,
                headline=each.headline,
                worker=each.worker,
                notes=each.notes,
                depends_on=each.depends_on,
                status=each.status,
                finding="",
            )
            for each in asked
        ]
        plan = revise_plan(state.get(PLAN, []), todos)
        answer = refuse_call(first, ACCEPTED.format(count=len(plan)))
        return {MESSAGES: [answer, *extra], PLAN: plan, REPLANS: revisions + 1}

    return accept


def _build_dispatch(available: frozenset[str], unavailable: str) -> Any:
    def dispatch(state: PlanState) -> dict[str, Any]:
        """끝난 탐색의 결과를 할 일에 붙입니다. 이 범위에 없는 탐색을 맡긴 할 일은 실패로 둡니다."""
        settled = settle(
            state.get(PLAN, []), state.get(TODO_RESULTS, []), available, unavailable=unavailable
        )
        return {PLAN: settled, TODO_RESULTS: Overwrite([])}

    return dispatch


def _send_ready(state: PlanState, spec: PlanSpec) -> str | list[Send]:
    """의존이 풀린 대기 할 일을 상한까지 탐색에 보냅니다. 없으면 오케스트레이터로 돌아갑니다."""
    todos = ready(state.get(PLAN, []), spec.max_parallel_workers)
    if not todos:
        return END
    question = _question(state[MESSAGES])
    by_id = {each["id"]: each for each in state[PLAN]}
    return [
        Send(worker_node(each["worker"]), {HANDOFF: _handoff(each, question, by_id)})
        for each in todos
    ]


def _handoff(todo: Todo, question: str, by_id: Mapping[str, Todo]) -> Handoff:
    brief = to_brief(question, todo["goal"], todo["notes"])
    findings = "\n\n".join(f"## {key}\n{by_id[key]['finding']}" for key in todo["depends_on"])
    if findings:
        brief += "\n\n" + fence("prior_findings", findings)
    return {
        "provider": todo["worker"],
        "intent": "",
        "task": brief,
        "tool_call_id": todo["id"],
        "notes": todo["notes"],
    }


def _question(messages: Sequence[AnyMessage]) -> str:
    """이 턴의 사용자 질문입니다. 탐색은 원 질문과 할 일의 목표를 같이 받습니다."""
    asked = next((each for each in reversed(messages) if isinstance(each, HumanMessage)), None)
    return str(asked.content) if asked is not None else ""
