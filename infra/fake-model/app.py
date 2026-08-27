"""단일 호출안의 구조화 출력을 흉내 내는 최소 모델입니다.

**계약 왕복을 보려고 둡니다.** 모델이 무엇을 내는지는 여기서 판정하지 않습니다 — 그것은
`tests/evaluation/live_context` 의 일입니다. 여기가 답해야 하는 것은 "그 다음 단계로
넘어갈 수 있는 모양인가" 하나뿐입니다.

기본은 **빈 결과**입니다. 아무것도 안 낸 cycle 도 apply 까지 가야 하고, 그 경로가 제일
자주 도는 경로입니다. `DELTAS=1` 을 주면 batch 첫 줄을 근거로 CREATE 하나를 냅니다.
"""

import json
import os
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

app = FastAPI()
seen: list[dict[str, Any]] = []


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/embeddings")
async def embeddings(request: Request) -> dict[str, Any]:
    """의미 축을 살려 두려고 답합니다. 값은 상수라 순위를 안 흔듭니다."""
    payload = await request.json()
    given = payload.get("input")
    count = len(given) if isinstance(given, list) else 1
    return {
        "object": "list",
        "model": payload.get("model", "fake"),
        "data": [
            {"object": "embedding", "index": index, "embedding": [0.0] * 1536}
            for index in range(count)
        ],
        "usage": {"prompt_tokens": 0, "total_tokens": 0},
    }


@app.get("/seen")
async def recorded() -> dict[str, Any]:
    return {"count": len(seen), "last": seen[-1] if seen else None}


@app.post("/v1/responses", response_model=None)
async def responses(request: Request) -> Any:
    payload = await request.json()
    seen.append(
        {
            "model": payload.get("model"),
            "stream": payload.get("stream"),
            "input": payload.get("input"),
        }
    )
    body = json.dumps(_output(payload), ensure_ascii=False)
    response = {
        "id": f"resp_pair_{len(seen)}",
        "created_at": int(time.time()),
        "model": payload.get("model", "fake"),
        "object": "response",
        "status": "completed",
        "output": [
            {
                "id": f"msg_pair_{len(seen)}",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": body, "annotations": []}],
            }
        ],
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
    }
    if not payload.get("stream"):
        return response
    return StreamingResponse(_stream(response), media_type="text/event-stream")


def _output(payload: dict[str, Any]) -> dict[str, Any]:
    """batch 첫 줄을 근거로 씁니다. 줄 번호가 실제 입력과 맞아야 server 가 받습니다."""
    if os.environ.get("DELTAS") != "1":
        return {"analysis": "낼 것이 없습니다.", "creates": [], "updates": []}
    line = _first_batch_line(payload)
    if line is None:
        return {"analysis": "batch 가 비었습니다.", "creates": [], "updates": []}
    return {
        "analysis": "결정 하나를 봅니다.",
        "creates": [
            {
                "kind": "DECISION",
                "content": "목요일에 배포한다",
                "answers": None,
                "evidence": [{"role": "SUPPORTS", "line": line}],
            }
        ],
        "updates": [],
    }


def _first_batch_line(payload: dict[str, Any]) -> int | None:
    """입력은 JSON 이고 `BATCH_LINES[].line` 이 근거로 쓸 수 있는 번호입니다."""
    for message in reversed(payload.get("input", ())):
        content = message.get("content")
        if not isinstance(content, str):
            continue
        try:
            parsed = json.loads(content)
        except ValueError:
            continue
        lines = parsed.get("BATCH_LINES") if isinstance(parsed, dict) else None
        if lines:
            return int(lines[0]["line"])
    return None


def _stream(response: dict[str, Any]) -> Any:
    """**본문은 델타로 흘려야 잡힙니다.** 완료 사건에만 넣으면 파서가 빈 문자열을 봅니다.

    실제 Responses API 가 내는 순서 그대로 냅니다 — 항목이 열리고, 텍스트가 흐르고,
    항목이 닫히고, 응답이 끝납니다.
    """
    text = response["output"][0]["content"][0]["text"]
    opening = {**response, "status": "in_progress", "output": []}
    yield _event("response.created", {"response": opening})
    yield _event("response.in_progress", {"response": opening})
    yield _event(
        "response.output_item.added",
        {
            "output_index": 0,
            "item": {
                "id": response["output"][0]["id"],
                "type": "message",
                "role": "assistant",
                "status": "in_progress",
                "content": [],
            },
        },
    )
    yield _event(
        "response.content_part.added",
        {
            "item_id": response["output"][0]["id"],
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": "", "annotations": []},
        },
    )
    yield _event(
        "response.output_text.delta",
        {
            "item_id": response["output"][0]["id"],
            "output_index": 0,
            "content_index": 0,
            "delta": text,
        },
    )
    yield _event(
        "response.output_text.done",
        {
            "item_id": response["output"][0]["id"],
            "output_index": 0,
            "content_index": 0,
            "text": text,
        },
    )
    yield _event(
        "response.content_part.done",
        {
            "item_id": response["output"][0]["id"],
            "output_index": 0,
            "content_index": 0,
            "part": {"type": "output_text", "text": text, "annotations": []},
        },
    )
    yield _event(
        "response.output_item.done",
        {"output_index": 0, "item": response["output"][0]},
    )
    yield _event("response.completed", {"response": response})
    yield "data: [DONE]\n\n"


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps({'type': name, **data}, ensure_ascii=False)}\n\n"
