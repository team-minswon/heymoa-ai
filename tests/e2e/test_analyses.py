"""요청 접수부터 callback까지. analyzer만 스텁이고 나머지는 실물이다."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app

RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items="- 민수: 배포 스크립트 수정",
    insights="- 배포가 수동이다",
)

PAYLOAD = {
    "analysisId": "01JABCDEFGHIJ",
    "noteId": "01JNOTE000001",
    "callbackUrl": "http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ",
    "language": "ko",
    "participants": ["민수"],
    "segments": [{"text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200, "speaker": "민수"}],
}


class StubAnalyzer:
    def __init__(self) -> None:
        self.called = asyncio.Event()

    async def analyze(self, transcript: object) -> AnalysisResult:
        self.called.set()
        return RESULT


@pytest.fixture
def callbacks() -> list[httpx.Request]:
    return []


@pytest.fixture
def client(callbacks: list[httpx.Request], migrated: str) -> TestClient:
    """멱등성 캐시가 DB를 치므로 e2e도 실물 Postgres가 필요하다."""

    def handler(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(204)

    app = create_app(Settings(database_url=migrated))
    app.state.analyzer_override = StubAnalyzer()
    app.state.transport_override = httpx.MockTransport(handler)
    return TestClient(app)


def test_전사를_보내면_202가_즉시_돌아온다(client: TestClient) -> None:
    with client:
        response = client.post("/internal/v1/analyses", json=PAYLOAD)

    assert response.status_code == 202
    assert response.json() == {"analysisId": "01JABCDEFGHIJ", "status": "ACCEPTED"}


def test_잠시_뒤_결과가_callback으로_간다(
    client: TestClient, callbacks: list[httpx.Request]
) -> None:
    with client:
        client.post("/internal/v1/analyses", json=PAYLOAD)

    assert len(callbacks) == 1
    body = json.loads(callbacks[0].read())
    assert body["status"] == "SUCCEEDED"
    assert body["overview"] == "이번 회의는 배포 개선을 다뤘다."
    assert body["actionItems"] == "- 민수: 배포 스크립트 수정"


def test_계약에_없는_필드는_422다(client: TestClient) -> None:
    with client:
        response = client.post("/internal/v1/analyses", json={**PAYLOAD, "extra": 1})

    assert response.status_code == 422


def test_전사가_비어_있으면_422다(client: TestClient) -> None:
    """빈 전사를 LLM까지 보내면 요약할 것이 없다는 답만 돌아온다."""
    with client:
        response = client.post("/internal/v1/analyses", json={**PAYLOAD, "segments": []})

    assert response.status_code == 422


def test_공백뿐인_세그먼트는_422다(client: TestClient) -> None:
    """길이만 재면 통과한다. 그대로 두면 빈 전사에 LLM 비용을 쓴다."""
    payload = {**PAYLOAD, "segments": [{"text": "   ", "startMs": 0, "endMs": 100}]}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 422


def test_필수_필드가_없으면_422다(client: TestClient) -> None:
    payload = {k: v for k, v in PAYLOAD.items() if k != "segments"}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 422
