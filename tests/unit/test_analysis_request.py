"""요청 wire 포맷이 job으로 넘어갈 때."""

from heymoa_ai.presentation.schemas.analyses import CreateAnalysisRequest, TranscriptSegmentIn


def test_세그먼트는_시간순으로_모델에게_간다() -> None:
    """뒤섞인 채로 넘기면 LLM이 순서가 어긋난 대화를 읽습니다.

    **세우는 것은 `Transcript`입니다** — 큐 payload가 아니라 모델이 읽는 값에서 봅니다.
    정렬을 `to_job`에 두면 `Transcript`를 만드는 다른 경로가 그것을 빠뜨립니다.
    """
    request = CreateAnalysisRequest(
        analysisId="01JABCDEFGHIJ",
        noteId="01JNOTE000001",
        callbackUrl="http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ",
        segments=[
            TranscriptSegmentIn(text="그럼 그렇게 하자", startMs=2000, endMs=2500),
            TranscriptSegmentIn(text="배포 스크립트 고치자", startMs=0, endMs=1200),
        ],
    )

    assert [s.start_ms for s in request.to_job().to_transcript().segments] == [0, 2000]
