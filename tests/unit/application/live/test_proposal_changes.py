"""피드 drain 규칙 — 커서를 언제 옮기고 언제 그대로 두는가.

**커서를 잘못 옮기면 후보가 조용히 사라집니다.** 그러면 신선도 판정이 그 후보를 빼고,
그것을 겨냥한 정정이 CREATE 중복으로 새로 섭니다.
"""

import asyncio
import logging
from collections.abc import Sequence
from typing import Any

import pytest

from heymoa.application.dto.proposal_changes import (
    FeedCitation,
    FeedRevision,
    ProposalChange,
    ProposalChangePage,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
)
from heymoa.application.interfaces.live.feed import (
    FeedPosition,
    LiveFeedProgress,
    ProposalChangeFeed,
)
from heymoa.application.interfaces.proposal_index import (
    EmbeddingFill,
    ProposalIndex,
)
from heymoa.application.services.proposal_changes import ProposalChangeService
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.domain.value_objects.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import Deleted, Running

NOTE = parse_tsid("0K9GVJT2C4Q2A")
CANDIDATE = parse_tsid("0K9GVJT2C4Q2B")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")


def _revision(revision: int = 1) -> FeedRevision:
    return FeedRevision(
        proposal_id=CANDIDATE,
        revision=revision,
        kind=ProposalKind.DECISION,
        status=ProposalStatus.OPEN,
        close_reason=None,
        content="금요일에 배포한다",
        created_sequence=8,
        citations=(FeedCitation(SEGMENT, 8, CitationRole.SUPPORTS),),
    )


def _operation(cursor: str) -> ProposalChange:
    return ProposalChange(
        cursor=cursor,
        proposal_id=CANDIDATE,
        revisions=(_revision(),),
        added_citations_revision=None,
        added_citations=(),
    )


def _reaffirm(cursor: str) -> ProposalChange:
    return ProposalChange(
        cursor=cursor,
        proposal_id=CANDIDATE,
        revisions=(),
        added_citations_revision=1,
        added_citations=(FeedCitation(SEGMENT, 9, CitationRole.SUPPORTS),),
    )


def _page(*cursors: str) -> ProposalChangePage:
    return ProposalChangePage(tuple(_operation(cursor) for cursor in cursors))


def _full_page(start: int) -> ProposalChangePage:
    return _page(*(str(start + index) for index in range(PAGE_LIMIT)))


class _ScriptedFeed(ProposalChangeFeed):
    def __init__(self, pages: Sequence[ProposalChangePage | BaseException]) -> None:
        self.pages = list(pages)
        self.calls: list[tuple[Tsid, str | None, int]] = []

    async def changes(self, note_id: Tsid, *, since: str | None, limit: int) -> ProposalChangePage:
        self.calls.append((note_id, since, limit))
        page = self.pages.pop(0) if self.pages else ProposalChangePage(())
        if isinstance(page, BaseException):
            raise page
        return page


class _FakeCursors(LiveFeedProgress):
    def __init__(self, positions: Sequence[FeedPosition], events: list[str] | None = None) -> None:
        self.positions = list(positions)
        self.saved: list[tuple[Tsid, str]] = []
        self.stopped: list[Tsid] = []
        self.blocked: list[tuple[Tsid, LaneStatus]] = []
        self.events = events if events is not None else []

    async def stop_feed(self, note_id: Tsid) -> None:
        self.stopped.append(note_id)

    async def block_lane(self, note_id: Tsid, status: LaneStatus, failure: str) -> None:
        self.blocked.append((note_id, status))

    async def load_active_positions(self) -> tuple[FeedPosition, ...]:
        return tuple(self.positions)

    async def save_cursor(self, note_id: Tsid, cursor: str, *, previous: str | None) -> bool:
        self.events.append(f"save:{cursor}")
        self.saved.append((note_id, cursor))
        return True


