"""안건 확정·관계 판정의 캐시 키가 **실제로 나가는 요청 본문**에 실리는지 봅니다.

키를 `with_structured_output` 바깥의 `bind` 로 붙이면 타입도 맞고 예외도 없이 본문에서 빠집니다.
그래서 배포와 같은 `ChatOpenAI(use_responses_api=True)` 를 쓰고 HTTP 만 대역으로 바꿉니다.
"""

import json
from typing import Any
from unittest.mock import Mock

import httpx
from langchain_openai import ChatOpenAI

from heymoa.infrastructure.agent.agendas.model_io import SettlePhrases
from heymoa.infrastructure.agent.agendas.settler import LangChainAgendaSettler
from heymoa.infrastructure.agent.live.link.relate_call import LangChainRelationLinker
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from tests.unit.infrastructure.agent.agendas.test_settler import REQUEST as SETTLE_REQUEST
from tests.unit.infrastructure.agent.agendas.test_settler import SETTLED
from tests.unit.infrastructure.agent.live.test_relate_call import LINKED, POLICIES
from tests.unit.infrastructure.agent.live.test_relate_call import REQUEST as RELATE_REQUEST


def _registry(answer: dict[str, Any], bodies: list[dict[str, Any]]) -> Mock:
    """요청 본문을 모으고 정해 둔 답을 Responses API 모양으로 돌려주는 모델을 냅니다."""

    def handle(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        text = {"type": "output_text", "text": json.dumps(answer), "annotations": []}
        message = {
            "type": "message",
            "id": "msg_1",
            "status": "completed",
            "role": "assistant",
            "content": [text],
        }
        return httpx.Response(
            200,
            json={
                "id": "resp_1",
                "object": "response",
                "created_at": 0,
                "status": "completed",
                "model": "gpt-5.6-luna",
                "output": [message],
                "parallel_tool_calls": True,
                "tool_choice": "auto",
                "tools": [],
            },
        )

    model = ChatOpenAI(
        model="gpt-5.6-luna",
        api_key="not-called",
        use_responses_api=True,
        http_async_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )
    registry = Mock(spec=ModelRegistry)
    registry.chat_model.return_value = model
    return registry


async def test_안건_확정의_캐시_키가_요청_본문에_실린다() -> None:
    bodies: list[dict[str, Any]] = []
    settler = LangChainAgendaSettler(
        POLICIES.agendas.live,
        POLICIES.agendas,
        _registry(SETTLED, bodies),
        StaticPrompts(POLICIES.prompt_fallbacks),
        SettlePhrases.from_phrases(POLICIES.phrases),
        call_site="live-agenda",
    )
    await settler.settle_agendas(SETTLE_REQUEST, "NOTE")
    assert bodies[0].get("prompt_cache_key", "").startswith("live-agenda:")


async def test_관계_판정의_캐시_키가_요청_본문에_실린다() -> None:
    bodies: list[dict[str, Any]] = []
    linker = LangChainRelationLinker(
        POLICIES.agendas.relation,
        3,
        _registry(LINKED, bodies),
        StaticPrompts(POLICIES.prompt_fallbacks),
    )
    await linker.link_relations(RELATE_REQUEST, "NOTE")
    assert bodies[0].get("prompt_cache_key", "").startswith("live-relate:")


async def test_안건_확정은_채운_입력을_사람_메시지로_보낸다() -> None:
    """자동 캐시는 마지막 사람 메시지 앞까지를 다시 씁니다. 입력이 system 이면 지시문까지 못 읽습니다."""
    bodies: list[dict[str, Any]] = []
    settler = LangChainAgendaSettler(
        POLICIES.agendas.live,
        POLICIES.agendas,
        _registry(SETTLED, bodies),
        StaticPrompts(POLICIES.prompt_fallbacks),
        SettlePhrases.from_phrases(POLICIES.phrases),
        call_site="live-agenda",
    )
    await settler.settle_agendas(SETTLE_REQUEST, "NOTE")
    assert [m["role"] for m in bodies[0]["input"]] == ["system", "user"]


async def test_관계_판정은_채운_입력을_사람_메시지로_보낸다() -> None:
    bodies: list[dict[str, Any]] = []
    linker = LangChainRelationLinker(
        POLICIES.agendas.relation,
        3,
        _registry(LINKED, bodies),
        StaticPrompts(POLICIES.prompt_fallbacks),
    )
    await linker.link_relations(RELATE_REQUEST, "NOTE")
    assert [m["role"] for m in bodies[0]["input"]] == ["system", "user"]
