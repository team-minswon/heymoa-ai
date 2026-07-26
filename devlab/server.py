"""heymoa-server 대역입니다. 로컬 전용이고 배포되지 않습니다.

heymoa-ai가 실제로 부르는 것만 있습니다 — 내부 조회 두 개와 분석 callback입니다. 나머지
heymoa-server API는 ai가 안 부르므로 만들지 않습니다.

**브라우저는 이 서버만 봅니다.** heymoa-ai에는 CORS가 없어서 브라우저가 직접 부르면
preflight에서 막히고, 실제 구도도 브라우저 → server → ai입니다. 그래서 채팅 SSE와 승인은
여기서 중계합니다. 중계는 스트림을 건드리지 않고 청크를 그대로 통과시킵니다 — 여기서
파싱하면 devlab이 보는 것과 server가 보는 것이 갈라집니다.

실행:
    uv run uvicorn devlab.server:app --port 8080 --reload
"""

import json
import os
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from itertools import count
from pathlib import Path
from typing import Annotated, Any

import httpx
from dotenv import load_dotenv
from fastapi import Body, FastAPI, Header
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from devlab.dataset import DEFAULT_SPEED_S, WORKSPACE_ID, Workspace

HERE = Path(__file__).resolve().parent
FEEDBACK_PATH = HERE / "feedback.jsonl"

load_dotenv(HERE.parent / ".env")
"""ai와 **같은 `.env`를 읽습니다.** 안 그러면 `INTERNAL_TOKEN`을 .env에만 넣었을 때
ai는 그 값을 보내고 devlab은 기본값을 기대해서, 모든 조회가 401로 조용히 죽습니다.
"""

AI_BASE_URL = os.getenv("HEYMOA_AI_BASE_URL", "http://localhost:8000")
DEVLAB_BASE_URL = os.getenv("DEVLAB_BASE_URL", "http://localhost:8080")
"""callbackUrl에 실리는 우리 주소입니다. heymoa-ai가 `HEYMOA_SERVER_BASE_URL`과
같은 origin인지 검증하므로(APP-160) 두 값이 같아야 합니다.
"""
INTERNAL_TOKEN = os.getenv("INTERNAL_TOKEN", "devlab")
SPEED_S = float(os.getenv("DEVLAB_SPEED", DEFAULT_SPEED_S))

WS = Workspace(speed_s=SPEED_S)
LOG: deque[dict[str, Any]] = deque(maxlen=200)
"""ai가 우리에게 무엇을 물었는지의 기록입니다. 화면이 `/dev/state`로 폴링합니다."""
PENDING: dict[str, str] = {}
"""analysisId → noteId. callback 본문에 noteId가 없어서 우리가 기억합니다."""
SEQ = count(1)
"""기록 일련번호입니다. 화면이 **새로 생긴 것만** 애니메이션하려고 이걸 봅니다."""
TURN_STARTED = 0.0
"""마지막 채팅 턴이 시작된 시각입니다. 기록마다 턴 기준 경과(ms)를 붙이려고 씁니다 —
`+0ms 메시지 → +180ms 노트 컨텍스트 조회`처럼 읽히는 것이 절대 시각보다 유용합니다.
"""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # read=None — 승인 대기 구간은 이벤트 없이 몇 분까지 갈 수 있습니다. 여기서 끊으면
    # 승인 카드가 사람 앞에서 죽습니다.
    async with httpx.AsyncClient(
        base_url=AI_BASE_URL, timeout=httpx.Timeout(10.0, read=None)
    ) as client:
        app.state.ai = client
        yield


app = FastAPI(title="devlab (heymoa-server 대역)", lifespan=lifespan)

NoteId = Annotated[str, PathParam(description="노트 식별자")]


def _log(
    kind: str,
    path: str,
    summary: str,
    body: Any = None,
    *,
    flow: str = "ai→devlab",
    status: int | None = None,
    ms: float | None = None,
) -> None:
    """기록 한 줄입니다. 화면의 흐름도와 요청·응답 쌍이 전부 이 모양을 읽습니다.

    `flow`는 누가 누구를 불렀는지입니다(`브라우저→devlab`·`devlab→ai`·`ai→devlab`).
    화면이 이걸로 어느 선에 패킷을 흘릴지 정합니다.
    """
    LOG.appendleft(
        {
            "seq": next(SEQ),
            "at": time.strftime("%H:%M:%S"),
            "tMs": None if not TURN_STARTED else int((time.monotonic() - TURN_STARTED) * 1000),
            "kind": kind,
            "flow": flow,
            "path": path,
            "status": status,
            "ms": None if ms is None else round(ms * 1000, 1),
            "summary": summary,
            "body": body,
        }
    )


def _error_event(message: str) -> bytes:
    """중계가 실패했을 때 스트림에 흘리는 SSE 프레임입니다. 계약의 `error` 이벤트 모양입니다."""
    data = json.dumps({"code": "DEVLAB_RELAY", "message": message}, ensure_ascii=False)
    return f"event: error\ndata: {data}\n\n".encode()


