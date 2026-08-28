import json
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()
requests: list[dict[str, Any]] = []


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/requests")
async def recorded_requests() -> dict[str, Any]:
    return {"count": len(requests), "requests": requests}


@app.post("/v1/responses", response_model=None)
async def responses(request: Request) -> dict[str, Any] | StreamingResponse:
    payload = await request.json()
    requests.append(payload)
    tool = payload["tools"][0]
    name = tool.get("name") or tool["function"]["name"]
    rendered = json.loads(payload["input"][-1]["content"])
    batch_lines = [item["line"] for item in rendered["transcript"] if item["source"] == "BATCH"]
    decision_line = batch_lines[min(1, len(batch_lines) - 1)]
    action_line = batch_lines[-1]
    arguments = (
        '{"deltas":['
        '{"operation":"CREATE","resultKind":"DECISION",'
        '"content":"배포는 금요일 오후 2시에 진행합니다","evidence":['
        f'{{"role":"SUPPORTS","line":{decision_line}}}],"contextAnchors":[]}},'
        '{"operation":"CREATE","resultKind":"ACTION_ITEM",'
        '"content":"민수님이 배포 체크리스트를 준비합니다","evidence":['
        f'{{"role":"SUPPORTS","line":{action_line}}}],"contextAnchors":[]}}]}}'
    )
    response = {
        "id": f"resp_e2e_{len(requests)}",
        "created_at": int(time.time()),
        "model": payload["model"],
        "object": "response",
        "output": [
            {
                "arguments": arguments,
                "call_id": f"call_e2e_{len(requests)}",
                "name": name,
                "type": "function_call",
            }
        ],
        "parallel_tool_calls": False,
        "tool_choice": "required",
        "tools": [],
    }
    if not payload.get("stream"):
        return response
    return StreamingResponse(
        _stream(response),
        media_type="text/event-stream",
    )


async def _stream(response: dict[str, Any]):  # type: ignore[no-untyped-def]
    item = response["output"][0]
    events = [
        {"type": "response.created", "sequence_number": 0, "response": response | {"output": []}},
        {
            "type": "response.output_item.added",
            "sequence_number": 1,
            "output_index": 0,
            "item": item,
        },
        {
            "type": "response.output_item.done",
            "sequence_number": 2,
            "output_index": 0,
            "item": item,
        },
        {"type": "response.completed", "sequence_number": 3, "response": response},
    ]
    for event in events:
        yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"