class _FakeIndex(ProposalIndex):
    def __init__(
        self,
        embedded: int = 0,
        events: list[str] | None = None,
        *,
        pending: bool = False,
        upsert_error: BaseException | None = None,
        fill_error: BaseException | None = None,
    ) -> None:
        self._pending = pending
        self.upserts: list[FeedRevision] = []
        self._embedded = embedded
        self.events = events if events is not None else []
        self._upsert_error = upsert_error
        self._fill_error = fill_error

    async def upsert_proposals(self, note_id: Tsid, revisions: Sequence[FeedRevision]) -> None:
        self.events.append(f"upsert:{len(revisions)}")
        if self._upsert_error is not None:
            raise self._upsert_error
        self.upserts.extend(revisions)

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        if self._fill_error is not None:
            raise self._fill_error
        return EmbeddingFill(self._embedded, self._pending)


class _BrokenBlocking(_FakeCursors):
    """lane 전이 자체가 실패하는 원장입니다. 커넥션이 없을 때가 이 모양입니다."""

    async def block_lane(self, note_id: Tsid, status: LaneStatus, failure: str) -> None:
        raise RuntimeError("커넥션이 없습니다")


FEED = load_policies().candidate_feed
"""배포와 같은 피드 예산입니다."""

MAX_PAGES = FEED.max_pages
PAGE_LIMIT = FEED.page_limit


def _service(
    feed: _ScriptedFeed,
    cursors: _FakeCursors,
    index: _FakeIndex | None = None,
    deleted: Deleted | None = None,
) -> ProposalChangeService:
    return ProposalChangeService(
        feed,
        cursors,
        index or _FakeIndex(),
        running=Running(),
        feed_policy=FEED,
        deleted_notes=deleted or Deleted(),
    )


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

    await _service(_ScriptedFeed([ProposalChangePage(())]), cursors).tick()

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


async def test_한_회의의_피드_실패가_다른_회의를_안_막습니다() -> None:
    other = parse_tsid("0K9GVJT2C4Q2D")
    feed = _ScriptedFeed([LiveRetryableError("server 5xx"), _page("1")])
    cursors = _FakeCursors([FeedPosition(NOTE, None), FeedPosition(other, None)])

    report = await _service(feed, cursors).tick()

    assert [note.error_type for note in report.notes] == ["LiveRetryableError", None]


async def test_행을_반영한_뒤에_커서를_옮깁니다() -> None:
    """**먼저 옮기면 그 사이에 죽은 만큼이 유실입니다.** 재기동은 커서에서 이어 받습니다."""
    events: list[str] = []
    feed = _ScriptedFeed([_page("1")])

    await _service(
        feed, _FakeCursors([FeedPosition(NOTE, None)], events), _FakeIndex(events=events)
    ).tick()

    assert events == ["upsert:1", "save:1"]


async def test_반영이_실패하면_커서를_안_옮깁니다() -> None:
    """옮기면 색인에 안 들어간 행을 다시 못 받습니다."""
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    index = _FakeIndex(upsert_error=RuntimeError("색인이 죽었습니다"))

    await _service(_ScriptedFeed([_page("1")]), cursors, index).tick()

    assert cursors.saved == []


async def test_페이지_도중에_끊겨도_직전_페이지_커서는_남습니다() -> None:
    """다음 주기가 거기서 이어 받습니다 — 처음부터 다시 받지 않습니다."""
    feed = _ScriptedFeed([_full_page(1), LiveRetryableError("server 5xx")])
    cursors = _FakeCursors([FeedPosition(NOTE, None)])

    await _service(feed, cursors).tick()

    assert cursors.saved == [(NOTE, str(PAGE_LIMIT))]


async def test_임베딩_채우기_실패도_주기를_안_끊습니다() -> None:
    """과금되는 호출이라 가장 자주 죽는 자리입니다. 다른 회의까지 멈추면 안 됩니다."""
    other = parse_tsid("0K9GVJT2C4Q2D")
    feed = _ScriptedFeed([_page("1"), _page("2")])
    cursors = _FakeCursors([FeedPosition(NOTE, None), FeedPosition(other, None)])
    index = _FakeIndex(fill_error=RuntimeError("임베딩이 죽었습니다"))

    report = await _service(feed, cursors, index).tick()

    assert [note.error_type for note in report.notes] == ["RuntimeError", "RuntimeError"]


