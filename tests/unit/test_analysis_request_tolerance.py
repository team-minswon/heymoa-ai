"""쓸 수 없는 전사 행 하나가 회의 전체 분석을 죽이면 안 됩니다 (APP-195).

heymoa-server는 STT가 낸 행을 그대로 보냅니다. 공백 행이나 시각이 뒤집힌 행이 섞이는 건
비정상이 아니라 흔한 일입니다. 그걸 요청 거절로 다루면 server가 400을 삼키고 워치독이
같은 payload로 10분간 재시도해서, 유저는 끝내 결과를 못 받습니다.
"""

import pytest
from pydantic import ValidationError

from heymoa_ai.presentation.schemas.analyses import CreateAnalysisRequest, TranscriptSegmentIn

ANALYSIS_ID = "01JABCDEFGHIJ"
GOOD = {"text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200}


def _payload(segments: list[dict[str, object]], base: str = "http://server") -> dict[str, object]:
    """heymoa-server의 `CreateAnalysisApiRequest`가 보내는 모양 그대로입니다."""
    return {
        "analysisId": ANALYSIS_ID,
        "noteId": "01JNOTE000001",
        "callbackUrl": f"{base}/internal/v1/callbacks/analyses/{ANALYSIS_ID}",
        "segments": segments,
    }


@pytest.mark.parametrize(
    ("reason", "bad"),
    [
        ("공백만 있는 행", {"text": "   ", "startMs": 1200, "endMs": 1300}),
        ("빈 문자열 행", {"text": "", "startMs": 1200, "endMs": 1300}),
        ("끝이 시작보다 앞인 행", {"text": "어", "startMs": 5000, "endMs": 4900}),
        ("음수 offset 행", {"text": "그", "startMs": -1, "endMs": 100}),
    ],
)
def test_쓸_수_없는_행은_버리고_나머지로_분석한다(reason: str, bad: dict[str, object]) -> None:
    request = CreateAnalysisRequest.model_validate(_payload([GOOD, bad]))

    assert [s.text for s in request.to_job().segments] == [GOOD["text"]], reason


def test_폐기한_행을_사유별로_센다() -> None:
    """라우트가 로그에 남깁니다. 조용히 버리면 전사가 왜 짧아졌는지 아무도 모릅니다."""
    request = CreateAnalysisRequest.model_validate(
        _payload(
            [
                GOOD,
                {"text": " ", "startMs": 10, "endMs": 20},
                {"text": "", "startMs": 30, "endMs": 40},
                {"text": "뒤집힘", "startMs": 90, "endMs": 80},
            ]
        )
    )

    assert sum(request.dropped().values()) == 3
    assert len(request.dropped()) == 2, "공백 둘은 같은 사유로 묶입니다"


def test_쓸_수_있는_행이_하나도_없으면_거절한다() -> None:
    """행은 왔는데 전부 못 쓰는 경우입니다. 분석할 게 없으니 LLM을 돌리지 않습니다."""
    with pytest.raises(ValidationError) as caught:
        CreateAnalysisRequest.model_validate(_payload([{"text": "  ", "startMs": 0, "endMs": 1}]))

    assert "쓸 수 있는" in str(caught.value)


def test_행이_아예_없는_것과_전부_못_쓰는_것을_구분한다() -> None:
    """server가 로그만 보고 무엇을 고쳐야 하는지 알 수 있어야 합니다."""
    with pytest.raises(ValidationError) as empty:
        CreateAnalysisRequest.model_validate(_payload([]))

    assert "쓸 수 있는" not in str(empty.value)


def test_타입이_틀린_행은_그대로_거절한다() -> None:
    """계약 위반이지 '내용이 빈 행'이 아닙니다. 완화 대상은 의미 판정뿐입니다."""
    with pytest.raises(ValidationError):
        CreateAnalysisRequest.model_validate(
            _payload([GOOD, {"text": "정상", "startMs": "영", "endMs": 10}])
        )


def test_callback_경로의_중복_슬래시를_정규화한다() -> None:
    """`callbackBaseUrl` 끝에 슬래시가 붙은 설정 하나로 분석 전체가 죽지 않게 합니다."""
    request = CreateAnalysisRequest.model_validate(_payload([GOOD], base="http://server/"))

    assert request.callbackUrl == f"http://server/internal/v1/callbacks/analyses/{ANALYSIS_ID}"


def test_발행_스키마는_계약의_minimum을_유지한다() -> None:
    """**검증을 풀었다고 문서까지 풀면 안 됩니다.**

    계약은 `startMs`·`endMs`가 `minimum: 0`입니다. server가 무엇을 보내야 하는지는
    안 바뀌었으니 우리 OpenAPI도 그대로 내야 합니다. 런타임이 음수 행을 받아 버리는 것과
    별개입니다 — 그건 계약을 어긴 요청을 살려주는 관용이지 계약 완화가 아닙니다.

    파리티 테스트는 경로·operationId·응답만 봐서 필드 제약 유실을 못 잡습니다.
    """
    schema = TranscriptSegmentIn.model_json_schema()["properties"]

    assert schema["startMs"]["minimum"] == 0
    assert schema["endMs"]["minimum"] == 0


def test_경로가_계약과_다르면_여전히_거절한다() -> None:
    """정규화는 표기 차이만 흡수합니다. 다른 경로로 결과가 나가면 안 됩니다."""
    with pytest.raises(ValidationError):
        CreateAnalysisRequest.model_validate(_payload([GOOD], base="http://server/api"))
