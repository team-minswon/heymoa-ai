"""그래프가 주고받는 상태와 그 키.

키를 문자열로 흩지 않습니다. `Final`이면 mypy가 `Literal`로 좁혀서 TypedDict
검사가 삽니다. 리터럴로 두면 하나를 잘못 써도 런타임까지 갑니다.

키를 쓰는 노드 쪽에 두면 `branches`와 `providers`가 서로를 물게 되고, 임자가 여럿인
채널은 어느 노드의 것도 아닙니다. 그래서 한 자리에 모으고 임자를 아래 주석이 답니다.
"""

import operator
from typing import Annotated, Any, Final, NotRequired, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from heymoa.application.dto.chat_plan import Todo, TodoResult
from heymoa.domain.value_objects.approval import ApprovalDecision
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
"""부모의 대화 이력입니다. checkpoint에 남습니다.

쓰는 쪽: `orchestrator/model` · `branches/handoff/collect` · `branches/refusal` ·
`branches/direct_tools`(ToolNode). 서브그래프는 못 봅니다 — 이력 오염과 프리필
3배를 막는 격리입니다.
"""

MESSAGE_ID: Final = "message_id"
"""턴 하나의 식별자입니다. `session`이 쓰고 읽습니다."""

TURN_CONTENT: Final = "turn_content"
"""사용자에게 흘린 텍스트를 이어 붙인 것입니다. `TurnFinished`가 이것을 싣습니다.

인용 표식을 걷어낸 본문입니다. 표식 있는 전문은 `MESSAGES` 에 남습니다.
쓰는 쪽: `session`(턴 시작에 비움) · `orchestrator/model`. provider 의 문장은 계획이라 안 씁니다.
"""

READ_NOTES: Final = "read_notes"
"""이 턴에 실제로 본 회의록(`id -> 제목`)입니다. `TurnFinished.refs` 가 이것입니다.

승인을 건너 살아남아야 해서 state 에 있습니다. 1차에서 도구로 연 회의록은 재개 때 그 도구가
다시 안 돌아 복구되지 않고, 두 대에서는 프로세스 캐시가 안 맞습니다. `orchestrator/model` 이
state 의 것과 이번 실행의 것(`AgentContext.read_notes`)을 합쳐 반환하고, 새 턴의 입력이
`{}` 로 비웁니다. 리듀서가 아니라 노드가 합치는 이유는 리듀서로는 턴마다 비울 수 없어서입니다.
"""

REFERENCES: Final = "references"
"""대화의 번호표(`ChatReferences.to_state()`)입니다. 새 턴의 입력이 비우지 않습니다.

이력에 지난 턴의 `meeting_summary(note="N1")` 이 남고 승인 재개는 새 프로세스라, 번호가 턴마다 다시
매겨지면 같은 번호가 다른 회의록을 가리킵니다. `orchestrator/model` 이 부를 때마다 state 의 것을
`AgentContext` 에 먼저 깔고, 끝에 통째로 다시 씁니다.
"""

HANDOFF: Final = "handoff"
"""이번 핸드오프가 무엇인가. `branches/handoff/prep`이 쓰고 provider 노드들이 읽습니다."""

PROVIDER_MESSAGES: Final = "provider_messages"
"""하위 agent의 이력입니다. 핸드오프마다 `prep`이 비웁니다.

쓰는 쪽: `prep` · `providers/nodes/model` · `providers/nodes/tools`(ToolNode).
"""

APPROVALS: Final = "provider_approvals"
"""`tool_call_id` → 사용자의 결정. `providers/nodes/approval`이 쓰고 `tools`가 읽습니다."""

APPROVAL_IDS: Final = calls.APPROVAL_IDS
"""`tool_call_id` → 사람이 답한 승인 카드의 id. `providers/nodes/approval`이 재개 값에서 쓰고 heymoa 쓰기 도구가
쿼리 `approvalId` 로 읽습니다. 재개 때 노드가 새로 만드는 id 는 카드의 id 가 아니라 쓰지 않습니다."""

