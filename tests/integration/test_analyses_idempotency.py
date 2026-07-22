"""접수부터 callback까지, 같은 요청이 두 번 왔을 때. DB가 실물이라 integration이다."""

import httpx
from fastapi.testclient import TestClient

from heymoa_ai.domain.entities.analysis import ActionItem, AnalysisResult, Insight
from heymoa_ai.infrastructure.config import Settings
from heymoa_ai.presentation.app import create_app

RESULT = AnalysisResult(
    overview="이번 회의는 배포 개선을 다뤘다.",
    action_items=(ActionItem(content="배포 스크립트 수정", assignee="민수"),),
    insights=(Insight(content="배포가 수동이다"),),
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

    async def analyze(self, transcript: object) -> AnalysisResult:
        self.count += 1
        return RESULT


def test_같은_analysisId를_두_번_보내면_분석은_한_번만_돈다(migrated: str) -> None:
    callbacks: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(204)

    analyzer = CountingAnalyzer()
    # 소비자를 1로 고정한다 — 두 잡이 동시에 돌면 둘 다 캐시 미스가 될 수 있다.
    app = create_app(Settings(database_url=migrated, analysis_workers=1))
    app.state.analyzer_override = analyzer
    app.state.transport_override = httpx.MockTransport(handler)

    with TestClient(app) as client:
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202

    assert analyzer.count == 1, "두 번째는 보관된 결과를 쓴다"
    assert len(callbacks) == 2, "그래도 callback은 두 번 나간다 — 계약이 재발송을 요구한다"
