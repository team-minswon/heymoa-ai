"""요청 wire 포맷이 job으로 넘어갈 때."""

from heymoa_ai.presentation.schemas.analyses import CreateAnalysisRequest, TranscriptSegmentIn


def test_세그먼트는_시간순으로_정렬해서_넘긴다() -> None:
    """뒤섞인 채로 넘기면 LLM이 순서가 어긋난 대화를 읽습니다."""
    request = CreateAnalysisRequest(
        analysisId="01JABCDEFGHIJ",
        noteId="01JNOTE000001",
        callbackUrl="http://server/internal/v1/callbacks/analyses/01JABCDEFGHIJ",
        segments=[
            TranscriptSegmentIn(text="그럼 그렇게 하자", startMs=2000, endMs=2500),
            TranscriptSegmentIn(text="배포 스크립트 고치자", startMs=0, endMs=1200),
        ],
    )

    assert [s.start_ms for s in request.to_job().segments] == [0, 2000]