def _envelope(data: Any) -> dict[str, Any]:
    return {"success": True, "data": data, "error": None}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"success": False, "data": None, "error": {"code": code, "message": message}},
    )


def _unauthorized(token: str | None) -> JSONResponse | None:
    if token == INTERNAL_TOKEN:
        return None
    _log("거절", "X-Internal-Token", f"토큰이 다릅니다: {token!r}", status=401)
    return _error(401, "UNAUTHORIZED", "내부 토큰이 일치하지 않습니다.")


Token = Annotated[str | None, Header(alias="X-Internal-Token")]


@app.get("/internal/v1/notes/{note_id}/context")
async def note_context(note_id: NoteId, x_internal_token: Token = None) -> Any:
    """scope=note 컨텍스트입니다. live 노트는 **지금 시점까지 공개된 전사만** 나갑니다."""
    started = time.perf_counter()
    if denied := _unauthorized(x_internal_token):
        return denied
    path = f"GET /internal/v1/notes/{note_id}/context"
    data = WS.note_context(note_id)
    if data is None:
        _log("조회", path, "없는 노트입니다", status=404, ms=time.perf_counter() - started)
        return _error(404, "NOTE_NOT_FOUND", "노트를 찾을 수 없습니다.")
    lines = len(data["transcript"])
    summary = f"{data['title']} · {data['meetingStatus']} · 전사 {lines}줄"
    if data["analysis"]:
        summary += " · 요약 있음"
    _log("조회", path, summary, data, status=200, ms=time.perf_counter() - started)
    return _envelope(data)


@app.get("/internal/v1/workspaces/{workspace_id}/notes")
async def workspace_notes(workspace_id: str, x_internal_token: Token = None) -> Any:
    """scope=workspace의 인덱스입니다. 워크스페이스는 하나뿐이라 id는 로그에만 씁니다."""
    started = time.perf_counter()
    if denied := _unauthorized(x_internal_token):
        return denied
    notes = WS.notes_list()
    _log(
        "조회",
        f"GET /internal/v1/workspaces/{workspace_id}/notes",
        f"노트 {len(notes)}개 · 요약 있는 것 {sum(n['hasAnalysis'] for n in notes)}개",
        notes,
        status=200,
        ms=time.perf_counter() - started,
    )
    return _envelope({"notes": notes})


@app.post("/internal/v1/callbacks/analyses/{analysis_id}", status_code=204)
async def analysis_callback(
    analysis_id: str, payload: Annotated[dict[str, Any], Body()], x_internal_token: Token = None
) -> Response:
    """분석 결과를 노트에 붙입니다. 이 뒤로 `hasAnalysis`가 true가 되고 요약이 프롬프트에 실립니다."""
    if denied := _unauthorized(x_internal_token):
        return denied
    note_id = PENDING.pop(analysis_id, "")
    note = WS.notes.get(note_id)
    status = str(payload.get("status", ""))
    if note is not None and status == "SUCCEEDED":
        note.analysis = {
            "overview": str(payload.get("overview", "")),
            "actionItems": str(payload.get("actionItems", "")),
            "insights": str(payload.get("insights", "")),
        }
    _log(
        "callback",
        f"POST /internal/v1/callbacks/analyses/{analysis_id}",
        f"{status} · {note.title if note else '짝을 못 찾은 잡'}",
        payload,
        status=204,
    )
    return Response(status_code=204)


@app.post("/v1/agent-chats/{chat_id}/messages")
async def relay_message(chat_id: str, payload: Annotated[dict[str, Any], Body()]) -> Response:
    """heymoa-ai의 SSE를 그대로 통과시킵니다. 파싱도 재조립도 하지 않습니다."""

    async def stream() -> AsyncIterator[bytes]:
        client: httpx.AsyncClient = app.state.ai
        try:
            async with client.stream(
                "POST", f"/internal/v1/agent-chats/{chat_id}/messages", json=payload
            ) as response:
                if response.status_code != 200:
                    body = await response.aread()
                    yield _error_event(f"ai가 {response.status_code}: {body.decode()}")
                    return
                async for chunk in response.aiter_bytes():
                    yield chunk
        except httpx.HTTPError as exc:
            # ai를 안 띄웠거나 죽은 경우입니다. 화면에 error 이벤트로 보여줘야
            # 사람이 브라우저 콘솔을 뒤지지 않습니다.
            yield _error_event(f"heymoa-ai에 닿지 않습니다: {exc}")

    global TURN_STARTED
    TURN_STARTED = time.monotonic()
    _log(
        "채팅",
        f"POST /internal/v1/agent-chats/{chat_id}/messages",
        f"scope={payload.get('scope', '')} · {str(payload.get('message', ''))[:50]}",
        {k: v for k, v in payload.items() if k != "toolCredentials"},
        flow="devlab→ai",
    )
    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/v1/agent-chats/{chat_id}/approvals/{approval_id}")
