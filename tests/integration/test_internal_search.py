"""외부 에이전트 검색 경로 — 실제 Postgres + pgvector + pg_trgm.

받은 범위를 넓히지 않는지, 같은 질의·같은 범위에서 챗봇 도구와 같은 순서를 내는지를 운영 조립의
검색 포트로 봅니다. 의미 축에는 거리 문턱이 없어 범위 안 조각은 늘 걸립니다 — 그래서 "다른 노트의
고유 단어로 찾으면 0건"이 아니라 "범위 밖 노트가 한 건도 안 나온다"로 봅니다.
"""

from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from langchain.tools import ToolRuntime
from sqlalchemy import create_engine, text

from heymoa.application.dto.agendas import AgendaDto, NoteAgendasDto
from heymoa.application.dto.meeting_record import MeetingRecordItemDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.transcript_search import RetrievedHitDto
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.container.adapters import build_proposal_search, build_search
from heymoa.infrastructure.container.analysis_lanes import (
    build_knowledge_index,
    build_meeting_record_index,
)
from heymoa.infrastructure.persistence.agendas.agenda_index_dao import AgendaIndexDao
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.proposals import build_proposals_search
from heymoa.infrastructure.tools.transcripts import build_transcripts_search
from heymoa.presentation.internal_auth import INTERNAL_TOKEN_HEADER, InternalAuth
from tests.doubles.app import app_with
from tests.doubles.assembly import FakeEmbeddings
from tests.doubles.database import database_for, registry_for
from tests.doubles.ports import Sources
from tests.factories.chat import context
from tests.factories.notes import brief, workspace
from tests.factories.policies import RENDERING, tool_deps

TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다
NOTE_A = "0K9GVJT2C4N1A"
NOTE_B = "0K9GVJT2C4N1B"
PROJECT_A = parse_tsid("0K9GVJT2C4P1A")
PROJECT_B = parse_tsid("0K9GVJT2C4P1B")
ONLY_IN_B = "환율 헤지"
"""노트 B 에만 있는 말입니다."""

_UNITS = (
    (NOTE_A, "배포 파이프라인 롤백 절차를 다시 정합니다", 0),
    (NOTE_A, "회의실 예약은 다음 주에 옮깁니다", 1000),
    (NOTE_A, "배포 전에 결제 모듈 점검을 끝냅니다", 2000),
    (NOTE_B, "환율 헤지 포지션을 줄이고 배포 일정은 미룹니다", 0),
)
_PROPOSALS = (
    ("0K9GVJT2C4Q4A", NOTE_A, "배포 롤백 절차를 문서로 남긴다", 7),
    ("0K9GVJT2C4Q4B", NOTE_A, "회의실을 다음 주로 옮긴다", 4),
    ("0K9GVJT2C4Q4C", NOTE_A, "배포 전에 결제 모듈을 점검한다", 2),
    ("0K9GVJT2C4Q4D", NOTE_B, "환율 헤지 포지션을 줄이고 배포를 미룬다", 1),
)


@pytest.fixture
def seeded(schema: str) -> Iterator[str]:
    engine = create_engine(schema)
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE transcript_units, candidate_index, agenda_index, agenda_settle_progress,"
                " project_knowledge_index, project_knowledge_versions CASCADE"
            )
        )
        for note_id, body, start_ms in _UNITS:
            conn.execute(
                text(
                    "INSERT INTO transcript_units (note_id, kind, text, start_ms, embedding, metadata)"
                    " VALUES (:n, 'CHUNK', :t, :s, CAST(:e AS vector), '{}'::jsonb)"
                ),
                {"n": note_id, "t": body, "s": start_ms, "e": str(_vector(body))},
            )
        for candidate_id, note_id, content, revision in _PROPOSALS:
            conn.execute(
                text(
                    "INSERT INTO candidate_index (candidate_id, note_id, created_sequence, content,"
                    " embedding, embedding_status, revision, kind, status, metadata)"
                    " VALUES (:c, :n, 1, :t, CAST(:e AS vector), 'EMBEDDED', :r, 'DECISION', 'OPEN',"
                    " '{}'::jsonb)"
                ),
                {
                    "c": candidate_id,
                    "n": note_id,
                    "t": content,
                    "r": revision,
                    "e": str(_vector(content)),
                },
            )
    engine.dispose()
    yield schema


def _vector(body: str) -> list[float]:
    """검색어를 임베딩하는 대역과 같은 규칙이어야 의미 축이 실제로 순서를 가릅니다."""
    return FakeEmbeddings._vector(body)


@pytest.fixture
def database(seeded: str) -> Iterator[TransactionRunner]:
    made = database_for(seeded)
    yield made
    made.engine.dispose()


