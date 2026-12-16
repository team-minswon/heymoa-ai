"""전사 규칙. **`domain`만 읽고 답할 수 있어야 하는 것들입니다.**

이 파일이 wire 스키마도 그래프도 tiktoken도 import하지 않는 것이 요점입니다.
규칙이 정말 안쪽에 있으면 프레임워크 없이 검증됩니다.
"""

import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.entities.transcript import Transcript, TranscriptSegmentVo
from heymoa.domain.value_objects.transcript.discard_reason import DiscardReason
from heymoa.domain.value_objects.transcript.speaker_state import SpeakerState
from heymoa.domain.value_objects.transcript.unit import TranscriptUnitVo


def _segment(text: str = "있음", start_ms: int = 0, end_ms: int = 1000) -> TranscriptSegmentVo:
    return TranscriptSegmentVo(
        segment_id=parse_tsid("01JSEG0000001"), text=text, start_ms=start_ms, end_ms=end_ms
    )


def test_쓸_수_있는_행은_사유가_없다() -> None:
    assert _segment("배포 스크립트 고치자", 0, 1200).discard_reason is None


@pytest.mark.parametrize(
    ("text", "start_ms", "end_ms", "reason"),
    [
        ("   ", 0, 100, DiscardReason.BLANK_TEXT),
        ("", 0, 100, DiscardReason.BLANK_TEXT),
        ("있음", -1, 100, DiscardReason.NEGATIVE_OFFSET),
        ("있음", 0, -1, DiscardReason.NEGATIVE_OFFSET),
        ("있음", 500, 100, DiscardReason.REVERSED_SPAN),
    ],
)
def test_못_쓰는_행은_사유를_돌려준다(
    text: str, start_ms: int, end_ms: int, reason: DiscardReason
) -> None:
    assert _segment(text, start_ms, end_ms).discard_reason == reason


def test_사유_값은_로그_집계_키다() -> None:
    """**값이 바뀌면 CloudWatch 집계가 끊깁니다.** 라우트가 `reason.value`를 로그에 씁니다.

    한글 문구였다가 APP-298에서 영어로 바뀌었습니다. 로그 파이프라인이 ASCII만 확실히
    다루고 grep도 되기 때문입니다. 되돌리려면 대시보드 쿼리를 같이 고쳐야 합니다.
    """
    assert tuple(DiscardReason) == (
        DiscardReason.BLANK_TEXT,
        DiscardReason.NEGATIVE_OFFSET,
        DiscardReason.REVERSED_SPAN,
    )
    assert [r.value for r in DiscardReason] == ["blank_text", "negative_offset", "reversed_span"]


def test_전사는_만들어질_때_시작_시각_순으로_선다() -> None:
    """**어떻게 만들어도 그렇습니다.** 정렬이 호출부에 있으면 새 경로가 그것을 빠뜨립니다."""
    transcript = Transcript(
        segments=(
            _segment(start_ms=300, end_ms=400),
            _segment(),
            _segment(start_ms=100, end_ms=200),
        )
    )

    assert [s.start_ms for s in transcript.segments] == [0, 100, 300]


def test_시작이_같으면_끝이_이른_것이_앞이다() -> None:
    transcript = Transcript(segments=(_segment(end_ms=500), _segment(end_ms=100)))

    assert [s.end_ms for s in transcript.segments] == [100, 500]


MAX = 30
"""글자 수로 셉니다. 실제 토큰 계산은 `TiktokenMeasure`가 갖고 그쪽에서 따로 봅니다."""


def _chunks(*texts: str, max_size: int = MAX) -> tuple[TranscriptUnitVo, ...]:
    segments = tuple(_segment(text, i * 1000, i * 1000 + 900) for i, text in enumerate(texts))
    return Transcript(segments=segments).chunks(max_size=max_size, measure=len)


def test_한도_안에_들면_조각_하나다() -> None:
    """발화 하나는 문장 하나라 그대로 임베딩하면 벡터가 문장 단위가 됩니다."""
    assert len(_chunks("배포 스크립트를 고칩시다", "네 하겠습니다")) == 1


def test_조각의_시각은_첫_발화의_것이다() -> None:
    """검색 결과에서 "언제 나온 얘기인가"를 답하는 값입니다. 마지막 것을 쓰면 뒤로 밀립니다."""
    segments = (_segment("첫 발화", 1500, 2000), _segment("둘째 발화", 9000, 9500))

    chunks = Transcript(segments=segments).chunks(max_size=MAX, measure=len)

    assert chunks[0].start_ms == 1500


LONG = ["가나다라마바사아자차" * 2 for _ in range(4)]
"""발화마다 20자입니다. 한도가 30이라 둘씩 못 들어갑니다."""


def test_한도를_넘으면_쪼갠다() -> None:
    assert len(_chunks(*LONG)) > 1


def test_조각이_한도를_넘지_않는다() -> None:
    assert all(len(c.text) <= MAX for c in _chunks(*LONG))


def test_조각이_자기를_이루는_발화를_들고_있다() -> None:
    assert [s.text for s in _chunks("가", "나")[0].segments] == ["가", "나"]


def test_혼자_한도를_넘는_발화는_안_자른다() -> None:
    """자르면 문장이 반토막 납니다. 임베딩 한계(8191)에는 한참 못 미쳐서 그대로 넣습니다."""
    assert len(_chunks("가" * 200)) == 1


def test_아무것도_없으면_조각도_없다() -> None:
    assert Transcript(segments=()).chunks(max_size=MAX, measure=len) == ()


def test_어떤_발화도_잃지_않는다() -> None:
    """조각으로 나누다 문장을 조용히 버리면 검색에서 영영 안 잡힙니다."""
    texts = [f"발화{i}번입니다 " + "가나다라마" * 4 for i in range(20)]

    joined = " ".join(c.text for c in _chunks(*texts))

    assert all(f"발화{i}번입니다" in joined for i in range(20))


def test_잇는_빈칸도_한도에_센다() -> None:
    """발화 크기만 더하면 사이의 빈칸이 빠져서 한도를 넘긴 조각이 나옵니다."""
    chunks = _chunks("가" * 10, "나" * 10, "다" * 10)

    assert all(len(c.text) <= MAX for c in chunks)


def test_화자_상태의_기본은_NONE이다() -> None:
    """화자 분리 전의 heymoa-server는 이 값을 안 보냅니다. 기본이 다르면 **화자를 모르는
    전사에 담당자를 뽑으라고 시키게** 됩니다."""
    assert Transcript(segments=()).speaker_state is SpeakerState.NONE
