"""접수부터 callback까지, 같은 요청이 다시 왔을 때. DB가 실물이라 integration입니다.

계약은 두 경우를 다르게 정합니다.

- 진행 중 재요청: 202만. 결과가 아직 없으니 보낼 callback도 없습니다
- 완료 후 재요청: 202 + 보관된 결과를 callback으로 재발송
"""

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from heymoa.domain.entities.analysis import AnalysisResult
from tests.integration.conftest import chat_app

RESULT = AnalysisResult(
    sections={
        "overview": "이번 회의는 배포 개선을 다뤘다.",
        "action_items": "- 민수: 배포 스크립트 수정",
        "insights": "- 배포가 수동이다",
    }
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

    # 모델은 안 부릅니다. 분석기를 통째로 대역으로 바꿔서 그래프까지 안 갑니다.
    return chat_app(
        migrated,
        GenericFakeChatModel(messages=iter([AIMessage(content="안 부릅니다")])),
        analyzer=analyzer,
        callback=httpx.MockTransport(handler),
    )


def test_같은_잡을_두_번_받아도_한_번만_분석한다(migrated: str) -> None:
    """워치독이 같은 payload로 재요청합니다. 두 번 돌면 요금이 두 배입니다.

    **겹쳐서 도는 경우는 여기서 못 봅니다.** `BackgroundTasks`가 응답 뒤에 직렬로
    돌아서 두 번째 요청이 올 때는 첫 번째가 이미 끝나 있습니다. 진짜 겹침은
    `test_locks.py`가 Postgres advisory lock으로 직접 봅니다.
    """
    analyzer = CountingAnalyzer()
    callbacks: list[httpx.Request] = []

    with TestClient(_build(migrated, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202

    assert analyzer.count == 1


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
