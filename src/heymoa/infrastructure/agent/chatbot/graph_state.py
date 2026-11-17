"""그래프가 주고받는 상태와 그 키를 정의합니다."""

import operator
from typing import Annotated, Any, Final, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from heymoa.application.dto.chat_plan import Todo, TodoResult
from heymoa.domain.value_objects.chat.approval import ApprovalDecision
from heymoa.infrastructure.tools.heymoa import calls

__all__ = [
    "APPROVALS",
    "APPROVAL_IDS",
    "BEFORES",
    "NAMES",
    "REFERENCES",
    "REPORTS",
    "HANDOFF",
    "MESSAGES",
    "MESSAGE_ID",
    "PLAN",
    "REPLANS",
    "TODO_RESULTS",
    "PROVIDER_MESSAGES",
    "READ_NOTES",
    "STEPS",
    "SUMMARY",
    "TURN_CONTENT",
    "AgentState",
    "ExplorerInput",
    "ExplorerState",
    "Handoff",
    "PlanIO",
    "PlanState",
    "ProviderState",
    "TodoOutput",
]

MESSAGES: Final = "messages"
"""부모의 대화 이력입니다. checkpoint 에 남습니다."""

MESSAGE_ID: Final = "message_id"
"""턴 하나의 식별자입니다."""

TURN_CONTENT: Final = "turn_content"
"""사용자에게 흘린 텍스트를 이어 붙인 것입니다. 인용 표식을 걷어낸 본문이고 `TurnFinished` 가 싣습니다."""

READ_NOTES: Final = "read_notes"
"""이 턴에 실제로 본 회의록(`id -> 제목`)입니다. `TurnFinished.refs` 가 됩니다."""

REFERENCES: Final = "references"
"""대화의 번호표(`ChatReferences.to_state()`)입니다. 새 턴의 입력이 비우지 않습니다."""

HANDOFF: Final = "handoff"
"""이번 핸드오프의 내용입니다."""

PROVIDER_MESSAGES: Final = "provider_messages"
"""하위 agent 의 이력입니다. 핸드오프마다 `prep` 이 비웁니다."""

APPROVALS: Final = "provider_approvals"
"""`tool_call_id` 별 사용자의 결정입니다."""

APPROVAL_IDS: Final = calls.APPROVAL_IDS
"""`tool_call_id` 별 사람이 답한 승인 카드의 id 입니다."""

BEFORES: Final = calls.BEFORES
"""`tool_call_id` 별 바뀌기 전 값입니다."""

NAMES: Final = calls.NAMES
"""`tool_call_id` 별 대상 id 의 이름입니다."""

SUMMARY: Final = "provider_summary"
"""하위 agent 가 위로 올리는 한 줄입니다."""

STEPS: Final = "provider_steps"
"""모델을 부른 횟수입니다."""

REPORTS: Final = "explorer_reports"
"""탐색 agent 가 발견을 보고한 횟수입니다."""


PLAN: Final = "plan"
"""이 턴의 할 일 목록입니다. checkpoint 에 남고 메시지 이력에는 쌓이지 않습니다."""

REPLANS: Final = "plan_revisions"
"""이 턴에 받은 계획 수입니다. 첫 계획을 넘는 만큼이 재계획입니다."""

TODO_RESULTS: Final = "todo_results"
"""함께 돈 탐색들이 남긴 결과입니다. 계획 갈래 안에서만 씁니다."""


class Handoff(TypedDict):
    provider: str
    """넘겨받은 하위 agent 의 이름입니다. 탐색 agent 도 여기에 자기 이름을 둡니다."""
    intent: str
    task: str
    """하위 agent 가 읽는 글입니다. 핸드오프 칸을 `tool.to_intent_brief` 가 이은 것입니다."""
    tool_call_id: str
    notes: NotRequired[list[str]]
    """탐색을 좁힐 회의록 번호입니다. 있으면 탐색 안의 전사·명제 검색이 이 회의들로 좁혀집니다."""


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    plan: list[Todo]
    plan_revisions: int
    message_id: str
    turn_content: str
    read_notes: dict[str, str]
    references: dict[str, list[Any]]
    handoff: Handoff
    provider_messages: Annotated[list[AnyMessage], add_messages]
    provider_approvals: dict[str, ApprovalDecision]
    provider_approval_ids: dict[str, str]
    provider_befores: dict[str, Any]
    provider_names: dict[str, dict[str, str]]
    provider_summary: str
    provider_steps: int


class ProviderState(TypedDict, total=False):
    message_id: str
    turn_content: str
    handoff: Handoff
    provider_messages: Annotated[list[AnyMessage], add_messages]
    provider_approvals: dict[str, ApprovalDecision]
    provider_approval_ids: dict[str, str]
    provider_befores: dict[str, Any]
    provider_names: dict[str, dict[str, str]]
    provider_summary: str
    provider_steps: int


class ExplorerInput(TypedDict):
    """탐색 agent 갈래가 호출 하나로 받는 입력입니다."""

    handoff: Handoff


class ExplorerOutput(TypedDict, total=False):
    """탐색 agent 가 오케스트레이터에 돌려주는 발견을 담은 답 하나입니다."""

    messages: Annotated[list[AnyMessage], add_messages]


class TodoOutput(TypedDict, total=False):
    """할 일 하나를 맡은 탐색이 계획 갈래에 돌려주는 결과 하나입니다."""

    todo_results: Annotated[list[TodoResult], operator.add]


class PlanIO(TypedDict, total=False):
    """계획 갈래가 오케스트레이터와 주고받는 칸입니다."""

    messages: Annotated[list[AnyMessage], add_messages]
    plan: list[Todo]
    plan_revisions: int


class PlanState(PlanIO, total=False):
    """계획 갈래 안의 상태입니다."""

    todo_results: Annotated[list[TodoResult], operator.add]


class ExplorerState(ExplorerInput, ExplorerOutput, total=False):
    provider_messages: Annotated[list[AnyMessage], add_messages]
    provider_steps: int
    explorer_reports: int
