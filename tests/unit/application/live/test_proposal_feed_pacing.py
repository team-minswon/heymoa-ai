"""피드를 누가, 얼마나 자주 받는가.

**인스턴스가 둘이면 같은 회의를 둘이 받습니다.** 임베딩이 두 번 사지고, 늦게 끝난 쪽이
낡은 revision 과 커서를 덮습니다. 그리고 끝나지 않는 회의를 5초마다 영원히 묻습니다.
"""

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

from heymoa.application.dto.proposal_changes import (
    FeedRevision,
    ProposalChange,
    ProposalChangePage,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.feed import (
    FeedPosition,
    LiveFeedProgress,
    ProposalChangeFeed,
)
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.interfaces.proposal_index import EmbeddingFill, ProposalIndex
from heymoa.application.services.proposal_changes import ProposalChangeService
from heymoa.domain.value_objects.live_dispatch import LaneStatus
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.ports import Deleted, Running

NOTE = parse_tsid("0K9GVJT2C4Q2A")
OTHER = parse_tsid("0K9GVJT2C4Q2D")
CANDIDATE = parse_tsid("0K9GVJT2C4Q2B")

FEED = load_policies().candidate_feed


def _page(*cursors: str) -> ProposalChangePage:
    return ProposalChangePage(
        tuple(ProposalChange(cursor, CANDIDATE, (), None, ()) for cursor in cursors)
    )


class _Feed(ProposalChangeFeed):
    """대본이 없으면 빈 페이지입니다 — 끝나지 않은 회의가 매번 돌려주는 답입니다."""

    def __init__(self, pages: Sequence[ProposalChangePage] = ()) -> None:
        self.pages = list(pages)
        self.calls: list[Tsid] = []

    async def changes(self, note_id: Tsid, *, since: str | None, limit: int) -> ProposalChangePage:
        self.calls.append(note_id)
        return self.pages.pop(0) if self.pages else ProposalChangePage(())


class _Progress(LiveFeedProgress):
    def __init__(self, *positions: FeedPosition, moved_elsewhere: bool = False) -> None:
        self.positions = list(positions)
        self.saved: list[str] = []
        self.stopped: list[Tsid] = []
        self._moved_elsewhere = moved_elsewhere

    async def load_active_positions(self) -> tuple[FeedPosition, ...]:
        return tuple(self.positions)

    async def save_cursor(self, note_id: Tsid, cursor: str, *, previous: str | None) -> bool:
        if self._moved_elsewhere:
            return False
        self.saved.append(cursor)
        return True

    async def stop_feed(self, note_id: Tsid) -> None:
        self.stopped.append(note_id)

    async def block_lane(self, note_id: Tsid, status: LaneStatus, failure: str) -> None:
        raise AssertionError("이 파일의 회의는 lane 을 세우지 않습니다")


class _Index(ProposalIndex):
    def __init__(self, *, pending: bool = False) -> None:
        self._pending = pending

    async def upsert_proposals(self, note_id: Tsid, revisions: Sequence[FeedRevision]) -> None:
        return None

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        return EmbeddingFill(0, pending=self._pending)


class _Keys(SingleFlight):
    """무슨 키로 잡았는지 남깁니다."""

    def __init__(self) -> None:
        self.keys: list[str] = []

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        self.keys.append(key)
        yield True


class _Unreachable(SingleFlight):
    """잠금 연결을 못 얻습니다. 풀이 비었거나 DB 가 죽은 판입니다."""

    def __init__(self, note_id: Tsid) -> None:
        self._note_id = note_id

    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        if str(self._note_id) in key:
            raise ConnectionRefusedError("잠금 연결을 못 얻었습니다")
        yield True


def _service(
    feed: _Feed,
    progress: _Progress,
    running: SingleFlight | None = None,
    *,
    max_idle_skips: int = 11,
    index: _Index | None = None,
) -> ProposalChangeService:
    return ProposalChangeService(
        feed,
        progress,
        index or _Index(),
        running=running or Running(),
        feed_policy=FEED.model_copy(update={"max_idle_skips": max_idle_skips}),
        deleted_notes=Deleted(),
    )


async def _polls(service: ProposalChangeService, feed: _Feed, ticks: int) -> list[int]:
    """주기마다 피드를 불렀나를 0·1 로 적습니다."""
    marks = []
    for _ in range(ticks):
        before = len(feed.calls)
        await service.tick()
        marks.append(len(feed.calls) - before)
    return marks


async def test_다른_인스턴스가_잡고_있으면_그_회의를_건너뜁니다() -> None:
    feed = _Feed([_page("1")])
    progress = _Progress(FeedPosition(NOTE, None))

    await _service(feed, progress, Running(taken=True)).tick()

    assert (feed.calls, progress.saved) == ([], [])


async def test_잠금을_못_잡은_것은_실패로_세지_않습니다() -> None:
    """**경합은 정상입니다.** 오류로 세면 인스턴스가 둘인 것만으로 경보가 섭니다."""
    report = await _service(
        _Feed(), _Progress(FeedPosition(NOTE, None)), Running(taken=True)
    ).tick()

    assert [(note.lock_missed, note.error_type) for note in report.notes] == [(True, None)]


async def test_dispatch_와_다른_키로_잡습니다() -> None:
    """**같은 키면 dispatch cycle 이 도는 내내 피드가 굶습니다.** 둘은 같은 공간을 씁니다."""
    keys = _Keys()

    await _service(_Feed(), _Progress(FeedPosition(NOTE, None)), keys).tick()

    assert keys.keys != [str(NOTE)] and str(NOTE) in keys.keys[0]


async def test_잠금_연결을_못_얻어도_다른_회의는_돕니다() -> None:
    feed = _Feed()
    progress = _Progress(FeedPosition(NOTE, None), FeedPosition(OTHER, None))

    report = await _service(feed, progress, _Unreachable(NOTE)).tick()

    assert ([note.error_type for note in report.notes], feed.calls) == (
        ["ConnectionRefusedError", None],
        [OTHER],
    )


async def test_다른_소비자가_커서를_옮겼으면_그_회의를_거기서_멈춥니다() -> None:
    """**잠금이 뚫린 판입니다.** 이어 받으면 남이 받은 것을 다시 사고, 커서를 되돌립니다."""
    feed = _Feed([_page(*(str(index) for index in range(FEED.page_limit))), _page("x")])
    progress = _Progress(FeedPosition(NOTE, None), moved_elsewhere=True)

    report = await _service(feed, progress).tick()

    assert (len(feed.calls), report.notes[0].error_type) == (1, None)


async def test_변경이_없는_회의는_점점_덜_묻습니다() -> None:
    """끝나지 않는 회의가 5초마다 영원히 도는 자리입니다. 1·3·7 주기를 건너뜁니다."""
    feed = _Feed()
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")))

    marks = await _polls(service, feed, 16)

    assert marks == [1, 0, 1, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0]


async def test_건너뛰는_주기는_상한에서_멈춥니다() -> None:
    feed = _Feed()
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")), max_idle_skips=2)

    marks = await _polls(service, feed, 10)

    assert marks == [1, 0, 1, 0, 0, 1, 0, 0, 1, 0]


async def test_상한이_0이면_매_주기_묻습니다() -> None:
    feed = _Feed()
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")), max_idle_skips=0)

    assert await _polls(service, feed, 4) == [1, 1, 1, 1]


async def test_배포_설정은_멈춘_회의를_10분에_한_번쯤_묻습니다() -> None:
    """**피드 행은 apply 만 만들고, apply 뒤에 watermark 가 오릅니다.** 멈춘 회의에 새 행이
    생길 길이 없으니 상한은 모르는 쓰기 경로를 받아내는 그물일 뿐입니다. 5초 주기 한 시간."""
    feed = _Feed()
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")), max_idle_skips=FEED.max_idle_skips)

    assert sum(await _polls(service, feed, 720)) <= 12


async def test_dispatch_가_전사를_더_처리하면_곧바로_다시_묻습니다() -> None:
    """**회의 중의 반응 속도가 여기 걸립니다.** 피드 행은 apply 가 만들고, apply 뒤에
    watermark 가 오릅니다 — 오른 것을 본 다음 주기에 묻습니다."""
    feed = _Feed()
    progress = _Progress(FeedPosition(NOTE, "9", watermark=4))
    service = _service(feed, progress)
    await _polls(service, feed, 3)

    progress.positions = [FeedPosition(NOTE, "9", watermark=7)]

    assert await _polls(service, feed, 1) == [1]


async def test_다른_인스턴스가_커서를_옮겼으면_곧바로_다시_묻습니다() -> None:
    """**건너뛰는 상태는 인스턴스마다 따로입니다.** 남이 받은 것을 원장에서 보고 따라옵니다."""
    feed = _Feed()
    progress = _Progress(FeedPosition(NOTE, "9"))
    service = _service(feed, progress)
    await _polls(service, feed, 3)

    progress.positions = [FeedPosition(NOTE, "12")]

    assert await _polls(service, feed, 1) == [1]


async def test_회의가_끝나면_곧바로_다시_물어_동결로_갑니다() -> None:
    feed = _Feed()
    progress = _Progress(FeedPosition(NOTE, "9", watermark=4))
    service = _service(feed, progress)
    await _polls(service, feed, 3)

    progress.positions = [FeedPosition(NOTE, "9", watermark=4, processed_to_end=True)]

    assert (await _polls(service, feed, 1), progress.stopped) == ([1], [NOTE])


async def test_받은_것이_있으면_다음_주기에_또_묻습니다() -> None:
    feed = _Feed([_page("10"), _page("11"), _page("12")])
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")))

    assert await _polls(service, feed, 3) == [1, 1, 1]


async def test_잠금을_놓친_주기는_빈_주기로_세지_않습니다() -> None:
    """**남이 받는 중이라 못 본 것입니다.** 비었다고 셈하면 한창인 회의를 늦게 봅니다."""

    class _Toggle(SingleFlight):
        taken = True

        @asynccontextmanager
        async def claim(self, key: str) -> AsyncGenerator[bool]:
            yield not self.taken

    running = _Toggle()
    feed = _Feed()
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")), running)
    await _polls(service, feed, 3)
    running.taken = False

    assert await _polls(service, feed, 2) == [1, 0]


async def test_일시_실패는_건너뛰지_않고_다음_주기에_다시_받습니다() -> None:
    class _Flaky(_Feed):
        async def changes(
            self, note_id: Tsid, *, since: str | None, limit: int
        ) -> ProposalChangePage:
            self.calls.append(note_id)
            raise ConnectionError("server 5xx")

    feed = _Flaky()
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")))

    assert await _polls(service, feed, 3) == [1, 1, 1]


async def test_목록에서_빠졌다_돌아온_회의는_처음부터_셉니다() -> None:
    feed = _Feed()
    progress = _Progress(FeedPosition(NOTE, "9"))
    service = _service(feed, progress)
    await _polls(service, feed, 3)
    progress.positions = []
    await service.tick()

    progress.positions = [FeedPosition(NOTE, "9")]

    assert await _polls(service, feed, 1) == [1]


async def test_임베딩이_남아_있으면_건너뛰지_않습니다() -> None:
    """**채운 개수가 0 이어도 빈 회의가 아닙니다.** provider 가 빈 응답을 돌려준 판이라,
    건너뛰면 회복한 뒤에도 그 회의의 벡터와 동결이 60초씩 밀립니다."""
    feed = _Feed()
    service = _service(feed, _Progress(FeedPosition(NOTE, "9")), index=_Index(pending=True))

    assert await _polls(service, feed, 3) == [1, 1, 1]
