"""분석 접수 엔드포인트. **접수와 실행을 가릅니다.**

여기서 기다리면 202가 분석이 끝날 때까지 안 나가고, server 워치독이 그동안 재요청합니다.
"""

import logging

import pytest
from httpx import ASGITransport, AsyncClient

from tests.doubles.app import SERVER_ORIGIN, Analyze, app_with

ANALYSIS_ID = "01JABCDEFGHIJ"
GOOD = {"text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200}


def _payload(base: str = SERVER_ORIGIN, segments: list[dict[str, object]] | None = None) -> dict:
    return {
        "analysisId": ANALYSIS_ID,
        "noteId": "01JNOTE000001",
        "callbackUrl": f"{base}/internal/v1/callbacks/analyses/{ANALYSIS_ID}",
        "segments": [GOOD] if segments is None else segments,
    }


async def _post(app: object, payload: dict) -> object:
    transport = ASGITransport(app=app)  # type: ignore[arg-type]
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/internal/v1/analyses", json=payload)


@pytest.fixture
def analyze() -> Analyze:
    return Analyze()


async def test_접수하면_202다(analyze: Analyze) -> None:
    response = await _post(app_with(analyze=analyze), _payload())

    assert response.status_code == 202  # type: ignore[attr-defined]


async def test_202가_받은_id를_그대로_돌려준다(analyze: Analyze) -> None:
    """server가 이 값으로 잡을 잇습니다. 새로 만들면 짝이 끊깁니다."""
    response = await _post(app_with(analyze=analyze), _payload())

    assert response.json() == {"analysisId": ANALYSIS_ID, "status": "ACCEPTED"}  # type: ignore[attr-defined]


async def test_응답을_보낸_뒤에_분석한다(analyze: Analyze) -> None:
    """**여기서 기다리면 202가 분석이 끝날 때까지 안 나갑니다.**"""
    await _post(app_with(analyze=analyze), _payload())

    assert [job.analysis_id for job in analyze.jobs] == [ANALYSIS_ID]


async def test_신뢰하지_않는_출처로는_안_보낸다(analyze: Analyze) -> None:
    """**회의 요약이 임의 서버로 발송됩니다.** 분석을 시작하기 전에 막습니다."""
    response = await _post(app_with(analyze=analyze), _payload(base="https://attacker.example"))

    assert response.status_code == 400  # type: ignore[attr-defined]


async def test_막힌_요청은_분석도_안_한다(analyze: Analyze) -> None:
    """400을 내고도 돌리면 결과를 못 보낼 분석에 돈을 씁니다."""
    await _post(app_with(analyze=analyze), _payload(base="https://attacker.example"))

    assert analyze.jobs == []


async def test_거절_본문이_계약의_모양이다(analyze: Analyze) -> None:
    """server가 `code`로 갈라 봅니다."""
    response = await _post(app_with(analyze=analyze), _payload(base="https://attacker.example"))

    assert set(response.json()) == {"code", "message"}  # type: ignore[attr-defined]


async def test_버린_행을_사유별로_로그에_남긴다(
    analyze: Analyze, caplog: pytest.LogCaptureFixture
) -> None:
    """**조용히 버리면 요약이 왜 짧은지 나중에 못 밝힙니다.**"""
    payload = _payload(segments=[GOOD, {"text": "  ", "startMs": 10, "endMs": 20}])

    with caplog.at_level(logging.INFO):
        await _post(app_with(analyze=analyze), payload)

    assert any("쓸 수 없는 전사 행" in record.getMessage() for record in caplog.records)


async def test_로그에_전사_본문을_안_남긴다(
    analyze: Analyze, caplog: pytest.LogCaptureFixture
) -> None:
    """**전사는 개인정보입니다.** 사유별 개수만 남깁니다."""
    with caplog.at_level(logging.INFO):
        await _post(app_with(analyze=analyze), _payload())

    assert not any(GOOD["text"] in record.getMessage() for record in caplog.records)