def _ports(database: TransactionRunner, embeddings: Any = None) -> dict[str, Any]:
    """`container.assemble` 이 챗봇과 함께 쓰려고 조립하는 검색 포트 넷입니다."""
    registry = registry_for(database, embeddings or FakeEmbeddings())
    return {
        "transcripts": build_search(registry),
        "proposals": build_proposal_search(registry),
        "agendas": registry.get(AgendaIndexDao),
        "knowledge": build_knowledge_index(load_policies(), registry),
        "records": build_meeting_record_index(load_policies(), registry),
    }


def _service(database: TransactionRunner, embeddings: Any = None) -> InternalSearchService:
    return _service_of(_ports(database, embeddings))


def _service_of(ports: dict[str, Any]) -> InternalSearchService:
    return InternalSearchService(**ports, policy=load_policies().internal_search)


async def _post(service: InternalSearchService, path: str, body: dict[str, Any]) -> Any:
    app = app_with(search=service, auth=InternalAuth(TOKEN))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(
            f"/internal/v1{path}", json=body, headers={INTERNAL_TOKEN_HEADER: TOKEN}
        )


def _notes_of(response: Any) -> set[str]:
    return {item["noteId"] for item in response.json()["items"]}


async def test_노트_A_만_넘기면_B_에만_있는_말로_찾아도_전사에_B_가_안_나온다(
    database: TransactionRunner,
) -> None:
    response = await _post(
        _service(database), "/transcripts/search", {"query": ONLY_IN_B, "noteIds": [NOTE_A]}
    )

    assert _notes_of(response) == {NOTE_A}


async def test_노트_A_만_넘기면_B_에만_있는_말로_찾아도_명제에_B_가_안_나온다(
    database: TransactionRunner,
) -> None:
    response = await _post(
        _service(database), "/proposals/search", {"query": ONLY_IN_B, "noteIds": [NOTE_A]}
    )

    assert _notes_of(response) == {NOTE_A}


async def test_노트_A_만_넘기면_B_의_안건은_안_나온다(database: TransactionRunner) -> None:
    agendas = AgendaIndexDao(database, FakeEmbeddings())
    for note_id, agenda_id, title in (
        (NOTE_A, "0K9GVJT2C4G1A", "배포 롤백"),
        (NOTE_B, "0K9GVJT2C4G1B", "환율 헤지"),
    ):
        await agendas.save_titles(
            parse_tsid(note_id),
            NoteAgendasDto(1, (AgendaDto(parse_tsid(agenda_id), None, title, False, ()),)),
        )

    response = await _post(
        _service(database), "/agendas/search", {"query": ONLY_IN_B, "noteIds": [NOTE_A]}
    )

    assert _notes_of(response) == {NOTE_A}


class _Recorded:
    """챗봇 도구가 실제 검색 포트에서 받아 간 결과를 남깁니다. 검색은 그대로 실제 포트가 합니다."""

    def __init__(self, port: Any) -> None:
        self._port = port
        self.returned: list[Any] = []

    async def find_similar(self, scope: NoteScopeVo, query: str, limit: int) -> list[Any]:
        found = await self._port.find_similar(scope, query, limit)
        self.returned.extend(found)
        return list(found)

    async def find_indexed_notes(self, note_ids: Any) -> frozenset[str]:
        found: frozenset[str] = await self._port.find_indexed_notes(note_ids)
        return found


def _chat_context() -> AgentContext:
    sources = Sources(notes=workspace(brief(NOTE_A), brief(NOTE_B)))
    return replace(context(), sources=sources)


def _runtime(ctx: AgentContext) -> ToolRuntime[AgentContext]:
    return ToolRuntime(
        state={},
        context=ctx,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )


async def _chat_search(tool: Any, query: str) -> None:
    """챗봇이 노트 A 를 골라 질의 하나로 부른 것과 같습니다."""
    ctx = _chat_context()
    label = ctx.references.notes.label_of(NOTE_A)
    await tool.ainvoke({"queries": [query], "notes": [label], "runtime": _runtime(ctx)})


def _transcript_key(retrieved: RetrievedHitDto) -> dict[str, Any]:
    hit = retrieved.hit
    return {"noteId": hit.note_id, "startMs": hit.start_ms, "text": hit.text}


async def test_같은_질의와_범위면_전사_경로가_챗봇_검색과_같은_순서를_낸다(
    database: TransactionRunner,
) -> None:
    """한도를 챗봇과 같게 둡니다. 레인마다 한도의 몇 배를 읽어 합치므로 한도가 다르면 순서가 갈릴 수 있습니다."""
    ports = _ports(database)
    recorded = _Recorded(ports["transcripts"])
    await _chat_search(build_transcripts_search(tool_deps(search=recorded), RENDERING), "배포")

    response = await _post(
        _service_of(ports),
        "/transcripts/search",
        {"query": "배포", "noteIds": [NOTE_A], "limit": RENDERING.search_hits},
    )

    assert [
        {key: item[key] for key in ("noteId", "startMs", "text")}
        for item in response.json()["items"]
    ] == [_transcript_key(each) for each in recorded.returned]


