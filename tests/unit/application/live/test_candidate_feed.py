"""피드 drain 규칙 — 커서를 언제 옮기고 언제 그대로 두는가.

**커서를 잘못 옮기면 후보가 조용히 사라집니다.** 그러면 신선도 판정이 그 후보를 빼고,
그것을 겨냥한 정정이 CREATE 중복으로 새로 섭니다.
"""

from collections.abc import Sequence

import pytest

from heymoa.application.dto.candidate_feed import (
    CandidateOperationPage,
    FeedEvidence,
    FeedOperation,
    FeedRevision,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.context_index import ContextIndex, EvidenceAddition
from heymoa.application.interfaces.live.errors import LiveRetryableError
from heymoa.application.interfaces.live.feed import (
    CandidateOperationFeed,
    FeedPosition,
    LiveFeedCursors,
)
from heymoa.application.services.candidate_feed import (
    MAX_PAGES,
    PAGE_LIMIT,
    CandidateFeedService,
)
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    EvidenceRole,
)

NOTE = parse_tsid("0K9GVJT2C4Q2A")
CANDIDATE = parse_tsid("0K9GVJT2C4Q2B")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _revision(revision: int = 1) -> FeedRevision:
    return FeedRevision(
        candidate_id=CANDIDATE,
        revision=revision,
        kind=CandidateKind.DECISION,
        status=CandidateStatus.OPEN,
        close_reason=None,
        content="금요일에 배포한다",
        created_sequence=8,
        evidence=(FeedEvidence(SEGMENT, 8, EvidenceRole.SUPPORTS),),
    )


def _operation(cursor: str) -> FeedOperation:
    return FeedOperation(
        cursor=cursor,
        candidate_id=CANDIDATE,
        revisions=(_revision(),),
        added_evidence_revision=None,
        added_evidence=(),
    )


def _reaffirm(cursor: str) -> FeedOperation:
    return FeedOperation(
        cursor=cursor,
        candidate_id=CANDIDATE,
        revisions=(),
        added_evidence_revision=1,
        added_evidence=(FeedEvidence(SEGMENT, 9, EvidenceRole.SUPPORTS),),
    )


def _page(*cursors: str) -> CandidateOperationPage:
    return CandidateOperationPage(tuple(_operation(cursor) for cursor in cursors))


def _full_page(start: int) -> CandidateOperationPage:
    return _page(*(str(start + index) for index in range(PAGE_LIMIT)))


class _ScriptedFeed(CandidateOperationFeed):
    def __init__(self, pages: Sequence[CandidateOperationPage | BaseException]) -> None:
        self.pages = list(pages)
        self.calls: list[tuple[Tsid, str | None, int]] = []

    async def operations(
        self, note_id: Tsid, *, since: str | None, limit: int
    ) -> CandidateOperationPage:
        self.calls.append((note_id, since, limit))
        page = self.pages.pop(0) if self.pages else CandidateOperationPage(())
        if isinstance(page, BaseException):
            raise page
        return page


class _FakeCursors(LiveFeedCursors):
    def __init__(self, positions: Sequence[FeedPosition]) -> None:
        self.positions = list(positions)
        self.saved: list[tuple[Tsid, str]] = []

    async def active(self) -> tuple[FeedPosition, ...]:
        return tuple(self.positions)

    async def save(self, note_id: Tsid, cursor: str) -> None:
        self.saved.append((note_id, cursor))


class _FakeIndex(ContextIndex):
    def __init__(self, embedded: int = 0) -> None:
        self.upserts: list[FeedRevision] = []
        self.additions: list[EvidenceAddition] = []
        self._embedded = embedded

    async def upsert_candidates(self, note_id: Tsid, revisions: Sequence[FeedRevision]) -> None:
        self.upserts.extend(revisions)

    async def add_evidence(self, note_id: Tsid, additions: Sequence[EvidenceAddition]) -> None:
        self.additions.extend(additions)

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> int:
        return self._embedded


