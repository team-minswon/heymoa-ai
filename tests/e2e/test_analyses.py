"""요청 접수부터 callback까지. analyzer만 스텁이고 나머지는 실물입니다."""

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from heymoa.domain.entities.analysis import AnalysisResult
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from tests.doubles.assembly import TOKEN, test_app
from tests.factories.transcripts import RESULT

PAYLOAD = {
    "analysisId": "0K9GVJT2C4Q1Z",
    "noteId": "01JNOTE000001",
    "callbackUrl": "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
    "language": "ko",
    "participants": ["민수"],
    "segments": [
        {
            "segmentId": "01JSEG0000000",
            "text": "배포 스크립트 고치자",
            "startMs": 0,
            "endMs": 1200,
            "speaker": "민수",
        }
    ],
}


class StubAnalyzer:
    def __init__(self) -> None:
        self.called = asyncio.Event()
        self.segments: tuple[TranscriptSegment, ...] = ()
        """analyzer가 실제로 받은 전사입니다. 폐기된 행이 여기까지 오면 안 됩니다."""

    async def analyze(
        self,
        transcript: Transcript,
        *,
        ledger: object | None = None,
        run_key: str,
        note_id: str = "",
    ) -> AnalysisResult:
        self.called.set()
        self.segments = transcript.segments
        return RESULT


class _UnusedModel:
    """채팅을 안 쓰는 파일이라 배선만 채웁니다. 부르면 그것이 버그입니다."""

    def bind_tools(self, tools: object, *args: object, **kwargs: object) -> "_UnusedModel":
        raise AssertionError("이 파일은 채팅을 쓰지 않습니다")

    async def ainvoke(self, value: object, /, *args: object, **kwargs: object) -> object:
        raise AssertionError("이 파일은 채팅을 쓰지 않습니다")


@pytest.fixture
def callbacks() -> list[httpx.Request]:
    return []


@pytest.fixture
def analyzer() -> StubAnalyzer:
    """`client`가 앱에 꽂는 것과 같은 인스턴스입니다. 테스트가 받은 전사를 들여다봅니다."""
    return StubAnalyzer()


@pytest.fixture
def client(
    callbacks: list[httpx.Request], analyzer: StubAnalyzer, migrated: str, valkey_url: str
) -> TestClient:
    """멱등성 캐시가 DB를 치므로 e2e도 실물 Postgres가 필요합니다."""

    def handler(request: httpx.Request) -> httpx.Response:
        callbacks.append(request)
        return httpx.Response(204)

    return TestClient(
        test_app(
            migrated,
            valkey_url=valkey_url,
            # 분석기가 대역이라 모델까지 가지 않습니다. 나머지는 전부 실물입니다.
            model=GenericFakeChatModel(messages=iter([AIMessage(content="안 부릅니다")])),
            analyzer=analyzer,
            callback=httpx.MockTransport(handler),
        )
    )


def test_전사를_보내면_202가_즉시_돌아온다(client: TestClient) -> None:
    with client:
        response = client.post("/internal/v1/analyses", json=PAYLOAD)

    assert response.status_code == 202
    assert response.json() == {"analysisId": "0K9GVJT2C4Q1Z", "status": "ACCEPTED"}


def test_잠시_뒤_결과가_callback으로_간다(
    client: TestClient, callbacks: list[httpx.Request]
) -> None:
    with client:
        client.post("/internal/v1/analyses", json=PAYLOAD)

    assert len(callbacks) == 1
    body = json.loads(callbacks[0].read())
    assert body["status"] == "SUCCEEDED"
    assert [section["kind"] for section in body["sections"]] == [
        "OVERVIEW",
        "ACTION_ITEM",
        "DECISION",
    ]
    assert body["sections"][1]["items"][0]["content"] == "민수: 배포 스크립트 수정"


