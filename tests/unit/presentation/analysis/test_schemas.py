"""분석 요청 wire 모델. 계약과 만나는 자리이고, 거절과 관용의 경계가 여기입니다.

**쓸 수 없는 전사 행 하나가 회의 전체 분석을 죽이면 안 됩니다.** heymoa-server는 STT가
낸 행을 그대로 보냅니다. 공백 행이나 시각이 뒤집힌 행이 섞이는 건 비정상이 아니라 흔한
일입니다. 그걸 요청 거절로 다루면 server가 400을 삼키고 워치독이 같은 payload로 10분간
재시도해서, 유저는 끝내 결과를 못 받습니다.
"""

import pytest
from pydantic import ValidationError

from heymoa.application.policies.callback import CallbackTarget
from heymoa.domain.value_objects.speaker_state import SpeakerState
from heymoa.presentation.schemas.analysis import CreateAnalysisRequest, TranscriptSegmentIn

ANALYSIS_ID = "0K9GVJT2C4Q1Z"
NOTE_ID = "01JNOTE000001"
GOOD = {"segmentId": "01JSEG0000000", "text": "배포 스크립트 고치자", "startMs": 0, "endMs": 1200}

TOKEN = "not-a-secret"  # noqa: S105 — 테스트용 자리표시자입니다
TARGET = CallbackTarget(url="http://server/cb", token=TOKEN)

# 시크릿이 아니라 "로그에 나오면 안 되는 표식"입니다. S105가 이름만 보고 잡습니다.
LEAK = "s3cr3t-do-not-log"  # noqa: S105


def _payload(segments: list[dict[str, object]], base: str = "http://server") -> dict[str, object]:
    """heymoa-server의 `CreateAnalysisApiRequest`가 보내는 모양 그대로입니다."""
    return {
        "analysisId": ANALYSIS_ID,
        "noteId": NOTE_ID,
        "callbackUrl": f"{base}/internal/v1/callbacks/analyses/{ANALYSIS_ID}",
        "segments": segments,
    }


def _request(
    segments: list[dict[str, object]], base: str = "http://server"
) -> CreateAnalysisRequest:
    return CreateAnalysisRequest.model_validate(_payload(segments, base))


def test_행을_시간순으로_모델에게_넘긴다() -> None:
    """뒤섞인 채로 넘기면 LLM이 순서가 어긋난 대화를 읽습니다.

    **세우는 것은 `Transcript`입니다** — 정렬을 여기 두면 다른 경로가 그것을 빠뜨립니다.
    """
    request = _request(
        [
            {
                "segmentId": "01JSEG0000001",
                "text": "그럼 그렇게 하자",
                "startMs": 2000,
                "endMs": 2500,
            },
            {
                "segmentId": "01JSEG0000002",
                "text": "배포 스크립트 고치자",
                "startMs": 0,
                "endMs": 1200,
            },
        ]
    )

    assert [s.start_ms for s in request.to_job(TARGET).transcript.segments] == [0, 2000]


@pytest.mark.parametrize(
    ("reason", "bad"),
    [
        (
            "공백만 있는 행",
            {"segmentId": "01JSEG0000003", "text": "   ", "startMs": 1200, "endMs": 1300},
        ),
        (
            "빈 문자열 행",
            {"segmentId": "01JSEG0000004", "text": "", "startMs": 1200, "endMs": 1300},
        ),
        (
            "끝이 시작보다 앞인 행",
            {"segmentId": "01JSEG0000005", "text": "어", "startMs": 5000, "endMs": 4900},
        ),
        (
            "음수 offset 행",
            {"segmentId": "01JSEG0000006", "text": "그", "startMs": -1, "endMs": 100},
        ),
    ],
)
def test_쓸_수_없는_행은_버리고_나머지로_분석한다(reason: str, bad: dict[str, object]) -> None:
    job = _request([GOOD, bad]).to_job(TARGET)

    assert [s.text for s in job.transcript.segments] == [GOOD["text"]], reason


def test_폐기한_행을_사유별로_센다() -> None:
    """라우트가 로그에 남깁니다. 조용히 버리면 전사가 왜 짧아졌는지 아무도 모릅니다."""
    request = _request(
        [
            GOOD,
            {"segmentId": "01JSEG0000007", "text": " ", "startMs": 10, "endMs": 20},
            {"segmentId": "01JSEG0000008", "text": "", "startMs": 30, "endMs": 40},
            {"segmentId": "01JSEG0000009", "text": "뒤집힘", "startMs": 90, "endMs": 80},
        ]
    )

    assert sum(request.discarded().values()) == 3


def test_같은_사유는_한_칸에_묶인다() -> None:
    request = _request(
        [
            GOOD,
            {"segmentId": "01JSEG0000010", "text": " ", "startMs": 10, "endMs": 20},
            {"segmentId": "01JSEG0000011", "text": "", "startMs": 30, "endMs": 40},
            {"segmentId": "01JSEG0000012", "text": "뒤집힘", "startMs": 90, "endMs": 80},
        ]
    )

    assert len(request.discarded()) == 2


def test_쓸_수_있는_행이_하나도_없으면_거절한다() -> None:
    """행은 왔는데 전부 못 쓰는 경우입니다. 분석할 게 없으니 LLM을 돌리지 않습니다."""
    with pytest.raises(ValidationError, match="쓸 수 있는"):
        _request([{"segmentId": "01JSEG0000013", "text": "  ", "startMs": 0, "endMs": 1}])


