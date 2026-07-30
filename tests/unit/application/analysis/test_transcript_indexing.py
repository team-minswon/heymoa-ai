"""색인 서비스. 조각으로 나누는 규칙은 도메인이 갖고, 여기서 보는 것은 배선입니다."""

from collections.abc import Sequence

from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from heymoa.domain.entities.transcript import Transcript, TranscriptSegment
from heymoa.domain.value_objects.transcript_chunk import TranscriptChunk

MAX_CHUNK_SIZE = 30
NOTE_ID = "n-1"


class _Search:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[TranscriptChunk, ...]]] = []

    async def reindex(self, note_id: str, chunks: Sequence[TranscriptChunk]) -> None:
        self.calls.append((note_id, tuple(chunks)))

    async def find_similar(self, scope: object, query: str, limit: int) -> list[object]:
        return []


class _Measure:
    """글자 수로 셉니다. 실제 토큰 계산은 `TiktokenMeasure`가 갖습니다."""

    def size_of(self, text: str) -> int:
        return len(text)


def _service(search: _Search) -> TranscriptIndexingService:
    return TranscriptIndexingService(search, _Measure(), MAX_CHUNK_SIZE)  # type: ignore[arg-type]


def _transcript(*texts: str) -> Transcript:
    return Transcript(
        segments=tuple(
            TranscriptSegment(text=text, start_ms=i * 1000, end_ms=i * 1000 + 900)
            for i, text in enumerate(texts)
        )
    )


async def test_색인한_조각_수를_돌려준다() -> None:
    assert await _service(_Search())(NOTE_ID, _transcript("짧은 말")) == 1


async def test_받은_한도로_조각을_나눈다() -> None:
    """설정이 여기까지 닿는지 봅니다. 안 닿으면 임베딩 한계를 넘긴 조각이 나갑니다."""
    search = _Search()

    await _service(search)(NOTE_ID, _transcript("가" * 25, "나" * 25, "다" * 25))

    assert len(search.calls[0][1]) == 3


async def test_전사가_비어도_부른다() -> None:
    """**다시 분석해서 짧아졌으면 옛 조각이 남으면 안 됩니다.** 안 부르면 지난 결과가 검색에 남습니다."""
    search = _Search()

    await _service(search)(NOTE_ID, _transcript())

    assert search.calls == [(NOTE_ID, ())]


async def test_받은_note_id로_색인한다() -> None:
    search = _Search()

    await _service(search)(NOTE_ID, _transcript("말"))

    assert search.calls[0][0] == NOTE_ID
