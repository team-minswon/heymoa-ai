"""단일 호출안의 구조화 출력을 흉내 내는 최소 모델입니다.

**계약 왕복을 보려고 둡니다.** 모델이 무엇을 내는지는 여기서 판정하지 않습니다 — 그것은
`tests/evaluation/live_context` 의 일입니다. 여기가 답해야 하는 것은 "그 다음 단계로
넘어갈 수 있는 모양인가" 하나뿐입니다.

**쪼개는 선을 넘겼는데 안 쪼갰습니다.** 여기 있는 것은 전부 "provider 가 무엇을 돌려주나"
하나이고, 파일 하나로 두는 편이 짝 실행에서 이 가짜를 읽는 사람에게 낫습니다. 이것이
프로덕션 코드가 되면 그때 가릅니다.

기본은 **빈 결과**입니다. 아무것도 안 낸 cycle 도 apply 까지 가야 하고, 그 경로가 제일
자주 도는 경로입니다. `DELTAS=1` 을 주면 batch 첫 줄을 근거로 CREATE 하나를 냅니다.
"""

import json
import os
import re
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
seen: list[dict[str, Any]] = []
knobs: dict[str, str] = {}
"""`/configure` 로 실행 중에 덮은 손잡이입니다. 컨테이너를 다시 띄우지 않고 도구 선택을 바꿉니다."""


def _knob(name: str) -> str | None:
    return knobs.get(name) or os.environ.get(name) or None


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/models/{author}/{model}/endpoints")
async def endpoints(author: str, model: str) -> dict[str, Any]:
    """기동 검증이 읽는 목록입니다. 허용 목록과 요구 기능을 통과시키는 최소 모양입니다."""
    return {
        "data": {
            "id": f"{author}/{model}",
            "endpoints": [
                {
                    "provider_name": "OpenAI",
                    "supported_parameters": [
                        "structured_outputs",
                        "tools",
                        "tool_choice",
                        "reasoning",
                        "reasoning_effort",
                        "max_tokens",
                    ],
                }
            ],
        }
    }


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
async def recorded(since: int = 0) -> dict[str, Any]:
    """`since` 뒤로 받은 요청의 입력도 돌려줍니다. 탐색 agent 가 본 도구 결과는 마지막 요청에 없습니다."""
    inputs = [each.get("input") for each in seen[since:]]
    return {"count": len(seen), "last": seen[-1] if seen else None, "inputs": inputs}


@app.post("/configure")
async def configure(request: Request) -> dict[str, str]:
    """손잡이를 통째로 바꿉니다. 빈 본문이면 환경변수 값으로 돌아갑니다.

    짝 검사가 도구를 골라 부르게 할 때 씁니다(`TOOLCALL_NAME`·`TOOLCALL_ARGS`·`TOOLCALL_PLAN`). 컨테이너를
    다시 띄우면 ai 쪽의 살아 있는 연결이 끊긴 컨테이너를 가리키므로 실행 중에 바꿉니다.
    """
    knobs.clear()
    knobs.update({key: str(value) for key, value in (await request.json()).items()})
    return dict(knobs)


