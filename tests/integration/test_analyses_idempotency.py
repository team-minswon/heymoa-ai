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

from heymoa.domain.entities.analysis import AnalysisResult, MeetingItem, SourceCandidate
from heymoa.domain.entities.ledger import CandidateLedger
from tests.factories.transcripts import RESULT
from tests.integration.conftest import chat_app

PAYLOAD = {
    "analysisId": "0K9GVJT2C4Q11",
    "noteId": "01JNOTE000001",
    "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q11",
    "segments": [
        {"segmentId": "01JSEG0000000", "text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200}
    ],
}


def _ledger(snapshot_key: str, content: str) -> dict[str, object]:
    """요청에 실려 오는 원장입니다. 근거는 요청 전사 안의 세그먼트를 가리켜야 합니다."""
    return {
        "snapshotKey": snapshot_key,
        "candidates": [
            {
                "candidateId": "01JCAND000001",
                "revision": 9,
                "kind": "DECISION",
                "status": "OPEN",
                "closeReason": None,
                "content": content,
                "evidenceLinks": [
                    {"segmentId": "01JSEG0000000", "sequence": 1, "role": "SUPPORTS"}
                ],
                "createdSequence": 1,
                "lastEvidenceSequence": 1,
                "aiSemanticRevisionCount": 0,
            }
        ],
    }


ADOPTED = AnalysisResult(
    sections={
        "overview": (
            MeetingItem(
                content="배포 스크립트를 고치기로 했다",
                evidence=("01JSEG0000000",),
                source_candidates=(SourceCandidate(candidate_id="01JCAND000001", revision=9),),
            ),
        ),
        "action_items": (),
        "decisions": (),
    }
)
"""원장을 채택한 결과입니다. 재발송이 **채택 출처까지** 그대로인지 보려면 필요합니다."""


class CountingAnalyzer:
    def __init__(self, result: AnalysisResult = RESULT) -> None:
        self.result = result
        self.count = 0
        self.ledgers: list[CandidateLedger | None] = []
        """analyzer가 실제로 받은 원장입니다. 뒤 요청의 원장이 섞이면 여기서 드러납니다."""

    async def analyze(
        self,
        transcript: object,
        *,
        ledger: CandidateLedger | None = None,
        run_key: str,
        note_id: str = "",
    ) -> AnalysisResult:
        self.ledgers.append(ledger)
        self.count += 1
        return self.result


def _build(
    migrated: str,
    valkey_url: str,
    analyzer: CountingAnalyzer,
    callbacks: list[httpx.Request],
    *,
    failing: bool = False,
) -> FastAPI:
    def handler(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(500 if failing else 204)

    # 모델은 안 부릅니다. 분석기를 통째로 대역으로 바꿔서 그래프까지 안 갑니다.
    return chat_app(
        migrated,
        GenericFakeChatModel(messages=iter([AIMessage(content="안 부릅니다")])),
        valkey_url=valkey_url,
        analyzer=analyzer,
        callback=httpx.MockTransport(handler),
    )


def test_같은_잡을_두_번_받아도_한_번만_분석한다(migrated: str, valkey_url: str) -> None:
    """워치독이 같은 payload로 재요청합니다. 두 번 돌면 요금이 두 배입니다.

    **겹쳐서 도는 경우는 여기서 못 봅니다.** `BackgroundTasks`가 응답 뒤에 직렬로
    돌아서 두 번째 요청이 올 때는 첫 번째가 이미 끝나 있습니다. 진짜 겹침은
    `tests/integration/locks/`가 Postgres advisory lock으로 직접 봅니다.
    """
    analyzer = CountingAnalyzer()
    callbacks: list[httpx.Request] = []

    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202
        assert client.post("/internal/v1/analyses", json=PAYLOAD).status_code == 202

    assert analyzer.count == 1


def test_완료된_뒤_재요청은_결과를_다시_보낸다(migrated: str, valkey_url: str) -> None:
    analyzer = CountingAnalyzer()
    callbacks: list[httpx.Request] = []
    payload = {
        **PAYLOAD,
        "analysisId": "0K9GVJT2C4Q12",
        "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q12",
    }

    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202

    # 블록을 나가면 큐가 비워집니다. 이제 결과가 캐시에 있습니다.
    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202

    assert analyzer.count == 1, "두 번째는 보관된 결과를 씁니다"
    assert len(callbacks) == 2, "계약이 재발송을 요구합니다"


def test_뒤_요청의_원장이_와도_분석기는_첫_원장만_받는다(migrated: str, valkey_url: str) -> None:
    """같은 `analysisId`의 첫 payload가 그 잡의 정본입니다.

    server가 더 최신 원장을 들고 다시 불러도 진행 중이거나 끝난 잡의 입력을 덮지 않습니다.
    **겹쳐서 도는 경우는 여기서 못 봅니다** — `BackgroundTasks`가 직렬이라 두 번째 요청이
    올 때 첫 번째는 이미 끝나 있습니다. 진짜 겹침은 `test_locks.py`가 봅니다.
    """
    analyzer = CountingAnalyzer()
    callbacks: list[httpx.Request] = []
    first = {**PAYLOAD, "candidateLedger": _ledger("snapshot-a", "목요일에 배포한다")}
    later = {**PAYLOAD, "candidateLedger": _ledger("snapshot-b", "금요일에 배포한다")}

    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=first).status_code == 202
        assert client.post("/internal/v1/analyses", json=later).status_code == 202

    assert [snapshot.snapshot_key for snapshot in analyzer.ledgers if snapshot] == ["snapshot-a"]


def test_보관된_뒤_다른_원장으로_재요청해도_첫_결과를_그대로_보낸다(
    migrated: str, valkey_url: str
) -> None:
    """재분석 없이 보관분을 재발송합니다. **채택 출처까지 그대로여야** 합니다."""
    analyzer = CountingAnalyzer(ADOPTED)
    callbacks: list[httpx.Request] = []
    payload = {
        **PAYLOAD,
        "analysisId": "0K9GVJT2C4Q13",
        "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q13",
        "candidateLedger": _ledger("snapshot-a", "목요일에 배포한다"),
    }
    later = {**payload, "candidateLedger": _ledger("snapshot-b", "금요일에 배포한다")}

    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202
    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=later).status_code == 202

    assert callbacks[0].content == callbacks[1].content