def test_callback에_내부_토큰이_실린다(client: TestClient, callbacks: list[httpx.Request]) -> None:
    """**여기가 배선 검증입니다.** notifier가 token을 받아도 di가 안 넘기면 헤더가 빈 값입니다 —
    둘 다 str이라 mypy가 못 잡습니다. 실제 앱 경로로 callback을 받아 값이 실렸는지 봅니다.
    헤더가 없으면 server가 401을 주고 분석 결과가 저장되지 않습니다 (APP-122).
    """
    with client:
        client.post("/internal/v1/analyses", json=PAYLOAD)

    assert callbacks[0].headers["X-Internal-Token"] == TOKEN


def test_계약에_없는_필드는_400이다(client: TestClient) -> None:
    """FastAPI 기본은 422지만 계약이 400 + {code, message}로 정했습니다."""
    with client:
        response = client.post("/internal/v1/analyses", json={**PAYLOAD, "extra": 1})

    assert response.status_code == 400
    body = response.json()
    assert body["code"] == "INVALID_REQUEST"
    assert "extra" in body["message"]


def test_전사가_비어_있으면_400이다(client: TestClient) -> None:
    """빈 전사를 LLM까지 보내면 요약할 게 없다는 답만 돌아옵니다."""
    with client:
        response = client.post("/internal/v1/analyses", json={**PAYLOAD, "segments": []})

    assert response.status_code == 400


def test_공백뿐인_세그먼트만_있으면_400이다(client: TestClient) -> None:
    """**쓸 수 있는 행이 하나도 없어서** 400입니다 (APP-195).

    공백 행이 섞여 있기만 하면 그 행만 버리고 진행합니다. 여기는 그 행이 전부인 경우라
    분석할 게 남지 않습니다.
    """
    payload = {
        **PAYLOAD,
        "segments": [{"segmentId": "01JSEG0000001", "text": "   ", "startMs": 0, "endMs": 100}],
    }
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400


def test_끝이_시작보다_앞인_행만_있으면_400이다(client: TestClient) -> None:
    """각각 0 이상인지만 봐서는 못 잡습니다. 이것도 쓸 수 있는 행이 안 남는 경우입니다."""
    payload = {
        **PAYLOAD,
        "segments": [{"segmentId": "01JSEG0000002", "text": "안녕", "startMs": 500, "endMs": 100}],
    }
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


def test_쓸_수_없는_행이_섞여_있으면_그_행만_빼고_202다(
    client: TestClient, analyzer: "StubAnalyzer"
) -> None:
    """**APP-195의 본체입니다.** STT는 공백 행과 시각이 뒤집힌 행을 흔히 냅니다.

    그걸 요청 거절로 다루면 server가 400을 삼키고 워치독이 같은 payload로 재시도해서,
    유저는 회의 요약을 영영 못 받습니다. 400 대신 그 행만 버리고 분석을 진행합니다.
    """
    payload = {
        **PAYLOAD,
        "segments": [
            {
                "segmentId": "01JSEG0000003",
                "text": "배포 스크립트 고치자",
                "startMs": 0,
                "endMs": 1200,
            },
            {"segmentId": "01JSEG0000004", "text": "   ", "startMs": 1200, "endMs": 1300},
            {"segmentId": "01JSEG0000005", "text": "뒤집힘", "startMs": 5000, "endMs": 4900},
            {
                "segmentId": "01JSEG0000006",
                "text": "다음 스프린트에 넣자",
                "startMs": 2000,
                "endMs": 2500,
            },
        ],
    }
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 202
    assert [s.text for s in analyzer.segments] == ["배포 스크립트 고치자", "다음 스프린트에 넣자"]


def test_callbackUrl의_중복_슬래시는_정규화해서_보낸다(
    client: TestClient, callbacks: list[httpx.Request]
) -> None:
    """`callbackBaseUrl` 끝에 슬래시가 붙은 설정 하나로 회의 분석이 죽지 않게 합니다.

    상대가 `//internal/...`을 정규화해 준다는 보장이 없어서, 접수 때 정리해 두고
    notifier가 깨끗한 URL로 POST하게 합니다.
    """
    payload = {
        **PAYLOAD,
        "callbackUrl": "http://server//internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
    }
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 202
    assert str(callbacks[0].url) == "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z"