async def test_같은_질의와_범위면_명제_경로가_챗봇_검색과_같은_순서를_낸다(
    database: TransactionRunner,
) -> None:
    ports = _ports(database)
    recorded = _Recorded(ports["proposals"])
    await _chat_search(
        build_proposals_search(tool_deps(proposals=recorded), RENDERING), "배포 롤백"
    )

    response = await _post(
        _service_of(ports), "/proposals/search", {"query": "배포 롤백", "noteIds": [NOTE_A]}
    )

    assert [item["proposalId"] for item in response.json()["items"]] == [
        each.proposal_id for each in recorded.returned
    ]


def _item(item_id: str, content: str) -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(parse_tsid(item_id), 1),
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


async def _approve(database: TransactionRunner, project_id: Tsid, item: ApprovedItemDto) -> None:
    index = build_knowledge_index(load_policies(), registry_for(database, FakeEmbeddings()))
    await index.apply_changes(project_id, 1, (item,), ())
    await index.advance_version(project_id, 1)


@pytest.fixture
async def knowledge(database: TransactionRunner) -> AsyncIterator[TransactionRunner]:
    """두 프로젝트가 같은 말을 담은 승인 항목을 하나씩 갖습니다."""
    await _approve(database, PROJECT_A, _item("0K9GVJT2C4K1A", "배포는 금요일에 한다"))
    await _approve(database, PROJECT_B, _item("0K9GVJT2C4K1B", "배포는 금요일에 한다"))
    yield database


async def test_넘기지_않은_프로젝트의_지식은_안_나온다(knowledge: TransactionRunner) -> None:
    response = await _post(
        _service(knowledge),
        "/knowledge/search",
        {"query": "배포", "projectIds": [PROJECT_A.to_string()]},
    )

    assert {item["projectId"] for item in response.json()["items"]} == {PROJECT_A.to_string()}


class _EmbeddingDown(FakeEmbeddings):
    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("임베딩 제공자가 답하지 않습니다")


async def test_지식_검색어를_임베딩하지_못하면_424_다(knowledge: TransactionRunner) -> None:
    """빈 결과로 바꾸면 "없음"과 "못 읽음"이 섞이고, 그대로 두면 5xx 로 태스크가 빠집니다."""
    response = await _post(
        _service(knowledge, _EmbeddingDown()),
        "/knowledge/search",
        {"query": "배포", "projectIds": [PROJECT_A.to_string()]},
    )

    assert (response.status_code, response.json()["code"]) == (424, "SEARCH_UNAVAILABLE")


RECORD_NOTE_A = parse_tsid("0K9GVJT2C4N1A")
RECORD_NOTE_B = parse_tsid("0K9GVJT2C4N1B")


@pytest.fixture
async def records(database: TransactionRunner, seeded: str) -> AsyncIterator[TransactionRunner]:
    """두 회의가 같은 말을 담은 회의록 전용 항목을 하나씩 갖습니다."""
    engine = create_engine(seeded)
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE meeting_record_index, meeting_record_versions"))
    engine.dispose()
    index = build_meeting_record_index(load_policies(), registry_for(database, FakeEmbeddings()))
    await index.apply_changes(
        PROJECT_A,
        1,
        (
            MeetingRecordItemDto(
                RECORD_NOTE_A, parse_tsid("0K9GVJT2C4M1A"), 1, "배포는 금요일에 한다"
            ),
            MeetingRecordItemDto(
                RECORD_NOTE_B, parse_tsid("0K9GVJT2C4M1B"), 1, "배포는 금요일에 한다"
            ),
        ),
    )
    yield database


async def test_넘기지_않은_노트의_회의록_항목은_안_나온다(records: TransactionRunner) -> None:
    response = await _post(
        _service(records),
        "/meeting-records/search",
        {"query": "배포", "noteIds": [RECORD_NOTE_A.to_string()]},
    )

    assert [item["noteId"] for item in response.json()["items"]] == [RECORD_NOTE_A.to_string()]


async def test_회의록_검색어를_임베딩하지_못하면_424_다(records: TransactionRunner) -> None:
    response = await _post(
        _service(records, _EmbeddingDown()),
        "/meeting-records/search",
        {"query": "배포", "noteIds": [RECORD_NOTE_A.to_string()]},
    )

    assert (response.status_code, response.json()["code"]) == (424, "SEARCH_UNAVAILABLE")
