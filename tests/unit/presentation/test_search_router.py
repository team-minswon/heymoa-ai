"""대상별 검색 경로. 토큰 없이는 닫혀 있고, 범위·결과 수를 경계에서 막고, 검색 불가를 5xx 로 내지 않습니다."""

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from heymoa.application.dto.meeting_record import MeetingRecordScoreDto
from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.agendas import FoundAgendaDto
from heymoa.application.interfaces.knowledge.project_knowledge_index import KnowledgeScoreDto
from heymoa.application.interfaces.search.proposal_search import FoundProposalDto
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import InternalSearchPolicy, RetrievalChannel
from heymoa.application.services.internal_search_service import InternalSearchService
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo
from heymoa.presentation.internal_auth import INTERNAL_TOKEN_HEADER, InternalAuth
from tests.doubles.app import app_with

TOKEN = "internal-token"  # noqa: S105 — 테스트용 자리표시자입니다
NOTE = "0NOTE00000001"
PROJECT = "0K9GVJT2C4P0A"
ITEM = "0K9GVJT2C4K0A"
WRONG = "wrong-token"  # noqa: S105 — 테스트용 자리표시자입니다
POLICY = InternalSearchPolicy(default_limit=10, max_limit=30)
RECORD = "0K9GVJT2C4M0A"
RECORD_NOTE = "0K9GVJT2C4N0A"
NOTE_PATHS = (
    "/transcripts/search",
    "/proposals/search",
    "/agendas/search",
    "/meeting-records/search",
)


class _Ports:
    def __init__(self, *, unavailable: bool = False) -> None:
        self.unavailable = unavailable

    def _check(self) -> None:
        if self.unavailable:
            raise SearchUnavailableError("색인이 답하지 않습니다")

    async def find_similar(self, scope: NoteScopeVo, query: str, limit: int) -> list[Any]:
        self._check()
        return []

    async def find_indexed_notes(self, note_ids: Any) -> frozenset[str]:
        return frozenset()


class _Transcripts(_Ports):
    async def find_similar(self, scope: NoteScopeVo, query: str, limit: int) -> list[Any]:
        self._check()
        hits = [SearchHitVo(NOTE, "재시도는 세 번", 1200), SearchHitVo(NOTE, "한도는 열 번", 5400)]
        return [RetrievedHitDto(hit, frozenset({RetrievalChannel.VECTOR})) for hit in hits]


class _Proposals(_Ports):
    async def find_similar(self, scope: NoteScopeVo, query: str, limit: int) -> list[Any]:
        self._check()
        return [FoundProposalDto(NOTE, "0K9GVJT2C4D0A", 2)]


class _Agendas(_Ports):
    async def find_similar(self, scope: NoteScopeVo, query: str, limit: int) -> list[Any]:
        self._check()
        return [FoundAgendaDto(NOTE, "0K9GVJT2C4G0A", "결제 정책")]


class _Knowledge(_Ports):
    async def find_scores(self, project_id: Any, queries: tuple[str, ...]) -> Any:
        self._check()
        reference = ApprovedReferenceDto(parse_tsid(ITEM), 3)
        return ((KnowledgeScoreDto(reference, 0.4, 0.7),),)


class _Records(_Ports):
    async def find_scores(self, note_ids: Any, query: str) -> Any:
        self._check()
        return (MeetingRecordScoreDto(parse_tsid(RECORD_NOTE), parse_tsid(RECORD), 2, 0.4, 0.7),)


def _app(*, unavailable: bool = False) -> Any:
    transcripts, proposals, agendas, knowledge, records = (
        kind(unavailable=unavailable)
        for kind in (_Transcripts, _Proposals, _Agendas, _Knowledge, _Records)
    )
    search = InternalSearchService(transcripts, proposals, agendas, knowledge, records, POLICY)  # type: ignore[arg-type]
    return app_with(search=search, auth=InternalAuth(TOKEN))


async def _post(
    path: str, body: dict[str, Any], *, token: str | None = TOKEN, app: Any = None
) -> Any:
    headers = {INTERNAL_TOKEN_HEADER: token} if token is not None else {}
    async with AsyncClient(
        transport=ASGITransport(app=app or _app()), base_url="http://test"
    ) as client:
        return await client.post(f"/internal/v1{path}", json=body, headers=headers)


def _notes(**overrides: Any) -> dict[str, Any]:
    return {"query": "결제 재시도", "noteIds": [NOTE], **overrides}


@pytest.mark.parametrize("path", [*NOTE_PATHS, "/knowledge/search"])
async def test_토큰이_없으면_어느_검색_경로도_401_이다(path: str) -> None:
    response = await _post(path, _notes(), token=None)

    assert response.status_code == 401


async def test_틀린_토큰도_401_이다() -> None:
    response = await _post("/transcripts/search", _notes(), token=WRONG)

    assert response.status_code == 401


async def test_전사는_순위와_본문_조각을_준다() -> None:
    response = await _post("/transcripts/search", _notes())

    assert response.json()["items"] == [
        {"rank": 1, "noteId": NOTE, "startMs": 1200, "text": "재시도는 세 번"},
        {"rank": 2, "noteId": NOTE, "startMs": 5400, "text": "한도는 열 번"},
    ]


async def test_명제는_ID_와_판만_준다() -> None:
    response = await _post("/proposals/search", _notes())

    assert response.json()["items"] == [
        {"rank": 1, "noteId": NOTE, "proposalId": "0K9GVJT2C4D0A", "revision": 2}
    ]


async def test_안건은_ID_만_준다() -> None:
    response = await _post("/agendas/search", _notes())

    assert response.json()["items"] == [{"rank": 1, "noteId": NOTE, "agendaId": "0K9GVJT2C4G0A"}]


async def test_지식은_프로젝트와_항목_판을_준다() -> None:
    response = await _post("/knowledge/search", {"query": "결제", "projectIds": [PROJECT]})

    assert response.json()["items"] == [
        {"rank": 1, "projectId": PROJECT, "itemId": ITEM, "revision": 3}
    ]


async def test_회의록_항목은_노트와_항목_판을_준다() -> None:
    response = await _post("/meeting-records/search", _notes())

    assert response.json()["items"] == [
        {"rank": 1, "noteId": RECORD_NOTE, "itemId": RECORD, "revision": 2}
    ]


@pytest.mark.parametrize("path", NOTE_PATHS)
async def test_노트_범위가_비면_400_이다(path: str) -> None:
    response = await _post(path, _notes(noteIds=[]))

    assert response.status_code == 400


async def test_지식_범위가_비면_400_이다() -> None:
    response = await _post("/knowledge/search", {"query": "결제", "projectIds": []})

    assert response.status_code == 400


async def test_프로젝트_ID_가_TSID_가_아니면_400_이다() -> None:
    response = await _post("/knowledge/search", {"query": "결제", "projectIds": ["project-1"]})

    assert response.status_code == 400


async def test_limit_이_상한을_넘으면_400_이다() -> None:
    response = await _post("/transcripts/search", _notes(limit=POLICY.max_limit + 1))

    assert (response.status_code, response.json()["code"]) == (400, "INVALID_REQUEST")


async def test_limit_이_1_보다_작으면_400_이다() -> None:
    response = await _post("/transcripts/search", _notes(limit=0))

    assert response.status_code == 400


@pytest.mark.parametrize("path", ["/proposals/search", "/meeting-records/search"])
async def test_검색을_쓸_수_없으면_5xx_가_아니라_424_다(path: str) -> None:
    response = await _post(path, _notes(), app=_app(unavailable=True))

    assert (response.status_code, response.json()["code"]) == (424, "SEARCH_UNAVAILABLE")