def test_보관된_뒤_재요청에도_분석기를_다시_부르지_않는다(migrated: str, valkey_url: str) -> None:
    """앞 테스트와 같은 상황에서 **비용**만 따로 봅니다."""
    analyzer = CountingAnalyzer(ADOPTED)
    callbacks: list[httpx.Request] = []
    payload = {
        **PAYLOAD,
        "analysisId": "0K9GVJT2C4Q14",
        "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q14",
        "candidateLedger": _ledger("snapshot-a", "목요일에 배포한다"),
    }
    later = {**payload, "candidateLedger": _ledger("snapshot-b", "금요일에 배포한다")}

    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202
    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=later).status_code == 202

    assert analyzer.count == 1


def test_callback이_실패해도_보관분이_남아_재요청에_다시_나간다(
    migrated: str, valkey_url: str
) -> None:
    """알리기가 실패해도 보관은 됩니다. 보관분이 워치독 재요청의 복구 경로입니다."""
    analyzer = CountingAnalyzer(ADOPTED)
    callbacks: list[httpx.Request] = []
    payload = {
        **PAYLOAD,
        "analysisId": "0K9GVJT2C4Q15",
        "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q15",
        "candidateLedger": _ledger("snapshot-a", "목요일에 배포한다"),
    }

    with TestClient(_build(migrated, valkey_url, analyzer, callbacks, failing=True)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202
    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=payload).status_code == 202

    assert analyzer.count == 1


def test_다른_잡은_각자의_원장을_받는다(migrated: str, valkey_url: str) -> None:
    """같은 노트여도 `analysisId`가 다르면 서로 독립입니다."""
    analyzer = CountingAnalyzer()
    callbacks: list[httpx.Request] = []
    one = {
        **PAYLOAD,
        "analysisId": "0K9GVJT2C4Q16",
        "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q16",
        "candidateLedger": _ledger("snapshot-a", "목요일에 배포한다"),
    }
    two = {
        **PAYLOAD,
        "analysisId": "0K9GVJT2C4Q17",
        "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q17",
        "candidateLedger": _ledger("snapshot-b", "금요일에 배포한다"),
    }

    with TestClient(_build(migrated, valkey_url, analyzer, callbacks)) as client:
        assert client.post("/internal/v1/analyses", json=one).status_code == 202
        assert client.post("/internal/v1/analyses", json=two).status_code == 202

    assert [snapshot.snapshot_key for snapshot in analyzer.ledgers if snapshot] == [
        "snapshot-a",
        "snapshot-b",
    ]
