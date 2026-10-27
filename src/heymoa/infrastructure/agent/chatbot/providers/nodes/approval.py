"""승인 노드. `interrupt` 말고 아무것도 두지 않습니다.

재개하면 이 노드가 처음부터 다시 실행됩니다. 부수 효과(감사 기록·외부 호출)를
여기 섞으면 재개할 때마다 반복됩니다. 실행은 다음 노드가 합니다.
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.types import interrupt
from tsidpy import TSID

from heymoa.domain.value_objects.approval import ApprovalDecision, ApprovalRequestVo
from heymoa.infrastructure.agent.chatbot.state import (
    APPROVAL_IDS,
    APPROVALS,
    BEFORES,
    NAMES,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.agent.nodes import Node
from heymoa.infrastructure.tools.catalog import ToolCatalog
from heymoa.infrastructure.tools.heymoa.cards import BEFORE, NAMED, summary_of

__all__ = ["ASKED_AT", "RESUME_APPROVAL_ID", "RESUME_DECISION", "build_approval_node"]

ASKED_AT = "asked_at"
"""카드를 낸 벽시계 시각(초)입니다. interrupt payload 에 실려 checkpoint 에 남으므로 재개 조각이
다른 프로세스여도 사람이 기다린 시간을 잴 수 있습니다. interrupt 뒤에는 노드가 안 돌아
state 에 쓸 자리가 없고, 서브그래프의 state 는 부모 snapshot 에 안 보입니다."""


RESUME_DECISION = "decision"
RESUME_APPROVAL_ID = "approval_id"
"""재개 값의 두 칸입니다. 세션이 사람이 답한 카드의 id 를 결정과 같이 싣습니다."""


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
        approval_ids: dict[str, str] = {}
        befores = state.get(BEFORES) or {}
        names = state.get(NAMES) or {}
        for call in calls:
            if call["name"] not in write_tools:
                continue
            prepared = catalog.prepare_of(call["name"]) is not None
            before = befores.get(str(call["id"]))
            if prepared and before is None:
                # 바뀌기 전 값을 못 읽은 쓰기는 카드를 내지 않습니다. 실행 노드가 도구 오류로 답합니다.
                continue
            args = dict(call["args"])
            if catalog.names_of(call["name"]) is not None:
                args[NAMED] = names.get(str(call["id"])) or {}
            if prepared:
                args[BEFORE] = before
            card = catalog.card_call(call["name"], args)
            request = ApprovalRequestVo(
                approval_id=new_id(),
                tool_call_id=str(call["id"]),
                tool=catalog.contract_name(call["name"]),
                summary=summary_of(card, phrases=catalog.phrases)
                if card
                else catalog.summarize_call(call["name"], args)
                or catalog.contract_name(call["name"]),
                card=card,
            )
            payload = {**asdict(request), ASKED_AT: clock()}
            answer = interrupt(payload)
            decisions[request.tool_call_id] = ApprovalDecision(_decision(answer))
            if isinstance(answer, Mapping) and answer.get(RESUME_APPROVAL_ID):
                approval_ids[request.tool_call_id] = str(answer[RESUME_APPROVAL_ID])
        return {APPROVALS: decisions, APPROVAL_IDS: approval_ids}

    return request_approval


def _decision(answer: object) -> str:
    """재개 값의 결정입니다. 결정 문자열만 오던 옛 재개 값도 받습니다."""
    return str(answer.get(RESUME_DECISION) if isinstance(answer, Mapping) else answer)