def _service(
    feed: _ScriptedFeed, cursors: _FakeCursors, index: _FakeIndex | None = None
) -> CandidateFeedService:
    return CandidateFeedService(feed, cursors, index or _FakeIndex())


async def test_커서가_없으면_처음부터_받습니다() -> None:
    """재기동 직후의 백필 경로입니다."""
    feed = _ScriptedFeed([_page("1")])

    await _service(feed, _FakeCursors([FeedPosition(NOTE, None)])).tick()

    assert feed.calls[0][1] is None


async def test_마지막_행의_커서를_다음_since로_넘깁니다() -> None:
    feed = _ScriptedFeed([_full_page(1), _page("101")])

    await _service(feed, _FakeCursors([FeedPosition(NOTE, "0")])).tick()

    assert [call[1] for call in feed.calls] == ["0", str(PAGE_LIMIT)]


async def test_행_수가_상한_미만이면_그_주기를_끝냅니다() -> None:
    feed = _ScriptedFeed([_page("1", "2")])

    await _service(feed, _FakeCursors([FeedPosition(NOTE, None)])).tick()

    assert len(feed.calls) == 1


async def test_빈_결과면_커서를_안_옮깁니다() -> None:
    """옮기면 아직 안 온 행을 건너뜁니다."""
    cursors = _FakeCursors([FeedPosition(NOTE, "9")])

    await _service(_ScriptedFeed([CandidateOperationPage(())]), cursors).tick()

    assert cursors.saved == []


async def test_한_주기에_받는_페이지_수를_자릅니다() -> None:
    """긴 회의의 백필이 다른 회의를 굶기지 않게 합니다."""
    feed = _ScriptedFeed([_full_page(index * PAGE_LIMIT + 1) for index in range(MAX_PAGES + 2)])

    await _service(feed, _FakeCursors([FeedPosition(NOTE, None)])).tick()

    assert len(feed.calls) == MAX_PAGES


async def test_받은_revision을_색인에_넘깁니다() -> None:
    index = _FakeIndex()

    await _service(
        _ScriptedFeed([_page("1")]), _FakeCursors([FeedPosition(NOTE, None)]), index
    ).tick()

    assert index.upserts == [_revision()]


async def test_REAFFIRM이_더한_근거를_그_revision에_붙입니다() -> None:
    index = _FakeIndex()
    feed = _ScriptedFeed([CandidateOperationPage((_reaffirm("1"),))])

    await _service(feed, _FakeCursors([FeedPosition(NOTE, None)]), index).tick()

    assert index.additions == [
        EvidenceAddition(CANDIDATE, 1, (FeedEvidence(SEGMENT, 9, EvidenceRole.SUPPORTS),))
    ]


async def test_한_회의의_피드_실패가_다른_회의를_안_막습니다() -> None:
    other = parse_tsid("0K9GVJT2C4Q2D")
    feed = _ScriptedFeed([LiveRetryableError("server 5xx"), _page("1")])
    cursors = _FakeCursors([FeedPosition(NOTE, None), FeedPosition(other, None)])

    report = await _service(feed, cursors).tick()

    assert [note.error_type for note in report.notes] == ["LiveRetryableError", None]


async def test_활성_회의를_못_읽으면_주기를_실패로_보고합니다() -> None:
    """없으면 DB 장애가 정상 주기로 집계됩니다."""

    class _Broken(_FakeCursors):
        async def active(self) -> tuple[FeedPosition, ...]:
            raise RuntimeError("커넥션이 없습니다")

    report = await _service(_ScriptedFeed([]), _Broken([])).tick()

    assert report.discovery_error_type == "RuntimeError"


@pytest.mark.parametrize(
    ("cursor", "expected"),
    [(None, True), ("9", False)],
)
async def test_백필_여부를_보고합니다(cursor: str | None, expected: bool) -> None:
    report = await _service(
        _ScriptedFeed([_page("1")]), _FakeCursors([FeedPosition(NOTE, cursor)])
    ).tick()

    assert report.notes[0].backfilled is expected