async def relay_approval(
    chat_id: str, approval_id: str, payload: Annotated[dict[str, Any], Body()]
) -> Response:
    """승인·거절을 ai로 넘깁니다. 결과는 열려 있는 SSE 스트림으로 갑니다."""
    path = f"POST /internal/v1/agent-chats/{chat_id}/approvals/{approval_id}"
    client: httpx.AsyncClient = app.state.ai
    try:
        response = await client.post(
            f"/internal/v1/agent-chats/{chat_id}/approvals/{approval_id}", json=payload
        )
    except httpx.HTTPError as exc:
        _log("승인", path, f"실패: {exc}", flow="devlab→ai", status=502)
        return Response(status_code=502)
    _log(
        "승인",
        path,
        f"사람이 {payload.get('decision', '')}를 눌렀습니다",
        payload,
        flow="devlab→ai",
        status=response.status_code,
    )
    return Response(status_code=response.status_code)


@app.get("/dev/state")
async def dev_state() -> dict[str, Any]:
    """화면이 1초마다 폴링합니다. 전사·노트 목록·호출 기록이 한 응답에 있습니다."""
    live = WS.live_note()
    return {
        "workspaceId": WORKSPACE_ID,
        "meeting": {
            "noteId": live.id,
            "title": live.title,
            "status": WS.meeting_status(live),
            "playing": WS.meeting.playing,
            "speedS": WS.meeting.speed_s,
            "revealed": WS.transcript(live),
            "total": len(live.transcript),
        },
        "notes": WS.notes_list(),
        "log": list(LOG),
    }


@app.post("/dev/meeting")
async def dev_meeting(payload: Annotated[dict[str, str], Body()]) -> dict[str, Any]:
    """live 회의 시계를 사람이 돌립니다. `play` · `pause` · `end` · `reset`."""
    action = payload.get("action", "")
    if action == "play":
        WS.meeting.play()
    elif action == "pause":
        WS.meeting.pause()
    elif action == "end":
        WS.meeting.end()
    elif action == "reset":
        WS.meeting.reset()
    else:
        return {"ok": False, "detail": f"모르는 action입니다: {action!r}"}
    live = WS.live_note()
    _log(
        "회의",
        f"POST /dev/meeting ({action})",
        f"{WS.meeting_status(live)} · 공개된 전사 {len(WS.transcript(live))}줄",
        flow="브라우저→devlab",
    )
    return {"ok": True}


@app.post("/dev/notes/{note_id}/analyze")
async def dev_analyze(note_id: NoteId) -> dict[str, Any]:
    """지금까지 공개된 전사로 분석을 요청합니다. **LLM 과금이 붙습니다.**

    결과는 callback으로 돌아오고, 그때 임베딩도 심겨서 `transcripts.search`가 실제 hit를 냅니다.
    """
    note = WS.notes.get(note_id)
    if note is None:
        return {"ok": False, "detail": "없는 노트입니다."}
    lines = WS.transcript(note)
    if not lines:
        return {"ok": False, "detail": "공개된 전사가 없습니다. 회의를 먼저 재생하세요."}
    analysis_id = uuid.uuid4().hex[:13].upper()
    PENDING[analysis_id] = note.id
    request = {
        "analysisId": analysis_id,
        "noteId": note.id,
        "callbackUrl": f"{DEVLAB_BASE_URL}/internal/v1/callbacks/analyses/{analysis_id}",
        "language": note.language,
        "participants": note.participants,
        "segments": [
            {"text": line, "startMs": i * 30_000, "endMs": (i + 1) * 30_000}
            for i, line in enumerate(lines)
        ],
    }
    client: httpx.AsyncClient = app.state.ai
    try:
        response = await client.post("/internal/v1/analyses", json=request)
    except httpx.HTTPError as exc:
        PENDING.pop(analysis_id, None)
        _log("분석요청", "POST /internal/v1/analyses", f"실패: {exc}", flow="devlab→ai", status=502)
        return {"ok": False, "detail": "heymoa-ai에 닿지 않습니다."}
    _log(
        "분석요청",
        "POST /internal/v1/analyses",
        f"{note.title} · 전사 {len(lines)}줄",
        request,
        flow="devlab→ai",
        status=response.status_code,
    )
    return {"ok": response.status_code == 202, "analysisId": analysis_id}


@app.post("/dev/feedback")
async def dev_feedback(payload: Annotated[dict[str, Any], Body()]) -> dict[str, bool]:
    """답이 이상했던 자리를 그 시점 상태와 함께 남깁니다. 프롬프트·도구 수정의 입력입니다."""
    record = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **payload}
    with FEEDBACK_PATH.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(record, ensure_ascii=False) + "\n")
    return {"ok": True}


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(HERE / "index.html")
