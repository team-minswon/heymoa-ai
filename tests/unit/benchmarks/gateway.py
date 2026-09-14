"""테스트가 모델 게이트웨이 자리에 끼우는 대역입니다."""

import json

import httpx

__all__ = ["SseGateway", "ToolCallGateway"]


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
            "usage": {
                "input_tokens": 100,
                "input_tokens_details": {"cached_tokens": 40},
                "output_tokens": 20,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 120,
            },
        }
        event = {"type": "response.completed", "sequence_number": 1, "response": response}
        stream = f"event: response.completed\ndata: {json.dumps(event)}\n\n".encode()
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=stream)


class ToolCallGateway(httpx.AsyncBaseTransport):
    """판정자 자리의 대역입니다. Chat Completions 로 도구 호출 하나를 답합니다.

    받은 요청 본문을 들고 있어 지시에 무엇이 실렸는지 볼 수 있습니다.
    """

    def __init__(self, arguments: dict[str, object], *, cost: float = 0.0001) -> None:
        self.calls = 0
        self.requests: list[dict[str, object]] = []
        self._arguments = arguments
        self._cost = cost

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        body = json.loads(request.content)
        self.requests.append(body)
        reply = {
            "id": "chatcmpl-fixed",
            "object": "chat.completion",
            "created": 0,
            "model": body.get("model", "x"),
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
                                    "name": "Judgment",
                                    "arguments": json.dumps(self._arguments, ensure_ascii=False),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {
                "prompt_tokens": 300,
                "completion_tokens": 20,
                "total_tokens": 320,
                "cost": self._cost,
            },
        }
        return httpx.Response(200, json=reply)
