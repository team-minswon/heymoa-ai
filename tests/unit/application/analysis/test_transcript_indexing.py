"""색인 서비스. 조각으로 나누는 규칙은 도메인이 갖고, 여기서 보는 것은 배선입니다."""

from heymoa.application.services.transcript_indexing import TranscriptIndexingService
from tests.doubles.ports import Measure, Search
from tests.factories.transcripts import EMPTY
from tests.factories.transcripts import transcript as _transcript

MAX_CHUNK_SIZE = 30
NOTE_ID = "n-1"


def _service(search: Search) -> TranscriptIndexingService:
    return TranscriptIndexingService(search, Measure(), MAX_CHUNK_SIZE)  # type: ignore[arg-type]


async def test_색인한_조각_수를_돌려준다() -> None:
    assert await _service(Search())(NOTE_ID, _transcript("짧은 말")) == 1


async def test_받은_한도로_조각을_나눈다() -> None:
    """설정이 여기까지 닿는지 봅니다. 안 닿으면 임베딩 한계를 넘긴 조각이 나갑니다."""
    search = Search()

    await _service(search)(NOTE_ID, _transcript("가" * 25, "나" * 25, "다" * 25))

    assert len(search.calls[0][1]) == 3


async def test_전사가_비어도_부른다() -> None:
    """**다시 분석해서 짧아졌으면 옛 조각이 남으면 안 됩니다.** 안 부르면 지난 결과가 검색에 남습니다."""
    search = Search()

    await _service(search)(NOTE_ID, EMPTY)

    assert search.calls == [(NOTE_ID, ())]


async def test_받은_note_id로_색인한다() -> None:
    search = Search()

    await _service(search)(NOTE_ID, _transcript("말"))

    assert search.calls[0][0] == NOTE_ID
