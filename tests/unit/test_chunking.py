"""전사 청킹.

**세그먼트 하나는 한 문장입니다.** 그대로 임베딩하면 벡터가 문장 단위라 검색이 안 됩니다.
여기서 지키는 건 셋입니다 — 크기가 넘지 않는가, 시각을 잃지 않는가, 내용을 잃지 않는가.
"""

import tiktoken

from heymoa_ai.domain.entities.analysis import TranscriptSegment
from heymoa_ai.infrastructure.analysis.chunking import MAX_TOKENS, chunk_segments, count_tokens


def _segment(text: str, start_ms: int) -> TranscriptSegment:
    return TranscriptSegment(text=text, start_ms=start_ms, end_ms=start_ms + 1000)


def test_짧은_전사는_청크_하나다() -> None:
    chunks = chunk_segments(
        (_segment("배포 스크립트를 고칩시다", 0), _segment("네 제가 하겠습니다", 3000))
    )

    assert len(chunks) == 1
    assert "배포 스크립트를 고칩시다" in chunks[0].text
    assert "네 제가 하겠습니다" in chunks[0].text


def test_청크의_시각은_첫_세그먼트의_것이다() -> None:
    """검색 결과에서 "언제 나온 얘기인가"를 답하는 값입니다. 마지막 것을 쓰면 뒤로 밀립니다."""
    chunks = chunk_segments((_segment("첫 발화", 1500), _segment("둘째 발화", 9000)))

    assert chunks[0].start_ms == 1500


def test_500토큰을_넘으면_쪼갠다() -> None:
    # 한글은 1자 ≈ 1.2토큰이라 100자면 세그먼트 하나가 약 120토큰입니다.
    segments = tuple(_segment("가나다라마바사아자차" * 10, i * 1000) for i in range(12))

    chunks = chunk_segments(segments)

    assert len(chunks) > 1
    assert all(count_tokens(c.text) <= MAX_TOKENS for c in chunks)


def test_청크_번호가_0부터_이어진다() -> None:
    """`UNIQUE (note_id, chunk_index)`가 이 값에 걸립니다. 비면 재적재가 조용히 중복됩니다."""
    segments = tuple(_segment("가나다라마바사아자차" * 10, i * 1000) for i in range(12))

    chunks = chunk_segments(segments)

    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_500토큰을_혼자_넘는_세그먼트는_안_자른다() -> None:
    """자르면 문장이 반토막 납니다. 임베딩 한계(8191)에는 한참 못 미쳐서 그대로 넣습니다."""
    huge = _segment("가" * 2000, 0)

    chunks = chunk_segments((huge,))

    assert len(chunks) == 1
    assert count_tokens(chunks[0].text) > MAX_TOKENS


def test_아무것도_없으면_청크도_없다() -> None:
    assert chunk_segments(()) == ()


def test_어떤_발화도_잃지_않는다() -> None:
    """청킹이 조용히 문장을 버리면 검색에서 영영 안 잡힙니다."""
    segments = tuple(_segment(f"발화{i}번입니다 " + "가나다라마" * 20, i * 1000) for i in range(20))

    joined = " ".join(c.text for c in chunk_segments(segments))

    assert all(f"발화{i}번입니다" in joined for i in range(20))


def test_토큰_계산이_실제_인코딩과_같다() -> None:
    """근사치가 아니라 실제 인코더를 씁니다. 어긋나면 청크가 모델 한계를 넘습니다."""
    text = "배포 스크립트를 반드시 고쳐야 합니다"
    encoder = tiktoken.encoding_for_model("text-embedding-3-small")

    assert count_tokens(text) == len(encoder.encode(text))
