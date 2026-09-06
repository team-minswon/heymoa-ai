"""승인 노드. **`interrupt` 말고 아무것도 두지 않습니다.**

재개하면 이 노드가 처음부터 다시 실행됩니다. 부수 효과(감사 기록·외부 호출)를
여기 섞으면 재개할 때마다 반복됩니다. 실행은 다음 노드가 합니다.
"""

import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.types import interrupt
from tsidpy import TSID

from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequest
from heymoa.infrastructure.agent.chatbot.state import APPROVALS, PROVIDER_MESSAGES, ProviderState
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.tools.catalog import ToolCatalog

__all__ = ["ASKED_AT", "build_approval_node"]

ASKED_AT = "asked_at"
"""카드를 낸 벽시계 시각(초)입니다. interrupt payload 에 실려 checkpoint 에 남으므로 재개 조각이
다른 프로세스여도 사람이 기다린 시간을 잴 수 있습니다. interrupt 뒤에는 노드가 안 돌아
state 에 쓸 자리가 없고, 서브그래프의 state 는 부모 snapshot 에 안 보입니다."""


def _new_id() -> str:
    return TSID.create().to_string()


def build_approval_node(
    catalog: ToolCatalog,
    new_id: Callable[[], str] = _new_id,
    clock: Callable[[], float] = time.time,
) -> Node:
    write_tools = catalog.write_model_names()

    def request_approval(state: ProviderState) -> dict[str, Any]:
        last = state[PROVIDER_MESSAGES][-1]
        calls = last.tool_calls if isinstance(last, AIMessage) else []
        decisions: dict[str, ApprovalDecision] = {}
        for call in calls:
            if call["name"] not in write_tools:
                continue
            request = ApprovalRequest(
                approval_id=new_id(),
                tool_call_id=str(call["id"]),
                tool=catalog.contract_name(call["name"]),
                summary=catalog.summarize_call(call["name"], call["args"])
                or catalog.contract_name(call["name"]),
            )
            payload = {**asdict(request), ASKED_AT: clock()}
            decisions[request.tool_call_id] = ApprovalDecision(interrupt(payload))
        return {APPROVALS: decisions}

    return request_approval
