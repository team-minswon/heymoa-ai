"""실시간 관계 호출은 phase 가 붙은 Responses 응답에서 최종 답 메시지만 검사표로 읽습니다."""

import json
from typing import Any

import httpx

from heymoa.application.dto.relations import RelateAnswerDto
from heymoa.infrastructure.agent.live.link.relate_call import LangChainRelationLinker
from heymoa.infrastructure.llm.prompts.source import StaticPrompts
from heymoa.infrastructure.llm.registry import ModelRegistry
from tests.unit.infrastructure.agent.live.test_relate_call import LINKED, POLICIES, REQUEST

COMMENTARY = "후보 두 개를 차례로 확인하겠습니다."
WRONG = {"checks": [{"number": "1", "verdict": "VALID"}]}


def _text(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _part_events(location: dict[str, Any], part: dict[str, Any]) -> list[dict[str, Any]]:
    if part["type"] == "refusal":
        return [{"type": "response.refusal.done", **location, **part}]
    text = part["text"]
    half = len(text) // 2
    return [
        *(
            {"type": "response.output_text.delta", **location, "delta": delta, "logprobs": []}
            for delta in (text[:half], text[half:])
        ),
        {"type": "response.output_text.done", **location, "text": text, "logprobs": []},
    ]


class PhasedGateway(httpx.AsyncBaseTransport):
    """메시지마다 phase 와 본문을 정해 Responses 스트림으로 답합니다. 매 호출 같은 답을 냅니다.

    메시지는 `(phase, 본문)` 이고 phase 가 None 이면 phase 없이 보냅니다. 본문이 `("refusal", 문구)`
    이면 거절 메시지로, 문자열 목록이면 그 조각마다 content part 하나로 나눠 보냅니다. 텍스트 part 는
    델타 두 개로 쪼개 보냅니다.
    """

    def __init__(self, *messages: tuple[str | None, object], status: str = "completed") -> None:
        self.calls = 0
        self._messages = messages
        self._status = status

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        events: list[dict[str, Any]] = []
        output: list[dict[str, Any]] = []
        for index, (phase, body) in enumerate(self._messages):
            item_id = f"msg-{index}"
            refusal = isinstance(body, tuple) and body[0] == "refusal"
            parts: list[dict[str, Any]] = (
                [{"type": "refusal", "refusal": body[1]}]
                if refusal and isinstance(body, tuple)
                else [
                    {"type": "output_text", "text": text, "annotations": []}
                    for text in (body if isinstance(body, list) else [_text(body)])
                ]
            )
            item: dict[str, Any] = {
                "id": item_id,
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": parts,
            }
            if phase is not None:
                item["phase"] = phase
            output.append(item)
            events.append(
                {
                    "type": "response.output_item.added",
                    "output_index": index,
                    "item": {**item, "status": "in_progress", "content": []},
                }
            )
            for content_index, part in enumerate(parts):
                location: dict[str, Any] = {
                    "output_index": index,
                    "content_index": content_index,
                    "item_id": item_id,
                }
                events.extend(_part_events(location, part))
            events.append(
                {"type": "response.output_item.done", "output_index": index, "item": item}
            )
        response = {
            "id": "resp-fixed",
            "created_at": 0,
            "model": json.loads(request.content).get("model", "x"),
            "object": "response",
            "status": self._status,
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
            "output": output,
            "text": {"format": {"type": "json_schema", "name": "RelateOutput", "schema": {}}},
        }
        terminal = "response.completed" if self._status == "completed" else "response.incomplete"
        events.append({"type": terminal, "response": response})
        stream = "".join(
            f"event: {event['type']}\ndata: {json.dumps({**event, 'sequence_number': number})}\n\n"
            for number, event in enumerate(events, start=1)
        )
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=stream.encode()
        )


async def _link(gateway: PhasedGateway) -> RelateAnswerDto | None:
    async with httpx.AsyncClient(transport=gateway) as client:
        models = ModelRegistry(
            "test",
            "http://gateway.test/v1",
            timeout_seconds=5,
            providers=("openai",),
            http_client=client,
        )
        linker = LangChainRelationLinker(
            POLICIES.agendas.relation, 2, models, StaticPrompts(POLICIES.prompt_fallbacks)
        )
        return await linker.link_relations(REQUEST, "run")


async def test_중간_메시지와_최종_답이_함께_오면_최종_검사표를_읽는다() -> None:
    answer = await _link(PhasedGateway(("commentary", COMMENTARY), ("final_answer", LINKED)))
    assert answer is not None and answer.edges == (REQUEST.candidates[0].edge,)


async def test_최종_답이_여러_content_part로_나뉘어도_이어_붙여_읽는다() -> None:
    text = _text(LINKED)
    gateway = PhasedGateway(
        ("commentary", COMMENTARY), ("final_answer", [text[:20], text[20:40], text[40:]])
    )
    answer = await _link(gateway)
    assert answer is not None and answer.edges == (REQUEST.candidates[0].edge,)


async def test_phase_없는_응답은_지금처럼_읽는다() -> None:
    answer = await _link(PhasedGateway((None, LINKED)))
    assert answer is not None and answer.edges == (REQUEST.candidates[0].edge,)


async def test_유효한_중간_답과_잘못된_최종_답이면_다시_부른_뒤_실패한다() -> None:
    gateway = PhasedGateway(("commentary", LINKED), ("final_answer", WRONG))
    assert (await _link(gateway), gateway.calls) == (None, 2)


async def test_JSON이_아닌_최종_답은_중간_답으로_대체하지_않는다() -> None:
    gateway = PhasedGateway(("commentary", LINKED), ("final_answer", '{"checks": ['))
    assert (await _link(gateway), gateway.calls) == (None, 2)


async def test_최종_답이_둘이면_성공으로_만들지_않는다() -> None:
    gateway = PhasedGateway(("final_answer", LINKED), ("final_answer", LINKED))
    assert (await _link(gateway), gateway.calls) == (None, 2)


async def test_최종_답이_없으면_중간_답을_쓰지_않는다() -> None:
    gateway = PhasedGateway(("commentary", LINKED))
    assert (await _link(gateway), gateway.calls) == (None, 2)


async def test_최종_답이_거절이면_중간_답을_쓰지_않는다() -> None:
    gateway = PhasedGateway(
        ("commentary", LINKED), ("final_answer", ("refusal", "답할 수 없습니다"))
    )
    assert (await _link(gateway), gateway.calls) == (None, 2)


async def test_거절은_지금처럼_빈_답으로_다시_부른다() -> None:
    gateway = PhasedGateway((None, ("refusal", "답할 수 없습니다")))
    assert (await _link(gateway), gateway.calls) == (None, 2)


async def test_불완전_응답의_최종_답은_읽지_않는다() -> None:
    gateway = PhasedGateway(
        ("commentary", COMMENTARY), ("final_answer", LINKED), status="incomplete"
    )
    assert (await _link(gateway), gateway.calls) == (None, 2)