async def test_활성_회의를_못_읽으면_주기를_실패로_보고합니다() -> None:
    """없으면 DB 장애가 정상 주기로 집계됩니다."""

    class _Broken(_FakeCursors):
        async def load_active_positions(self) -> tuple[FeedPosition, ...]:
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


async def test_인증_실패는_lane을_세웁니다() -> None:
    """**같은 토큰이라 dispatch 도 곧 죽습니다.** 5초마다 같은 요청을 되풀이하지 않습니다."""
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveAuthError("401")])

    await _service(feed, cursors).tick()

    assert cursors.blocked == [(NOTE, LaneStatus.BLOCKED_AUTH)]


async def test_사라진_note는_lane을_멈춥니다() -> None:
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveSnapshotStoppedError("404")])

    await _service(feed, cursors).tick()

    assert cursors.blocked == [(NOTE, LaneStatus.STOPPED_NOT_FOUND)]


async def test_지운_노트의_404는_INFO로_남기고_다시_정리합니다(caplog: Any) -> None:
    """server 가 노트를 지웠고 삭제 표식이 있습니다. 경보가 울릴 일이 아닙니다 (APP-711)."""
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    deleted = Deleted(NOTE)

    with caplog.at_level(logging.INFO):
        await _service(
            _ScriptedFeed([LiveSnapshotStoppedError("404")]), cursors, None, deleted
        ).tick()

    assert deleted.checked == [NOTE]
    assert cursors.blocked == [], "세우면 방금 지운 진행 행이 되살아납니다"
    levels = [r.levelno for r in caplog.records if "lane" in r.getMessage()]
    assert levels == [logging.INFO]


async def test_표식_없는_404는_WARN이고_ERROR가_아닙니다(caplog: Any) -> None:
    """삭제 메시지가 아직 안 온 정상 경합입니다."""
    cursors = _FakeCursors([FeedPosition(NOTE, None)])

    with caplog.at_level(logging.INFO):
        await _service(_ScriptedFeed([LiveSnapshotStoppedError("404")]), cursors).tick()

    levels = [r.levelno for r in caplog.records if "lane" in r.getMessage()]
    assert levels == [logging.WARNING]


class _LostCursors(_FakeCursors):
    """진행 행이 사라져 커서를 못 옮깁니다. 피드가 읽는 사이 노트가 지워진 판입니다."""

    async def save_cursor(self, note_id: Tsid, cursor: str, *, previous: str | None) -> bool:
        return False


async def test_커서를_못_옮기면_지운_노트인지_보고_다시_정리합니다() -> None:
    """삭제 전에 읽은 페이지를 삭제 뒤에 색인에 썼습니다. 안전망까지 기다리지 않습니다."""
    deleted = Deleted(NOTE)

    await _service(
        _ScriptedFeed([_page("1")]), _LostCursors([FeedPosition(NOTE, None)]), None, deleted
    ).tick()

    assert deleted.checked == [NOTE]


async def test_계약_위반은_lane을_세웁니다() -> None:
    """**피드만 멈추면 dispatch 가 낡은 색인으로 계속 분류합니다.**

    그 회의의 후보가 색인에 안 쌓이는데 cycle 은 계속 도니까, 신선도 제외와 CREATE
    중복이 조용히 쌓입니다. 이렇게 선 lane 을 되살리는 경로는 없고 배포로만 풀립니다.
    """
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveContractError("응답이 계약과 다릅니다")])

    await _service(feed, cursors).tick()

    assert cursors.blocked == [(NOTE, LaneStatus.BLOCKED_CONTRACT)]