def test_행이_아예_없는_것과_전부_못_쓰는_것을_구분한다() -> None:
    """server가 로그만 보고 무엇을 고쳐야 하는지 알 수 있어야 합니다."""
    with pytest.raises(ValidationError) as empty:
        _request([])

    assert "쓸 수 있는" not in str(empty.value)


def test_타입이_틀린_행은_그대로_거절한다() -> None:
    """계약 위반이지 '내용이 빈 행'이 아닙니다. 완화 대상은 의미 판정뿐입니다."""
    with pytest.raises(ValidationError):
        _request(
            [GOOD, {"segmentId": "01JSEG0000014", "text": "정상", "startMs": "영", "endMs": 10}]
        )


def test_callback_경로의_중복_슬래시를_정규화한다() -> None:
    """`callbackBaseUrl` 끝에 슬래시가 붙은 설정 하나로 분석 전체가 죽지 않게 합니다."""
    request = _request([GOOD], base="http://server/")

    assert str(request.callback_url).endswith(f"/internal/v1/callbacks/analyses/{ANALYSIS_ID}")


def test_경로가_계약과_다르면_거절한다() -> None:
    """정규화는 표기 차이만 흡수합니다. 다른 경로로 결과가 나가면 안 됩니다."""
    with pytest.raises(ValidationError):
        _request([GOOD], base="http://server/api")


def test_발행_스키마는_계약의_minimum을_유지한다() -> None:
    """**검증을 풀었다고 문서까지 풀면 안 됩니다.**

    계약은 `startMs`·`endMs`가 `minimum: 0`입니다. server가 무엇을 보내야 하는지는
    안 바뀌었으니 우리 OpenAPI도 그대로 내야 합니다. 런타임이 음수 행을 받아 버리는 것과
    별개입니다 — 그건 계약을 어긴 요청을 살려주는 관용이지 계약 완화가 아닙니다.
    """
    schema = TranscriptSegmentIn.model_json_schema()["properties"]

    assert (schema["startMs"]["minimum"], schema["endMs"]["minimum"]) == (0, 0)


def _rejection_message(**overrides: object) -> str:
    with pytest.raises(ValidationError) as caught:
        CreateAnalysisRequest.model_validate({**_payload([GOOD]), **overrides})
    return "; ".join(error["msg"] for error in caught.value.errors())


def test_query에_실린_값이_거절_문구에_안_남는다() -> None:
    """**여기가 가장 위험한 자리입니다.** query가 있다는 것이 곧 거절 사유입니다.

    이 문구는 400 본문이자 경고 로그로 나갑니다. 로그는 30일 남고, 한 번 새면 회수할
    방법이 없습니다.
    """
    url = f"http://server/internal/v1/callbacks/analyses/{ANALYSIS_ID}?token={LEAK}"

    assert LEAK not in _rejection_message(callbackUrl=url)


def test_왜_걸렸는지는_문구에_남는다() -> None:
    """값을 지우느라 사유까지 지우면 server가 무엇을 고쳐야 할지 모릅니다."""
    url = f"http://server/internal/v1/callbacks/analyses/{ANALYSIS_ID}?token={LEAK}"

    assert "계약과 다르다" in _rejection_message(callbackUrl=url)


def test_절대주소가_아닐_때도_값이_안_남는다() -> None:
    assert LEAK not in _rejection_message(callbackUrl=f"not-a-url-{LEAK}")


def test_자격증명이_박힌_URL도_안_남는다() -> None:
    """`user:pass@host` 형태입니다. 스킴은 맞아서 경로 검증까지 갑니다."""
    assert LEAK not in _rejection_message(callbackUrl=f"http://user:{LEAK}@server/wrong/path")


def test_speakerState가_없으면_NONE으로_읽는다() -> None:
    """**옛 heymoa-server는 이 필드를 안 보냅니다.** 필수로 두면 이 변경을 먼저 배포하는
    순간 그쪽 요청이 전부 400이 되고, server는 400을 **재시도 없이 확정 실패**로 봅니다 —
    그 사이 끝난 회의의 요약이 전부 그 자리에서 죽습니다.
    """
    job = _request([GOOD]).to_job(TARGET)

    assert job.transcript.speaker_state is SpeakerState.NONE


def test_speaker_키가_없으면_화자_없이_읽는다() -> None:
    """**heymoa-server가 화자를 모르면 키를 아예 뺍니다** (APP-502).

    `null`을 보내던 판과 키를 빼는 판이 둘 다 돌 수 있어야 배포 순서가 안 걸립니다.
    """
    job = _request([GOOD]).to_job(TARGET)

    assert job.transcript.segments[0].speaker is None


def test_speaker가_null이어도_화자_없이_읽는다() -> None:
    """APP-502 전의 판입니다. `"speaker": null`을 그대로 보냅니다."""
    job = _request([GOOD | {"speaker": None}]).to_job(TARGET)

    assert job.transcript.segments[0].speaker is None


def test_speakerState를_전사까지_넘긴다() -> None:
    payload = _payload([GOOD]) | {"speakerState": "NAMED"}

    job = CreateAnalysisRequest.model_validate(payload).to_job(TARGET)

    assert job.transcript.speaker_state is SpeakerState.NAMED


def test_모르는_speakerState는_거절한다() -> None:
    """오타를 관용하면 조용히 NONE으로 떨어져 담당자가 통째로 비고, 아무도 못 알아챕니다."""
    with pytest.raises(ValidationError):
        CreateAnalysisRequest.model_validate(_payload([GOOD]) | {"speakerState": "WRONG"})
