"""색인 서비스. 조각으로 나누는 규칙은 도메인이 갖고, 여기서 보는 것은 배선입니다."""

from heymoa.application.services.transcript_indexing_service import TranscriptIndexingService
from tests.doubles.ports import Measure, Search
from tests.factories.transcripts import EMPTY
from tests.factories.transcripts import transcript as _transcript

MAX_CHUNK_SIZE = 30
NOTE_ID = "n-1"


def _service(search: Search) -> TranscriptIndexingService:
    return TranscriptIndexingService(search, Measure(), MAX_CHUNK_SIZE)  # type: ignore[arg-type]


async def test_받은_한도로_조각을_나눈다() -> None:
    """설정이 여기까지 닿는지 봅니다. 안 닿으면 임베딩 한계를 넘긴 조각이 나갑니다."""
    search = Search()

    await _service(search).index_transcript(NOTE_ID, _transcript("가" * 25, "나" * 25, "다" * 25))

    assert len(search.calls[0][1]) == 3


async def test_전사가_비어도_부른다() -> None:
    """**다시 분석해서 짧아졌으면 옛 조각이 남으면 안 됩니다.** 안 부르면 지난 결과가 검색에 남습니다."""
    search = Search()

    await _service(search).index_transcript(NOTE_ID, EMPTY)

    assert search.calls == [(NOTE_ID, ())]


async def test_실시간_단위가_빈틈없이_덮은_회의는_커터를_안_돌린다() -> None:
    """**색인을 두는 목적과 정반대입니다.**

    실시간 cycle 이 전사를 배치로 이미 나눠 임베딩까지 마쳤는데 회의가 끝나자마자 같은
    전사를 처음부터 다시 자르고 다시 삽니다.
    """
    search = Search()
    search.live_covered = True

    await _service(search).index_transcript(NOTE_ID, _transcript("가" * 25, "나" * 25))

    assert search.calls == []


async def test_덮이지_않은_회의는_커터가_그대로_돈다() -> None:
    """**스킵 오판이 검색 구멍입니다.** 구멍이 있으면 커터가 전량을 덮어야 합니다."""
    search = Search()

    await _service(search).index_transcript(NOTE_ID, _transcript("가" * 25, "나" * 25))

    assert len(search.calls) == 1