async def test_계약_위반을_error_type으로_보고합니다() -> None:
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveContractError("응답이 계약과 다릅니다")])

    report = await _service(feed, cursors).tick()

    assert report.notes[0].error_type == "LiveContractError"


async def test_차단_전이_로그가_세운_lane_상태를_싣습니다(caplog: Any) -> None:
    """**무엇이 멈췄는지가 그 한 줄에 있어야 합니다.** 뒤 로그와 손으로 이어붙이지 않습니다."""
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveContractError("응답이 계약과 다릅니다")])

    with caplog.at_level(logging.ERROR):
        await _service(feed, cursors).tick()

    assert "lane_status=BLOCKED_CONTRACT" in caplog.text


async def test_일시_실패는_멈추지_않고_다음_주기에_다시_받습니다() -> None:
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveRetryableError("server 5xx")])

    await _service(feed, cursors).tick()

    assert (cursors.stopped, cursors.blocked) == ([], [])


async def test_다_받은_회의는_피드_대상에서_빠집니다() -> None:
    """**마지막 operation 까지는 소비합니다.** 그 뒤에야 동결합니다."""
    cursors = _FakeCursors([FeedPosition(NOTE, None, processed_to_end=True)])

    await _service(_ScriptedFeed([_page("1")]), cursors).tick()

    assert cursors.stopped == [NOTE]


async def test_아직_도는_회의는_안_동결합니다() -> None:
    cursors = _FakeCursors([FeedPosition(NOTE, None, processed_to_end=False)])

    await _service(_ScriptedFeed([_page("1")]), cursors).tick()

    assert cursors.stopped == []


async def test_임베딩_행이_남아_있으면_안_동결합니다() -> None:
    """**채운 개수로 판정하면 안 됩니다.**

    provider 가 빈 응답을 정상으로 돌려주면 0 을 채우고도 NULL 행이 남습니다. 그때
    동결하면 그 회의의 벡터 축이 영영 안 채워집니다.
    """
    cursors = _FakeCursors([FeedPosition(NOTE, None, processed_to_end=True)])
    index = _FakeIndex(embedded=0, pending=True)

    await _service(_ScriptedFeed([_page("1")]), cursors, index).tick()

    assert cursors.stopped == []


async def test_주기_소요를_보고합니다() -> None:
    """**소요가 없으면 6초짜리 HTTP 지연이 안 보입니다.** 성공·실패만으로는 못 가릅니다."""
    clock = iter([10.0, 16.0])
    service = ProposalChangeService(
        _ScriptedFeed([_page("1")]),
        _FakeCursors([FeedPosition(NOTE, None)]),
        _FakeIndex(),
        running=Running(),
        feed_policy=FEED,
        deleted_notes=Deleted(),
        monotonic=lambda: next(clock),
    )

    report = await service.tick()

    assert report.elapsed_ms == 6000


async def test_오류_처리가_실패해도_다음_회의가_돕니다() -> None:
    """**격리가 뚫리면 뒤 회의가 통째로 굶습니다.**

    `block_lane` 이나 `stop` 자체가 실패하면 그것이 tick 까지 빠져나갑니다.
    """
    other = parse_tsid("0K9GVJT2C4Q2D")
    cursors = _BrokenBlocking([FeedPosition(NOTE, None), FeedPosition(other, None)])
    feed = _ScriptedFeed([LiveAuthError("401"), _page("1")])

    report = await _service(feed, cursors).tick()

    assert [note.note_id for note in report.notes] == [NOTE, other]


async def test_오류_처리_실패를_그_회의의_error_type으로_접습니다() -> None:
    cursors = _BrokenBlocking([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveAuthError("401")])

    report = await _service(feed, cursors).tick()

    assert report.notes[0].error_type == "RuntimeError"


