"""테스트가 모델 게이트웨이 자리에 끼우는 대역입니다."""

import json
from collections import Counter

import httpx

__all__ = [
    "EmbeddingGateway",
    "SseGateway",
    "StructuredGateway",
    "ToolCallGateway",
    "ToolRouteGateway",
]

_USAGE = {
    "input_tokens": 100,
    "input_tokens_details": {"cached_tokens": 40},
    "output_tokens": 20,
    "output_tokens_details": {"reasoning_tokens": 0},
    "total_tokens": 120,
}


class StructuredGateway(httpx.AsyncBaseTransport):
    """구조화 출력을 답하는 게이트웨이입니다. 나간 횟수와 부른 출력 스키마 이름을 차례로 적습니다.

    제품 스트리밍 파서는 메시지 항목의 시작·본문 조각·끝 사건을 읽어 출력을 모읍니다. 끝 사건
    (`response.completed`) 하나만 보내면 본문이 비어 구조화 출력을 읽지 못합니다. 스키마마다 다른 답이
    필요하면 `_reply` 를 덮어씁니다.
    """

    def __init__(self, payload: object = None) -> None:
        self.calls = 0
        self.formats: list[str] = []
        self._payload = payload

    def _reply(self, schema: str) -> object:
        return self._payload

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        # Responses API 사건 묶음을 한 자리에서 보여 줘 파서가 받는 순서와 완결성을 대조합니다.
        self.calls += 1
        body = json.loads(request.content)
        schema = body.get("text", {}).get("format", {}).get("name", "")
        self.formats.append(schema)
        text = json.dumps(self._reply(schema), ensure_ascii=False)
        message: dict[str, object] = {
            "id": "msg-fixed",
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}],
        }
        response = {
            "id": "resp-fixed",
            "created_at": 0,
            "model": body.get("model", "x"),
            "object": "response",
            "status": "completed",
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
            "output": [message],
            "usage": _USAGE,
        }
        events: tuple[dict[str, object], ...] = (
            {
                "type": "response.output_item.added",
                "output_index": 0,
                "item": {**message, "status": "in_progress", "content": []},
            },
            {
                "type": "response.output_text.delta",
                "output_index": 0,
                "content_index": 0,
                "item_id": "msg-fixed",
                "delta": text,
                "logprobs": [],
            },
            {"type": "response.output_item.done", "output_index": 0, "item": message},
            {"type": "response.completed", "response": response},
        )
        stream = "".join(
            f"event: {event['type']}\ndata: {json.dumps({**event, 'sequence_number': number})}\n\n"
            for number, event in enumerate(events, start=1)
        )
        return httpx.Response(
            200, headers={"content-type": "text/event-stream"}, content=stream.encode()
        )


class SseGateway(httpx.AsyncBaseTransport):
    """같은 요청에 같은 바이트를 내는 게이트웨이입니다. 나간 횟수를 셉니다.

    제품이 `streaming=True` 로 부르므로 SSE 로 답합니다. 응답에 실험마다 달라지는 값을 넣지
    않습니다 — 넣으면 키가 같아도 저장된 바이트가 달라져서 키 안정성을 못 봅니다. `output` 이
    비어 제품 파싱은 실패합니다. 이 대역이 보는 것은 나가는 경로와 사용량입니다.
    """

    def __init__(self) -> None:
        self.calls = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        model = json.loads(request.content).get("model", "x")
        response = {
            "id": "resp-fixed",
            "created_at": 0,
            "model": model,
            "object": "response",
            "status": "completed",
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
            "output": [],
            "usage": _USAGE,
        }
        event = {"type": "response.completed", "sequence_number": 1, "response": response}
        stream = f"event: response.completed\ndata: {json.dumps(event)}\n\n".encode()
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=stream)


class ToolCallGateway(httpx.AsyncBaseTransport):
    """판정자 자리의 대역입니다. Chat Completions 로 도구 호출 하나를 답합니다.

    받은 요청 본문을 들고 있어 지시에 무엇이 실렸는지 볼 수 있습니다. 답을 여럿 주면 부른 순서대로 내고,
    다 쓰면 마지막 답을 되풀이합니다. `name` 은 판정자가 받는 도구 스키마의 이름입니다.
    """

    def __init__(
        self,
        arguments: dict[str, object] | list[dict[str, object]],
        *,
        name: str = "Judgment",
        cost: float = 0.0001,
    ) -> None:
        self.calls = 0
        self.requests: list[dict[str, object]] = []
        self._answers = arguments if isinstance(arguments, list) else [arguments]
        self._name = name
        self._cost = cost

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        answer = self._answers[min(self.calls, len(self._answers) - 1)]
        self.calls += 1
        body = json.loads(request.content)
        self.requests.append(body)
        return _tool_reply(body, self._name, answer, self._cost)


class ToolRouteGateway(httpx.AsyncBaseTransport):
    """도구 스키마 이름마다 답을 따로 내는 판정자 대역입니다. 이름마다 부른 순서대로 내고 호출 수를 셉니다.

    등급 판정자와 주장 판정 과제가 한 채점에서 서로 다른 도구를 받아서, 이름으로 갈라 답해야 파싱됩니다.
    """

    def __init__(self, answers: dict[str, list[dict[str, object]]]) -> None:
        self.calls: Counter[str] = Counter()
        self._answers = answers

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        name = body["tools"][0]["function"]["name"]
        queue = self._answers[name]
        answer = queue[min(self.calls[name], len(queue) - 1)]
        self.calls[name] += 1
        return _tool_reply(body, name, answer, 0.0001)


def _tool_reply(
    body: dict[str, object], name: str, answer: dict[str, object], cost: float
) -> httpx.Response:
    # Chat Completions 도구 호출의 필수 모양을 한 리터럴에서 대조할 수 있게 유지합니다.
    reply = {
        "id": "chatcmpl-fixed",
        "object": "chat.completion",
        "created": 0,
        "model": body.get("model", "x"),
        "provider": "Fixed",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call-1",
                            "type": "function",
                            "function": {
                                "name": name,
                                "arguments": json.dumps(answer, ensure_ascii=False),
                            },
                        }
                    ],
                },
            }
        ],
        "usage": {"prompt_tokens": 300, "completion_tokens": 20, "total_tokens": 320, "cost": cost},
    }
    return httpx.Response(200, json=reply)


class EmbeddingGateway(httpx.AsyncBaseTransport):
    """임베딩을 답하는 게이트웨이입니다. 입력마다 같은 벡터를 주고 나간 횟수를 셉니다."""

    def __init__(self, dimensions: int = 2) -> None:
        self.calls = 0
        self._vector = [0.5] * dimensions

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        sent = json.loads(request.content)
        data = [
            {"object": "embedding", "index": at, "embedding": self._vector}
            for at in range(len(sent["input"]))
        ]
        usage = {"prompt_tokens": 3, "total_tokens": 3}
        return httpx.Response(
            200, json={"object": "list", "data": data, "model": sent["model"], "usage": usage}
        )