def test_필수_필드가_없으면_400이다(client: TestClient) -> None:
    payload = {k: v for k, v in PAYLOAD.items() if k != "segments"}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400
    assert response.json()["message"], "어느 필드가 왜 틀렸는지 없으면 원인을 못 찾는다"


def test_analysisId가_컬럼보다_길면_400이다(client: TestClient) -> None:
    """여기서 안 막으면 202를 주고 LLM을 돌린 뒤 저장에서 터집니다.

    그 예외는 소비자가 로그로만 남기므로 server는 callback을 영영 못 받습니다.
    """
    payload = {**PAYLOAD, "analysisId": "X" * 33}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400


@pytest.mark.parametrize("url", ["/internal/v1/callbacks/analyses/01J", "ftp://server/cb", ""])
def test_callbackUrl이_http_절대주소가_아니면_400이다(url: str, client: TestClient) -> None:
    """분석을 다 끝낸 뒤 발송에서 터지면 server는 성공도 실패도 못 받습니다."""
    payload = {**PAYLOAD, "callbackUrl": url}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400


@pytest.mark.parametrize(
    "url",
    [
        "https://attacker.example/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
        # 신뢰 host의 접미사 — netloc 부분일치로 뚫리면 안 됩니다
        "http://server.evil.com/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
        "https://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",  # scheme만 다름
        # 포트 범위 밖 — 500이 아니라 400이어야 합니다
        "http://server:99999/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
        # 포트가 숫자가 아님
        "http://server:abc/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
    ],
)
def test_callbackUrl이_heymoa_server_origin이_아니면_400이다(url: str, client: TestClient) -> None:
    """**결과 본문 오배송을 원천 차단합니다.** callbackUrl은 요청이 주는 값이라, 신뢰 origin이
    아니면 회의 요약이 임의 서버로 발송됩니다. 202 전에 막아 분석 비용도 안 쓰게 합니다.

    경로는 전부 계약대로 둡니다. 경로가 틀리면 origin 검사에 닿기 전에 경로 검사가 먼저
    400을 내서, origin 게이트가 회귀해도 이 테스트가 계속 통과합니다.

    fixture의 `heymoa_server_base_url`은 `http://server`입니다.
    """
    payload = {**PAYLOAD, "callbackUrl": url}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


@pytest.mark.parametrize(
    "url",
    [
        "http://server/not-found",  # 경로 오타
        "http://server/internal/v1/callbacks/analyses/OTHER",  # analysisId 불일치
        "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z?x=1",  # query 부착
        "http://server/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z/",  # trailing slash
    ],
)
def test_callbackUrl_경로가_계약과_다르면_400이다(url: str, client: TestClient) -> None:
    """origin은 맞아도 경로가 틀리면 notifier가 404를 받아 성공·실패 callback이 모두 유실됩니다.

    202 전에 막아 분석 비용도 안 쓰게 합니다.
    """
    payload = {**PAYLOAD, "callbackUrl": url}
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_REQUEST"


def test_callbackUrl이_계약_경로와_일치하면_202다(client: TestClient) -> None:
    """origin 표기(포트 생략/명시)만 달라도 계약 경로와 analysisId가 일치하면 통과합니다."""
    payload = {
        **PAYLOAD,
        "callbackUrl": "http://server:80/internal/v1/callbacks/analyses/0K9GVJT2C4Q1Z",
    }
    with client:
        response = client.post("/internal/v1/analyses", json=payload)

    assert response.status_code == 202


def test_openapi에_422가_없다(client: TestClient) -> None:
    """FastAPI가 자동으로 넣지만 실제로는 400만 나갑니다. 문서가 거짓말을 하면 안 됩니다."""
    schema = client.app.openapi()  # type: ignore[attr-defined]

    responses = schema["paths"]["/internal/v1/analyses"]["post"]["responses"]
    assert sorted(responses) == ["202", "400"]