async def test_lane_전이가_실패해도_세운_상태는_로그에_남습니다(caplog: Any) -> None:
    """**원장이 죽은 판이 이 로그가 가장 필요한 자리입니다.**

    전이를 먼저 부르고 로그를 뒤에 내면, 원장이 죽었을 때 무엇이 멈췄는지가 통째로
    사라지고 `_isolated` 의 격리 한 줄만 남습니다.
    """
    cursors = _BrokenBlocking([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveAuthError("401")])

    with caplog.at_level(logging.ERROR):
        await _service(feed, cursors).tick()

    assert "lane_status=BLOCKED_AUTH" in caplog.text


async def test_같은_회의의_같은_일시_실패는_한_줄만_냅니다(caplog: Any) -> None:
    """**일시 실패의 접기는 그대로입니다.** 5초 주기라 접지 않으면 로그가 이것만 남습니다."""
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveRetryableError("server 5xx"), LiveRetryableError("server 5xx")])
    service = _service(feed, cursors)

    await service.tick()
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        await service.tick()

    assert caplog.records == []


async def test_차단_전이가_앞선_일시_실패의_억제_항목을_버립니다(caplog: Any) -> None:
    """**차단으로 끝난 회의는 성공 경로의 pop 을 못 만납니다.**

    안 버리면 그 항목이 프로세스 수명 동안 남아서, 회의가 돌아와 같은 일시 실패를
    다시 내도 접힌 채라 한 줄도 안 납니다.
    """
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed(
        [
            LiveRetryableError("server 5xx"),
            LiveAuthError("401"),
            LiveRetryableError("server 5xx"),
        ]
    )
    service = _service(feed, cursors)

    await service.tick()
    await service.tick()
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        await service.tick()

    assert "명제 변경 피드 소비를 격리했습니다" in caplog.text


async def test_종결된_회의가_돌아와_다시_실패하면_로그가_다시_납니다(caplog: Any) -> None:
    """**차단 전이 로그는 접기를 안 탑니다.**

    lane 을 세운 사실은 회의당 한 번뿐이라 묻히면 안 됩니다. 같은 실패가 다시 와도
    일시 실패처럼 접지 않고 그때마다 냅니다.
    """
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    feed = _ScriptedFeed([LiveContractError("drift"), LiveContractError("drift")])
    service = _service(feed, cursors)

    await service.tick()
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        await service.tick()

    assert "LiveContractError" in caplog.text


async def test_상한을_넘은_억제_항목은_오래된_것부터_버립니다(caplog: Any) -> None:
    """**worker 하나가 회의 전부를 처리합니다.** 상한이 없으면 지나간 회의의 항목이
    프로세스 수명 동안 남습니다 (`VectorCache.MAX_ENTRIES` 와 같은 이유)."""
    notes = [
        FeedPosition(parse_tsid("0K9GVJT2C4Q2A"), None),
        FeedPosition(parse_tsid("0K9GVJT2C4Q2D"), None),
        FeedPosition(parse_tsid("0K9GVJT2C4Q2E"), None),
    ]
    service = ProposalChangeService(
        _ScriptedFeed([LiveRetryableError("5xx") for _ in range(6)]),
        _FakeCursors(notes),
        _FakeIndex(),
        running=Running(),
        feed_policy=FEED.model_copy(update={"max_suppressed": 2}),
        deleted_notes=Deleted(),
    )

    await service.tick()
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        await service.tick()

    # 담을 자리가 둘인데 회의가 셋이라 매 회차가 서로를 밀어냅니다 — 셋 다 다시 냅니다.
    # 상한이 없으면 셋 다 접힌 채라 한 줄도 안 납니다.
    assert len(caplog.records) == 3


class _CountingFeed(ProposalChangeFeed):
    """동시에 몇 회의가 피드를 부르고 있는지 셉니다."""

    def __init__(self) -> None:
        self.in_flight = 0
        self.peak = 0

    async def changes(self, note_id: Tsid, *, since: str | None, limit: int) -> ProposalChangePage:
        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        await asyncio.sleep(0)
        self.in_flight -= 1
        return ProposalChangePage(())


