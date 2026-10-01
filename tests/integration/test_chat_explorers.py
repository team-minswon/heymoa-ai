"""맡기는 구조 — 실제 Postgres + pgvector + 실제 그래프로 위임에서 답까지.

오케스트레이터가 회의 탐색 agent 에 맡기고, 탐색 agent 가 운영 전사 색인으로 찾고, 발견을 보고하고,
오케스트레이터가 그 번호를 답의 표식으로 잇는 길을 끝까지 봅니다. 대본 모델 하나가 두 자리를 차례로
맡습니다(오케스트레이터 → 탐색 agent → 탐색 agent → 오케스트레이터).
"""

import logging
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from httpx import ASGITransport
from langchain_core.messages import AIMessage, ToolCall
from sqlalchemy import create_engine, text

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.infrastructure.llm.measure import TiktokenMeasure
from heymoa.infrastructure.persistence.engine import create_engine as create_async_engine
from heymoa.infrastructure.persistence.engine import create_session_factory
from heymoa.infrastructure.persistence.search import PgTranscriptIndex
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles import assembly
from tests.doubles.assembly import FakeEmbeddings
from tests.factories.policies import BUDGET, POOL
from tests.integration.conftest import (
    ScriptedChatModel,
    _Server,
    chat_app,
    chat_policies,
    new_turn_id,
    turn_frames,
)

CHAT_ID = "0K9GVJT2C4Q3A"
WORKSPACE_ID = "0WS0000000001"
OUR_NOTE = "0NOTE00000001"
OTHER_NOTE = "0NOTE99999999"
OUR_TEXT = "결제 모듈 리팩터링을 다음 스프린트에 넣기로 했습니다"
OTHER_TEXT = "남의 워크스페이스에서 결제 모듈 얘기를 했습니다"
INNER = "탐색 안에서만 쓰는 정리 문장입니다"
CITED = "결제 모듈 리팩터링은 다음 스프린트에 들어갑니다 [N1]."
EMBEDDING = load_policies().gateway.embedding
INDEXING = load_policies().indexing
METRIC_LOGGER = "heymoa.infrastructure.observability.metrics"