@app.post("/v1/responses", response_model=None)
async def responses(request: Request) -> Any:
    if (rejected := _rejected_key(request)) is not None:
        return rejected
    payload = await request.json()
    if (failed := _failed_schema(payload)) is not None:
        return failed
    seen.append(
        {
            "model": payload.get("model"),
            "stream": payload.get("stream"),
            "input": payload.get("input"),
            "schema": _declared_schema(payload).get("name"),
            "tools": [tool.get("name") for tool in (payload.get("tools") or [])],
        }
    )
    call = _tool_call(payload)
    body = "" if call else json.dumps(_output(payload), ensure_ascii=False)
    response = {
        "id": f"resp_pair_{len(seen)}",
        "created_at": int(time.time()),
        "model": payload.get("model", "fake"),
        "object": "response",
        "status": "completed",
        # **되돌려줘야 파서가 붙습니다.** 이것이 없으면 부르는 쪽이 본문을 스키마로 안 읽고
        # `parsed` 가 없다며 죽습니다 — 분석 lane 이 실제로 그 상태였습니다.
        "text": payload.get("text"),
        "output": [
            call
            or {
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


def _tool_call(payload: dict[str, Any]) -> dict[str, Any] | None:
    """`TOOLCALL=1` 이면 첫 턴에 도구를 한 번 부릅니다.

    **도구 경로는 이것 없이는 컨테이너에서 한 번도 안 지나갑니다.** 진짜 모델만 낼 수 있는
    출력이라, 여기서 흉내 내지 않으면 tool_call_start·tool_call_result 가 미확인으로 남습니다.
    """
    if _knob("TOOLCALL") != "1":
        return None
    tools = payload.get("tools") or []
    if _knob("TOOLCALL_PLAN"):
        return _planned_call(payload, tools)
    if not tools or _has_tool_output(payload):
        return None
    # `TOOLCALL_NAME` 이 있으면 그 이름의 도구를, 없으면 첫 도구를 부릅니다.
    name = _knob("TOOLCALL_NAME")
    tool = next((each for each in tools if each.get("name") == name), None) if name else tools[0]
    if tool is None:
        return None
    return {
        "id": f"fc_pair_{len(seen)}",
        "call_id": f"call_pair_{len(seen)}",
        "type": "function_call",
        "name": tool.get("name"),
        "arguments": json.dumps(_arguments(tool), ensure_ascii=False),
        "status": "completed",
    }


def _planned_call(payload: dict[str, Any], tools: list[dict[str, Any]]) -> dict[str, Any] | None:
    """`TOOLCALL_PLAN` 의 순서대로, 이 요청에 묶인 도구 중 아직 안 부른 첫 도구를 부릅니다.

    맡기는 구조는 오케스트레이터와 탐색 agent 가 같은 가짜 모델을 부르므로 도구 하나로는 위임 도구와
    그 안의 조회를 둘 다 지나가게 못 합니다. 항목은 `{"name": ..., "args": ...}` 이고 args 가 없으면
    스키마로 채웁니다.
    """
    called = {
        item.get("name")
        for item in payload.get("input") or []
        if isinstance(item, dict) and item.get("type") == "function_call"
    }
    by_name = {tool.get("name"): tool for tool in tools}
    for step in json.loads(_knob("TOOLCALL_PLAN") or "[]"):
        tool = by_name.get(step["name"])
        if tool is None or step["name"] in called:
            continue
        args = step.get("args")
        return {
            "id": f"fc_pair_{len(seen)}",
            "call_id": f"call_pair_{len(seen)}",
            "type": "function_call",
            "name": step["name"],
            "arguments": json.dumps(_arguments(tool) if args is None else args, ensure_ascii=False),
            "status": "completed",
        }
    return None


def _has_tool_output(payload: dict[str, Any]) -> bool:
    """두 번째 턴인지 봅니다. 안 보면 모델이 같은 도구를 영원히 부릅니다."""
    return any(
        isinstance(item, dict) and item.get("type") == "function_call_output"
        for item in (payload.get("input") or [])
    )


def _arguments(tool: dict[str, Any]) -> dict[str, Any]:
    """선언된 인자 스키마의 필수 항목만 채웁니다.

    id 자리에는 `PAIR_NOTE_ID` 를 넣습니다. 아무 문자열이나 넣으면 워크스페이스 경계에서
    막혀서 도구가 heymoa-server 를 실제로 치는지를 못 봅니다. `TOOLCALL_ARGS`(JSON) 가 있으면
    그것을 그대로 씁니다 — 번호표(K1)처럼 스키마로는 못 채우는 인자가 있습니다.
    """
    given = _knob("TOOLCALL_ARGS")
    if given:
        return json.loads(given)
    schema = tool.get("parameters") or {}
    filled = _minimal(schema, schema)
    note = _knob("PAIR_NOTE_ID")
    if note and isinstance(filled, dict):
        for key in filled:
            if key.lower().endswith("id"):
                filled[key] = note
    return filled


def _failed_schema(payload: dict[str, Any]) -> JSONResponse | None:
    """`FAIL_SCHEMA` 로 준 스키마의 호출에 500 을 냅니다. 다른 lane 의 호출은 그대로 답합니다.

    **재처리 경로는 이것 없이는 짝에서 한 번도 안 지나갑니다.** 가짜 모델은 늘 답하므로 배치가
    대기 칸으로 갈 일이 없습니다.
    """
    failing = _knob("FAIL_SCHEMA")
    if failing is None or failing != _declared_schema(payload).get("name"):
        return None
    return JSONResponse(
        status_code=500,
        content={"error": {"message": "짝 검사가 낸 실패입니다.", "type": "server_error"}},
    )


def _rejected_key(request: Request) -> JSONResponse | None:
    """`EXPECT_KEY` 를 주면 그것과 다른 키에 401 을 냅니다.

    **자격 증명 실패 경로는 이것 없이는 컨테이너에서 한 번도 안 지나갑니다.** 진짜
    provider 만 내는 응답이라, 흉내 내지 않으면 lane 이 BLOCKED_AUTH 로 서는지를 못 봅니다.
    """
    expected = os.environ.get("EXPECT_KEY")
    if not expected:
        return None
    given = (request.headers.get("authorization") or "").removeprefix("Bearer ").strip()
    if given == expected:
        return None
    return JSONResponse(
        status_code=401,
        content={"error": {"message": "잘못된 자격 증명입니다.", "type": "invalid_request_error"}},
    )


def _output(payload: dict[str, Any]) -> dict[str, Any]:
    """부르는 쪽이 선언한 스키마로 답합니다.

    실시간 lane 만 손으로 흉내 내면 나머지 lane 은 파서에서 죽습니다 — 실제로 분석 lane 이
    `parsed` 필드가 없다는 오류로 콜백까지 못 갔습니다. 스키마를 읽어 최소 인스턴스를 내면
    lane 이 늘어도 여기를 안 고칩니다.
    """
    declared = _declared_schema(payload)
    name = declared.get("name")
    if name == LIVE_SCHEMA:
        return _live_output(payload)
    if name == PRECISION_SCHEMA:
        return _precision_output(payload)
    if name == LINKS_SCHEMA:
        return _links(_text_input(payload, "[부모를 정할 명제]"))
    if name in MEETING_OUTPUTS:
        return MEETING_OUTPUTS[name](_rendered_input(payload))
    if name in AGENDA_OUTPUTS:
        return AGENDA_OUTPUTS[name](declared["schema"])
    return _minimal(declared.get("schema") or {}, declared.get("schema") or {})


LIVE_SCHEMA = "live_context"
"""출력 스키마의 선언 이름입니다(`output.py` 의 `{"name": "live_context", ...}`).

**클래스 이름이 아닙니다.** 한 번 `RawOutput` 으로 짐작해 두었다가 실시간 lane 이
조용히 `schema_invalid` 로 전부 떨어졌습니다."""


PRECISION_SCHEMA = "live_precision"
"""정밀 판정의 선언 이름입니다(`precision_output.py`). 실은 명제를 전부 유지로 답합니다."""


def _precision_output(payload: dict[str, Any]) -> dict[str, Any]:
    """`## 판정할 명제` 아래 번호마다 KEEP 입니다. 짝은 판정 노드가 추출 결과를 그대로 넘기는지만 봅니다."""
    text = _last_text(payload)
    listed = text.split("## 판정할 명제", 1)[-1] if "## 판정할 명제" in text else ""
    numbers = [int(m.group(1)) for m in re.finditer(r"^(\d+)\. ", listed, re.MULTILINE)]
    return {"verdicts": [{"item": n, "verdict": "KEEP", "kind": None} for n in numbers]}


def _last_text(payload: dict[str, Any]) -> str:
    for message in reversed(payload.get("input", ())):
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if isinstance(content, str):
            return content
    return ""


def _declared_schema(payload: dict[str, Any]) -> dict[str, Any]:
    text = payload.get("text")
    fmt = text.get("format") if isinstance(text, dict) else None
    return fmt if isinstance(fmt, dict) else {}


def _minimal(node: dict[str, Any], root: dict[str, Any], depth: int = 0) -> Any:
    """필수 항목만 채운 값 하나.

    배열은 **한 칸만** 채웁니다. 전부 비우면 받는 쪽이 저장까지 가는지를 못 봅니다 —
    실제로 분석 lane 이 `SUCCEEDED` 인데 저장된 항목은 0건이었습니다.
    """
    ref = node.get("$ref")
    if isinstance(ref, str):
        name = ref.rsplit("/", 1)[-1]
        return _minimal(root.get("$defs", {}).get(name, {}), root, depth)
    if "enum" in node:
        return node["enum"][0]
    # 고를 값이 하나뿐인 Literal 은 enum 이 아니라 const 로 옵니다(명제 하나뿐인 회의의 `P1`).
    if "const" in node:
        return node["const"]
    kind = node.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "null")
    if kind == "object":
        properties = node.get("properties", {})
        required = node.get("required") or list(properties)
        return {key: _minimal(properties.get(key, {}), root, depth + 1) for key in required}
    if kind == "array":
        if depth > 2:
            return []
        return [_minimal(node.get("items") or {}, root, depth + 1)]
    if kind == "integer":
        return int(node.get("minimum", 1))
    if kind == "number":
        return 0.0
    if kind == "boolean":
        return False
    if kind == "null":
        return None
    if "anyOf" in node:
        return _minimal(node["anyOf"][0], root, depth)
    return "짝 확인용 값"


def _live_output(payload: dict[str, Any]) -> dict[str, Any]:
    """batch 첫 줄을 근거로 씁니다. 줄 번호가 실제 입력과 맞아야 server 가 받습니다."""
    if os.environ.get("DELTAS") != "1":
        return {"analysis": "낼 것이 없습니다.", "creates": [], "updates": []}
    rendered = _rendered_input(payload, "BATCH_LINES")
    batch = rendered.get("BATCH_LINES") or []
    if not batch:
        return {"analysis": "batch 가 비었습니다.", "creates": [], "updates": []}
    window = rendered.get("WINDOW") or []
    if _cancels(batch) and rendered.get("candidates"):
        return _retraction(batch, window)
    return {
        "analysis": "결정 하나를 봅니다.",
        "creates": [
            {
                "kind": "DECISION",
                "content": "목요일에 배포한다",
                "answers": None,
                "evidence": [{"role": "SUPPORTS", "line": int(batch[0]["line"])}],
                # 앞 맥락이 있으면 첫 줄을 참조합니다. REFERENCES 인용이 서버까지 가는지 봅니다.
                "references": [{"line": int(window[0]["line"])}] if window else [],
            },
            *_action_items(batch),
            *_unknown_lines(batch),
        ],
        "updates": [],
    }


TASK_WORD = "할게요"
"""batch 에 이 말이 있으면 그 줄로 할 일을 만듭니다. 회의 뒤 분석의 담당·기한 호출이 도는 자리입니다."""


def _action_items(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "kind": "ACTION_ITEM",
            "content": str(line["text"]),
            "answers": None,
            "evidence": [{"role": "SUPPORTS", "line": int(line["line"])}],
            "references": [],
        }
        for line in batch
        if TASK_WORD in str(line.get("text", ""))
    ]


DROP_WORD = "흘려"
"""batch 에 이 말이 있으면 없는 줄을 근거로 한 항목을 하나 더 냅니다. ai 가 그것만 버려 run 이 부분 반영이 됩니다."""


def _unknown_lines(batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not any(DROP_WORD in str(line.get("text", "")) for line in batch):
        return []
    missing = max(int(line["line"]) for line in batch) + 1000
    return [
        {
            "kind": "DECISION",
            "content": "없는 줄을 근거로 든 결정",
            "answers": None,
            "evidence": [{"role": "SUPPORTS", "line": missing}],
            "references": [],
        }
    ]


CANCEL_WORD = "취소"
"""batch 에 이 말이 있으면 첫 후보를 닫습니다. 철회가 서버까지 가는지를 보는 자리입니다."""


def _cancels(batch: list[dict[str, Any]]) -> bool:
    return any(CANCEL_WORD in str(line.get("text", "")) for line in batch)


def _retraction(batch: list[dict[str, Any]], window: list[dict[str, Any]]) -> dict[str, Any]:
    """첫 후보를 CLOSE 합니다. 앞 맥락이 있으면 참조를 달아 REFERENCES 가 RETRACT 를 안 버리는지 봅니다."""
    return {
        "analysis": "앞의 결정을 무릅니다.",
        "creates": [],
        "updates": [
            {
                "target": 1,
                "mode": "CLOSE",
                "content": None,
                "evidence": [{"role": "RETRACTS", "line": int(batch[0]["line"])}],
                "references": [{"line": int(window[0]["line"])}] if window else [],
            }
        ],
    }


def _rendered_input(payload: dict[str, Any], key: str | None = None) -> dict[str, Any]:
    """마지막 JSON 입력 메시지입니다. `key` 를 주면 그 키가 있는 메시지만 봅니다.

    실시간 입력은 `BATCH_LINES[].line`·`WINDOW[].line` 이, 회의 뒤 분석 입력은 라벨(`D1`)과
    발화·화자·항목 번호가 가리킬 수 있는 값입니다.
    """
    for message in reversed(payload.get("input", ())):
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str):
            continue
        try:
            parsed = json.loads(content)
        except ValueError:
            continue
        if isinstance(parsed, dict) and (key is None or key in parsed):
            return parsed
    return {}


LINKS_SCHEMA = "LinksOutput"
"""회의 뒤 관계 다듬기의 출력 스키마 이름입니다. 입력은 JSON 이 아니라 표시 글이라 따로 읽습니다."""


def _text_input(payload: dict[str, Any], marker: str) -> str:
    """`marker` 가 든 마지막 입력 글입니다."""
    for message in reversed(payload.get("input", ())):
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if isinstance(content, str) and marker in content:
            return content
    return ""


def _links(text: str) -> dict[str, Any]:
    """할 일마다 부모 후보의 첫 결정을 IMPLEMENTS 부모로, 나머지 자식은 부모 없음으로 냅니다."""
    kinds = dict(re.findall(r"^(P\d+) \(([A-Z_]+)\) ", text, re.M))
    cited = {
        label: [int(n) for n in re.findall(r"\d+", numbers)][:1]
        for label, numbers in re.findall(r"^(P\d+) \([A-Z_]+\) .*근거 발화 \[(.*)\]$", text, re.M)
    }
    found = re.search(r"\[부모 후보\] (.*)", text)
    parents = found.group(1).split() if found else []
    decision = next((p for p in parents if kinds.get(p) == "DECISION"), None)
    children = re.findall(r"^(P\d+) \([A-Z_]+\): ", text, re.M)

    def parent_of(child: str) -> dict[str, Any]:
        if kinds.get(child) == "ACTION_ITEM" and decision is not None and cited.get(child):
            return {"parent": decision, "kind": "IMPLEMENTS", **_judged(cited[child])}
        return {
            "parent": None,
            "kind": None,
            "judgment": "UNCERTAIN",
            "reason": "짝 확인용 부모 없음입니다",
            "citations": [],
        }

    return {
        "parents": [{"child": child, **parent_of(child)} for child in children],
        "challenges": [],
    }


def _evaluation(rendered: dict[str, Any]) -> dict[str, Any]:
    labels = [item["label"] for item in _labelled(rendered)][:1]
    return {
        "observations": [
            {
                "axis": "DECISION_CLARITY",
                "observation": "짝 확인용 관찰입니다",
                "suggestion": "짝 확인용 제안입니다",
                "proposals": labels,
                "citations": _first_utterance(rendered),
            }
        ]
        if labels
        else [],
        "scope": "짝 확인용 범위",
        "criteria": "짝 확인용 기준",
        "unavailable_reason": None,
    }


def _summary(rendered: dict[str, Any]) -> dict[str, Any]:
    """클러스터마다 단락 하나, 단락마다 첫 구성원과 첫 관계를 말하는 문장 하나입니다."""
    clusters = rendered.get("clusters") or []
    return {
        "headline": {
            "text": "짝 확인용 헤드라인",
            "clusters": [c["ordinal"] for c in clusters][:1],
        },
        "lead": [],
        "paragraphs": [
            {
                "cluster": cluster["ordinal"],
                "topic": "짝 확인용 주제",
                "sentences": [
                    {
                        "text": "짝 확인용 문장입니다",
                        "proposals": [member["label"] for member in cluster["members"]][:1],
                        "relations": [1] if cluster["relations"] else [],
                    }
                ],
            }
            for cluster in clusters
        ],
    }


def _assignments(rendered: dict[str, Any]) -> dict[str, Any]:
    """할 일마다 첫 화자(없으면 첫 참여자)를 담당으로, 분석 기준 날짜를 기한으로 둡니다."""
    return {
        "assignments": [
            {
                "action_item": item["number"],
                "assignee": _assignee(rendered),
                "assignee_candidates": [],
                "due": rendered["analysis_date"],
                "due_candidates": [],
                "citations": (item["citations"] or item["window"])[:1],
            }
            for item in rendered.get("action_items") or []
        ]
    }


def _project_relations(rendered: dict[str, Any]) -> dict[str, Any]:
    """명제마다 첫 후보와 종류가 허용하는 관계 하나, 할 일끼리면 담당·기한 변경 하나입니다."""
    targets = {item["number"]: item for item in rendered.get("project_items") or []}
    relations: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    for proposal in rendered.get("proposals") or []:
        for number in proposal.get("candidates", [])[:1]:
            target_kind = targets[number]["kind"]
            kind = _PROJECT_KINDS.get((proposal["kind"], target_kind))
            if kind is None and proposal["kind"] == target_kind:
                kind = "MENTIONS"
            if kind is None:
                continue
            citations = proposal.get("citations", [])[:1]
            relations.append(
                {"source": proposal["label"], "target": number, "kind": kind, "conditions": None}
                | _judged(citations)
            )
            if kind == "REFINES" and target_kind == "ACTION_ITEM":
                changes.append(
                    {
                        "source": proposal["label"],
                        "target": number,
                        "assignee": {"value": _assignee(rendered)},
                        "due": {"value": rendered["analysis_date"]},
                        "reason": "짝 확인용 변경입니다",
                        "citations": citations,
                    }
                )
    return {"relations": relations, "task_changes": changes}


_PROJECT_KINDS = {
    ("DECISION", "DECISION"): "CONFLICTS_WITH",
    ("ACTION_ITEM", "ACTION_ITEM"): "REFINES",
}
"""충돌과 할 일 변경이 서버까지 가는지 보려고 고른 종류입니다. 나머지 같은 종류는 재언급입니다."""


def _labelled(rendered: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for group in (rendered.get("proposals") or {}).values() for item in group]


def _first_utterance(rendered: dict[str, Any]) -> list[int]:
    return [item["number"] for item in rendered.get("utterances") or []][:1]


def _judged(citations: list[int]) -> dict[str, Any]:
    return {"judgment": "PROPOSED", "reason": "짝 확인용 관계입니다", "citations": citations}


def _assignee(rendered: dict[str, Any]) -> dict[str, int | None] | None:
    speakers = rendered.get("speakers") or []
    participants = rendered.get("participants") or []
    if speakers:
        return {"speaker": speakers[0]["number"], "participant": None}
    if participants:
        return {"speaker": None, "participant": participants[0]["number"]}
    return None


MEETING_OUTPUTS = {
    "EvaluationOutput": _evaluation,
    "SummaryOutput": _summary,
    "AssignmentOutput": _assignments,
    "ProjectRelationOutput": _project_relations,
}
"""회의 뒤 분석이 선언하는 스키마 이름(클래스 `__name__`)과 입력의 라벨·번호로 맞춘 답입니다.

**최소 인스턴스로는 선별을 못 지납니다.** `"짝 확인용 값"` 라벨은 표 밖이라 평가·요약이
`INVALID_OUTPUT` 으로 떨어졌고, 담당·프로젝트 관계는 한 건도 서버까지 안 갔습니다."""


def _reading(schema: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": "짝 확인용 안건",
        "description": [],
        "conclusions": [_sentence(schema)],
        "open_items": [],
    }


SYNTHESIS_HEADLINE = "짝 확인용 종합 제목"
"""현행 요약의 헤드라인과 다르게 둡니다. 짝이 서버에 간 요약에서 이 말을 찾아 안건 경로가 돌았는지 봅니다."""


def _synthesis(schema: dict[str, Any]) -> dict[str, Any]:
    return {"headline": SYNTHESIS_HEADLINE, "decisions": [_sentence(schema)]}


def _sentence(schema: dict[str, Any]) -> Any:
    """입력 첫 번호(`P1`·`D1`)를 근거로 든 문장입니다. 번호는 스키마의 enum 이 갖습니다."""
    return _minimal(schema["$defs"]["SentenceOutput"], schema)


AGENDA_OUTPUTS = {"ReadingOutput": _reading, "SynthesisOutput": _synthesis}
"""안건 요약의 해석·종합입니다. 입력이 JSON 이 아니라 번호를 스키마에서 읽습니다. 경계는 최소 인스턴스로 충분합니다.

**최소 인스턴스로는 대체 결과로 떨어집니다.** 배열 깊이 제한에 근거 번호가 비어, 해석은 문장이 없다는
거절, 종합은 범위 위반이 됩니다. 영역은 성공이라 짝이 초록인 채 안건 경로가 한 번도 안 돕니다."""


def _stream(response: dict[str, Any]) -> Any:
    """**본문은 델타로 흘려야 잡힙니다.** 완료 사건에만 넣으면 파서가 빈 문자열을 봅니다.

    실제 Responses API 가 내는 순서 그대로 냅니다 — 항목이 열리고, 텍스트가 흐르고,
    항목이 닫히고, 응답이 끝납니다.
    """
    item = response["output"][0]
    opening = {**response, "status": "in_progress", "output": []}
    if item["type"] == "function_call":
        yield _event("response.created", {"response": opening})
        yield _event(
            "response.output_item.added",
            {"output_index": 0, "item": {**item, "arguments": "", "status": "in_progress"}},
        )
        yield _event(
            "response.function_call_arguments.delta",
            {"item_id": item["id"], "output_index": 0, "delta": item["arguments"]},
        )
        yield _event(
            "response.function_call_arguments.done",
            {"item_id": item["id"], "output_index": 0, "arguments": item["arguments"]},
        )
        yield _event("response.output_item.done", {"output_index": 0, "item": item})
        yield _event("response.completed", {"response": response})
        yield "data: [DONE]\n\n"
        return
    text = item["content"][0]["text"]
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
