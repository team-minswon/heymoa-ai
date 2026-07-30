"""그래프가 주고받는 상태와 그 키.

**키를 문자열로 흩지 않습니다.** `Final`이면 mypy가 `Literal`로 좁혀서 TypedDict
검사가 그대로 삽니다 — 오타도 타입 불일치도 잡힙니다. 리터럴로 두면 43곳 중 하나를
잘못 써도 런타임까지 갑니다.

**키를 쓰는 노드 쪽에 두지 않은 이유**는 순환입니다. `HANDOFF`는 `branches/handoff`의
`prep`이 쓰고 `providers/nodes`가 읽는데, `branches/handoff`는 이미 `providers`를
import합니다. 반대 방향이 생기면 두 패키지가 서로를 물게 됩니다. `MESSAGES`와
`PROVIDER_MESSAGES`는 애초에 임자가 여럿인 채널이라 어느 노드의 것도 아닙니다.

그래서 스키마와 키를 한 자리에 두고, **누가 쓰는지를 주석이 말합니다.**
"""

from collections.abc import Callable
from typing import Annotated, Any, Final, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from heymoa.domain.value_objects.approval import ApprovalDecision

__all__ = [
    "APPROVALS",
    "HANDOFF",
    "MESSAGES",
    "MESSAGE_ID",
    "PROVIDER_MESSAGES",
    "STEPS",
    "SUMMARY",
    "TURN_CONTENT",
    "AgentState",
    "Handoff",
    "Node",
    "ProviderState",
]

MESSAGES: Final = "messages"
"""부모의 대화 이력입니다. checkpoint에 남습니다.

쓰는 쪽: `orchestrator/model` · `branches/handoff/collect` · `branches/refusal` ·
`branches/direct_tools`(ToolNode). **서브그래프는 못 봅니다** — 이력 오염과 프리필
3배를 막는 격리입니다.
"""

MESSAGE_ID: Final = "message_id"
"""턴 하나의 식별자입니다. `session`이 쓰고 읽습니다."""

TURN_CONTENT: Final = "turn_content"
"""사용자에게 흘린 텍스트를 이어 붙인 것입니다. `TurnFinished`가 이것을 싣습니다.

쓰는 쪽: `orchestrator/model` · `providers/nodes/model`.
"""

HANDOFF: Final = "handoff"
"""이번 핸드오프가 무엇인가. `branches/handoff/prep`이 쓰고 provider 노드들이 읽습니다."""

PROVIDER_MESSAGES: Final = "provider_messages"
"""하위 agent의 이력입니다. 핸드오프마다 `prep`이 비웁니다.

쓰는 쪽: `prep` · `providers/nodes/model` · `providers/nodes/tools`(ToolNode).
"""

APPROVALS: Final = "provider_approvals"
"""`tool_call_id` → 사용자의 결정. `providers/nodes/approval`이 쓰고 `tools`가 읽습니다."""

SUMMARY: Final = "provider_summary"
"""하위 agent가 위로 올리는 한 줄. `providers/nodes/summary`가 쓰고 `collect`가 읽습니다."""

STEPS: Final = "provider_steps"
"""모델을 몇 번 불렀나. `providers/nodes/model`이 올리고 `routing`이 읽습니다."""

type Node = Callable[..., Any]
"""그래프 노드 하나.

LangGraph의 노드 타입은 `context_schema`가 붙으면 입력을 `Never`로 좁혀서, 정확한
서명을 그대로 넘길 수 없습니다. 실제 상태 타입은 각 노드 함수의 서명이 갖고, 이
별칭은 그것을 그래프에 넘길 때만 씁니다.
"""


class Handoff(TypedDict):
    provider: str
    intent: str
    task: str
    tool_call_id: str


class AgentState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    message_id: str
    turn_content: str
    handoff: Handoff
    provider_messages: Annotated[list[AnyMessage], add_messages]
    provider_approvals: dict[str, ApprovalDecision]
    provider_summary: str
    provider_steps: int


class ProviderState(TypedDict, total=False):
    message_id: str
    turn_content: str
    handoff: Handoff
    provider_messages: Annotated[list[AnyMessage], add_messages]
    provider_approvals: dict[str, ApprovalDecision]
    provider_summary: str
    provider_steps: int