@pytest.fixture
def explorers_db(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE transcript_units CASCADE"))
        for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
        conn.execute(text("DROP TABLE IF EXISTS checkpoint_migrations CASCADE"))
    engine.dispose()
    yield schema


@pytest.fixture
async def seeded(explorers_db: str) -> AsyncIterator[str]:
    """두 워크스페이스의 전사를 심습니다. 하나는 우리 것, 하나는 남의 것입니다."""
    engine = create_async_engine(explorers_db, POOL, BUDGET)
    index = TranscriptIndexingService(
        PgTranscriptIndex(create_session_factory(engine), FakeEmbeddings()),
        TiktokenMeasure(EMBEDDING.model),
        INDEXING.max_chunk_size,
    )
    for note_id, body in ((OUR_NOTE, OUR_TEXT), (OTHER_NOTE, OTHER_TEXT)):
        segment = TranscriptSegment(
            segment_id=parse_tsid("01JSEG0120000"), text=body, start_ms=120000, end_ms=125000
        )
        await index.index_transcript(note_id, Transcript(segments=(segment,)))
    await engine.dispose()
    yield explorers_db


def _delegating_model() -> ScriptedChatModel:
    """오케스트레이터 → 탐색(검색) → 탐색(보고) → 오케스트레이터 순으로 답합니다."""
    delegate = ToolCall(
        name="meetings_explore",
        args={"question": "결제 얘기 있었나요?", "goal": "결제 모듈 리팩터링 일정"},
        id="o1",
    )
    search = ToolCall(name="transcripts_search", args={"queries": ["결제 모듈 리팩터링"]}, id="e1")
    finding = {
        "target": "transcript",
        "certainty": "confirmed",
        "fact": "결제 모듈 리팩터링은 다음 스프린트에 넣기로 했습니다",
        "refs": ["N1"],
        "meeting": "N1 스프린트 회의",
        "when": "2:00",
        "previous": "",
        "chain": "",
    }
    report = ToolCall(
        name="report_findings",
        args={
            "findings": [finding],
            "searched": "워크스페이스 전사",
            "missing": [],
            "exhausted": False,
        },
        id="e2",
    )
    return ScriptedChatModel(
        replies=[
            AIMessage(content="회의에서 찾아볼게요.", tool_calls=[delegate]),
            AIMessage(content="전사에서 결제 얘기를 찾습니다.", tool_calls=[search]),
            AIMessage(content=INNER, tool_calls=[report]),
            AIMessage(content=CITED),
        ],
        prompts=[],
    )


def _app(db: str, valkey_url: str, model: ScriptedChatModel, server: _Server | None = None) -> Any:
    return chat_app(
        db,
        model=model,
        valkey_url=valkey_url,
        embeddings=FakeEmbeddings(),
        server=httpx.MockTransport(server or _Server()),
    )


async def _send(app: Any, message: str) -> list[dict[str, Any]]:
    turn_id = new_turn_id()
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://ai") as client:
        response = await client.post(
            f"/internal/v1/agent-chats/{CHAT_ID}/messages",
            json={
                "message": message,
                "workspaceId": WORKSPACE_ID,
                "requestedBy": "이민형",
                "turnId": turn_id,
                "toolCredentials": {},
            },
        )
    assert response.status_code == 202, response.text
    return await turn_frames(app, turn_id)


def _seen(model: ScriptedChatModel, call: int) -> str:
    return "".join(str(m.content) for m in model.prompts[call])


async def test_위임에서_답까지_이어지고_표식이_걷힌다(seeded: str, valkey_url: str) -> None:
    app = _app(seeded, valkey_url, _delegating_model())

    async with app.router.lifespan_context(app):
        events = await _send(app, "결제 얘기 있었나요?")

    assert (
        events[-1]["content"]
        == "회의에서 찾아볼게요.\n결제 모듈 리팩터링은 다음 스프린트에 들어갑니다."
    )


async def test_탐색_agent_가_운영_색인에서_찾는다(seeded: str, valkey_url: str) -> None:
    model = _delegating_model()
    app = _app(seeded, valkey_url, model)

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    assert OUR_TEXT in _seen(model, 2)


async def test_탐색_agent_도_남의_워크스페이스_전사는_못_본다(seeded: str, valkey_url: str) -> None:
    model = _delegating_model()
    app = _app(seeded, valkey_url, model)

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    assert OTHER_TEXT not in _seen(model, 2)


async def test_오케스트레이터는_발견만_받고_원_결과는_안_받는다(
    seeded: str, valkey_url: str
) -> None:
    model = _delegating_model()
    app = _app(seeded, valkey_url, model)

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    final = _seen(model, 3)
    assert ("다음 스프린트에 넣기로 했습니다[N1]" in final, "전사에서 찾은 대목" in final) == (
        True,
        False,
    )


async def test_답의_표식이_발견의_번호로_이어진다(
    seeded: str, valkey_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    """번호표를 탐색 agent 와 같이 써서, 탐색이 매긴 번호가 답에서 아는 번호입니다."""
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)
    app = _app(seeded, valkey_url, _delegating_model())

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    line = next(r.getMessage() for r in caplog.records if "first_token_ms" in r.getMessage())
    assert "unknown_marks=0" in line and "claims=1" in line


async def test_스트림에_탐색_agent_의_내부_글이_안_나간다(seeded: str, valkey_url: str) -> None:
    app = _app(seeded, valkey_url, _delegating_model())

    async with app.router.lifespan_context(app):
        events = await _send(app, "결제 얘기 있었나요?")

    shown = "".join(str(e.get("delta", "")) + str(e.get("text", "")) for e in events)
    assert INNER not in shown


async def test_진행이_단계_줄로_보인다(seeded: str, valkey_url: str) -> None:
    app = _app(seeded, valkey_url, _delegating_model())

    async with app.router.lifespan_context(app):
        events = await _send(app, "결제 얘기 있었나요?")

    tools = [e["tool"] for e in events if e["event"] == "tool_call_start"]
    assert tools == ["meetings.explore", "transcripts.search"]


async def test_맡긴_수와_탐색_호출이_지표에_남는다(
    seeded: str, valkey_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger=METRIC_LOGGER)
    app = _app(seeded, valkey_url, _delegating_model())

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    line = next(r.getMessage() for r in caplog.records if "first_token_ms" in r.getMessage())
    assert "delegations=1 explorer_calls=2" in line


async def test_스위치를_끄면_읽기_도구가_오케스트레이터에_직결된다(
    seeded: str, valkey_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    policies = chat_policies(**{"chat.delegation.enabled": False})
    monkeypatch.setattr(assembly, "load_policies", lambda: policies)
    model = ScriptedChatModel(replies=[AIMessage(content="답입니다")], prompts=[])
    app = _app(seeded, valkey_url, model)

    async with app.router.lifespan_context(app):
        await _send(app, "결제 얘기 있었나요?")

    assert ("transcripts_search" in model.bound, "meetings_explore" in model.bound) == (True, False)