async def test_회의를_동시에_받되_상한을_넘지_않습니다() -> None:
    """차례로 돌면 한 회의의 왕복이 뒤 회의를 전부 막습니다. 상한은 provider 429 를 피하는 값입니다."""
    feed = _CountingFeed()
    positions = [
        FeedPosition(parse_tsid(f"0K9GVJT2C4Q{suffix}"), None) for suffix in ("2A", "2B", "2C")
    ]
    cursors = _FakeCursors(positions)
    policy = FEED.model_copy(update={"max_concurrency": 2})

    await ProposalChangeService(
        feed, cursors, _FakeIndex(), running=Running(), feed_policy=policy, deleted_notes=Deleted()
    ).tick()

    assert feed.peak == 2


ISOLATED = "명제 변경 피드 소비를 격리했습니다"
DISCOVERY = "명제 변경 피드가 활성 회의를 못 읽었습니다"


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _FlakyDiscovery(_FakeCursors):
    """대본대로 활성 회의 목록을 못 읽습니다. `True` 면 그 주기에 실패합니다."""

    def __init__(self, failures: Sequence[bool]) -> None:
        super().__init__([])
        self._failures = list(failures)

    async def load_active_positions(self) -> tuple[FeedPosition, ...]:
        if self._failures.pop(0):
            raise ConnectionRefusedError("DB 연결 거부")
        return ()


def _levels(caplog: Any, message: str) -> list[int]:
    return [record.levelno for record in caplog.records if message in record.getMessage()]


async def _tick_at(
    service: ProposalChangeService, clock: _Clock, caplog: Any, *seconds: float
) -> None:
    with caplog.at_level(logging.DEBUG):
        for second in seconds:
            clock.now = second
            await service.tick()


def _clocked(
    feed: ProposalChangeFeed, cursors: _FakeCursors, clock: _Clock
) -> ProposalChangeService:
    return ProposalChangeService(
        feed,
        cursors,
        _FakeIndex(),
        running=Running(),
        feed_policy=FEED,
        deleted_notes=Deleted(),
        monotonic=clock,
    )


@pytest.mark.parametrize(
    "error",
    [LiveRetryableError("server 5xx", status=503), TimeoutError(), ConnectionResetError()],
)
async def test_일시_실패_격리는_WARNING입니다(caplog: Any, error: Exception) -> None:
    """server 롤링 배포 창마다 나는 503 이 ERROR 면 배포가 곧 경보입니다 (APP-620 과 같은 규칙)."""
    service = _service(_ScriptedFeed([error]), _FakeCursors([FeedPosition(NOTE, None)]))

    with caplog.at_level(logging.DEBUG):
        await service.tick()

    assert _levels(caplog, ISOLATED) == [logging.WARNING]


async def test_일시_실패가_아닌_격리는_ERROR입니다(caplog: Any) -> None:
    service = _service(
        _ScriptedFeed([RuntimeError("코드 결함")]), _FakeCursors([FeedPosition(NOTE, None)])
    )

    with caplog.at_level(logging.DEBUG):
        await service.tick()

    assert _levels(caplog, ISOLATED) == [logging.ERROR]


async def test_격리_로그에_HTTP_상태를_싣습니다(caplog: Any) -> None:
    feed = _ScriptedFeed([LiveRetryableError("server 5xx", status=503)])
    service = _service(feed, _FakeCursors([FeedPosition(NOTE, None)]))

    with caplog.at_level(logging.DEBUG):
        await service.tick()

    assert "status=503" in caplog.text


async def test_격리_로그에_감싼_원인의_이름을_싣습니다(caplog: Any) -> None:
    """상태 코드가 없는 전송 실패는 무엇이 끊겼는지가 원인입니다."""
    error = LiveRetryableError("전송 실패")
    error.__cause__ = ConnectionRefusedError("[Errno 111] 10.0.0.1:8080")
    service = _service(_ScriptedFeed([error]), _FakeCursors([FeedPosition(NOTE, None)]))

    with caplog.at_level(logging.DEBUG):
        await service.tick()

    assert "cause=ConnectionRefusedError" in caplog.text