BEFORES: Final = calls.BEFORES
"""`tool_call_id` → 바뀌기 전 값. `providers/nodes/prepare`가 쓰고 승인 카드와 heymoa 쓰기 도구가 읽습니다."""

NAMES: Final = calls.NAMES
"""`tool_call_id` → 대상 id 의 이름. `providers/nodes/prepare`가 쓰고 승인 카드와 heymoa 쓰기 결과가 읽습니다."""

SUMMARY: Final = "provider_summary"
"""하위 agent가 위로 올리는 한 줄. `providers/nodes/summary`가 쓰고 `collect`가 읽습니다."""

STEPS: Final = "provider_steps"
"""모델을 몇 번 불렀나. `providers/nodes/model`·`explorers/model` 이 올리고 루프의 라우팅이 읽습니다."""

REPORTS: Final = "explorer_reports"
"""탐색 agent 가 발견을 몇 번 보고했나. 못 찾은 하위 질문이 남아 돌려보낼 때 `explorers/retry` 가 올립니다."""


PLAN: Final = "plan"
"""이 턴의 할 일 목록입니다. checkpoint 에 남고 메시지 이력에는 쌓이지 않습니다.

쓰는 쪽: `branches/plan`(계획 받기·결과 붙이기) · `session`(턴 시작에 비움). 오케스트레이터는 지시문의
계획 절로 읽습니다.
"""

REPLANS: Final = "plan_revisions"
"""이 턴에 받은 계획 수입니다. 첫 계획을 넘는 만큼이 재계획입니다. `branches/plan` 이 올리고 `session` 이 비웁니다."""

TODO_RESULTS: Final = "todo_results"
"""함께 돈 탐색들이 남긴 결과입니다. 같은 걸음에 여럿이 써서 더해 모으고, `branches/plan` 이 할 일에 붙인 뒤 비웁니다.
계획 갈래 안에서만 살고 오케스트레이터 상태에는 없습니다."""


class Handoff(TypedDict):
    provider: str
    """넘겨받은 하위 agent 의 이름입니다. 탐색 agent 도 여기에 자기 이름을 둡니다."""
    intent: str
    task: str
    """하위 agent 가 읽는 글입니다. 핸드오프 칸을 `tool.to_intent_brief` 가 정해진 모양으로 이은 것이고,
    옛 checkpoint 에는 `task` 인자 그대로 남아 있습니다."""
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
    """탐색 agent 갈래가 호출 하나로 받는 입력입니다. 오케스트레이터 이력은 안 받습니다."""

    handoff: Handoff


class ExplorerOutput(TypedDict, total=False):
    """탐색 agent 가 오케스트레이터에 돌려주는 것은 발견을 담은 답 하나뿐입니다.

    원 도구 결과는 탐색 agent 안에서만 삽니다. 오케스트레이터 이력과 checkpoint 에는 발견만 남습니다.
    """

    messages: Annotated[list[AnyMessage], add_messages]


class TodoOutput(TypedDict, total=False):
    """할 일 하나를 맡은 탐색이 계획 갈래에 돌려주는 것은 결과 하나뿐입니다."""

    todo_results: Annotated[list[TodoResult], operator.add]


class PlanIO(TypedDict, total=False):
    """계획 갈래가 오케스트레이터와 주고받는 칸입니다."""

    messages: Annotated[list[AnyMessage], add_messages]
    plan: list[Todo]
    plan_revisions: int


class PlanState(PlanIO, total=False):
    """계획 갈래 안의 상태입니다. 탐색 결과는 안에서만 모았다 할 일에 붙입니다."""

    todo_results: Annotated[list[TodoResult], operator.add]


class ExplorerState(ExplorerInput, ExplorerOutput, total=False):
    provider_messages: Annotated[list[AnyMessage], add_messages]
    provider_steps: int
    explorer_reports: int
