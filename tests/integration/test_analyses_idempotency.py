"""접수부터 callback까지, 같은 요청이 다시 왔을 때. DB가 실물이라 integration입니다.

계약은 두 경우를 다르게 정합니다.

- 진행 중 재요청: 202만. 결과가 아직 없으니 보낼 callback도 없습니다
- 완료 후 재요청: 202 + 보관된 결과를 callback으로 재발송
"""

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import compose_fake
from heymoa_ai.domain.entities.analysis import AnalysisResult
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app

RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items="- 민수: 배포 스크립트 수정",
    insights="- 배포가 수동이다",
)

PAYLOAD = {
    "analysisId": "01JIDEM000001",
    "noteId": "01JNOTE000001",
    "callbackUrl": "http://server/internal/v1/callbacks/analyses/01JIDEM000001",
    "segments": [{"text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200}],
}


class CountingAnalyzer:
    def __init__(self) -> None:
        self.count = 0

    async def analyze(
        self, transcript: object, *, run_key: str, note_id: str = ""
    ) -> AnalysisResult:
        self.count += 1
        return RESULT


def _build(migrated: str, analyzer: CountingAnalyzer, callbacks: list[httpx.Request]) -> FastAPI:
    def handler(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(204)

    # 소비자를 기본값(2)으로 둡니다. 1로 고정하면 진행 중 중복 문제가 가려집니다.
    # 채팅 agent가 붙은 뒤로 lifespan이 LLM 클라이언트를 만듭니다. 키가 없으면 기동에서
    # 죽습니다 — 여기 테스트는 분석만 보고 LLM을 부르지 않으니 더미로 채웁니다.
    app = create_app(
        Settings(
            database_url=migrated,
            openai_api_key="sk-test",  # type: ignore[arg-type]
            heymoa_server_base_url="http://server",  # callbackUrl origin과 같아야 202입니다
        ),
        build=compose_fake(analyzer=analyzer, callback=httpx.MockTransport(handler)),
    )
    return app


def test_진행_중_재요청은_분석을_한_번만_돌린다(migrated: str) -> None:
    """소비자가 둘이라 큐 dedup이 없으면 같은 전사를 두 번 분석합니다."""
    analyzer = CountingAnalyzer()
    callbacks: list[httpx.Request] = []

    with TestClient(_build(migrated, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202

    assert analyzer.count == 1
    assert len(callbacks) == 1, "진행 중 재요청에는 보낼 결과가 아직 없습니다"


def test_완료된_뒤_재요청은_결과를_다시_보낸다(migrated: str) -> None:
    analyzer = CountingAnalyzer()
    callbacks: list[httpx.Request] = []
    payload = {
        **PAYLOAD,
        "analysisId": "01JIDEM000002",
        "callbackUrl": "http://server/internal/v1/callbacks/analyses/01JIDEM000002",
    }

    with TestClient(_build(migrated, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202

    # 블록을 나가면 큐가 비워집니다. 이제 결과가 캐시에 있습니다.
    with TestClient(_build(migrated, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202

    assert analyzer.count == 1, "두 번째는 보관된 결과를 씁니다"
    assert len(callbacks) == 2, "계약이 재발송을 요구합니다"