async def test_60초_이어진_일시_실패는_60초에_ERROR를_한_번_냅니다(caplog: Any) -> None:
    """**접기만 하면 지속 장애가 WARNING 한 줄로 묻힙니다.** 5초 주기로 12번째 실패입니다."""
    clock = _Clock()
    feed = _ScriptedFeed([LiveRetryableError("server 5xx", status=503) for _ in range(6)])
    service = _clocked(feed, _FakeCursors([FeedPosition(NOTE, None)]), clock)
    escalated = []

    with caplog.at_level(logging.DEBUG):
        for second in (0, 55, 59.9, 60, 65, 120):
            clock.now = second
            caplog.clear()
            await service.tick()
            if logging.ERROR in _levels(caplog, ISOLATED):
                escalated.append(second)

    assert escalated == [60]


class _DriverTimeoutError(Exception):
    """드라이버가 정의한 같은 이름의 예외입니다. 일시 실패 분류 밖입니다."""


_DriverTimeoutError.__name__ = "TimeoutError"


async def test_이름만_같은_다른_예외는_유형이_바뀐_것입니다(caplog: Any) -> None:
    clock = _Clock()
    feed = _ScriptedFeed([TimeoutError(), _DriverTimeoutError()])
    service = _clocked(feed, _FakeCursors([FeedPosition(NOTE, None)]), clock)

    await _tick_at(service, clock, caplog, 0, 5)

    assert _levels(caplog, ISOLATED) == [logging.WARNING, logging.ERROR]


async def test_성공하면_이어진_실패를_처음부터_셉니다(caplog: Any) -> None:
    clock = _Clock()
    retryable = LiveRetryableError("server 5xx", status=503)
    feed = _ScriptedFeed([retryable, ProposalChangePage(()), retryable, retryable])
    service = _clocked(feed, _FakeCursors([FeedPosition(NOTE, None)]), clock)

    await _tick_at(service, clock, caplog, 0, 30, 60, 90)

    assert _levels(caplog, ISOLATED) == [logging.WARNING, logging.WARNING]


async def test_피드_대상에서_빠졌던_회의는_이어진_실패를_처음부터_셉니다(caplog: Any) -> None:
    """빠진 동안은 실패한 것이 아닙니다. 돌아와 한 번 실패한 것을 60초 장애로 올리면 거짓 경보입니다."""
    clock = _Clock()
    retryable = LiveRetryableError("server 5xx", status=503)
    cursors = _FakeCursors([FeedPosition(NOTE, None)])
    service = _clocked(_ScriptedFeed([retryable, retryable, retryable]), cursors, clock)

    await _tick_at(service, clock, caplog, 0)
    cursors.positions = []
    await _tick_at(service, clock, caplog, 30)
    cursors.positions = [FeedPosition(NOTE, None)]
    await _tick_at(service, clock, caplog, 60, 90)

    assert _levels(caplog, ISOLATED) == [logging.WARNING, logging.WARNING]


async def test_활성_회의를_못_읽으면_WARNING_60초_이어지면_ERROR입니다(caplog: Any) -> None:
    """INFO 주기 보고만 남으면 DB 장애 동안 피드가 멈춘 것이 경보에 안 잡힙니다."""
    clock = _Clock()
    service = _clocked(_ScriptedFeed([]), _FlakyDiscovery([True, True, True, True]), clock)

    await _tick_at(service, clock, caplog, 0, 30, 60, 90)

    assert _levels(caplog, DISCOVERY) == [logging.WARNING, logging.ERROR]


async def test_활성_회의를_다시_읽으면_이어진_실패를_처음부터_셉니다(caplog: Any) -> None:
    clock = _Clock()
    service = _clocked(_ScriptedFeed([]), _FlakyDiscovery([True, False, True, True]), clock)

    await _tick_at(service, clock, caplog, 0, 30, 60, 90)

    assert _levels(caplog, DISCOVERY) == [logging.WARNING, logging.WARNING]
