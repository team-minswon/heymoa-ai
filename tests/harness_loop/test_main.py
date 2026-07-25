"""work 루프의 큐 소진·실패 격리(skip)·Todo 복귀를 검증합니다."""

from pathlib import Path

from scripts.harness_loop.__main__ import work
from scripts.harness_loop.linear import Issue
from scripts.harness_loop.worker import RunResult


def _issue(num: int) -> Issue:
    return Issue(
        id=f"uuid-{num}",
        identifier=f"APP-{num}",
        title=f"이슈 {num}",
        description="",
        priority=3,
        state="Todo",
        created_at=f"2026-07-0{num}",
    )


class FakeLinear:
    """호출마다 큐를 재조회하는 드라이버 동작을 흉내 냅니다."""

    def __init__(self, queue: list[Issue]):
        self.queue = queue
        self.states: list[tuple[str, str]] = []
        self.comments: list[tuple[str, str]] = []
        self.claimed: list[str] = []

    def todo_issues(self, label: str = "heymoa-ai") -> list[Issue]:
        return list(self.queue)

    def claim(self, identifier: str) -> bool:
        self.claimed.append(identifier)
        return True

    def set_state(self, identifier: str, state: str) -> None:
        self.states.append((identifier, state))

    def comment(self, identifier: str, body: str) -> None:
        self.comments.append((identifier, body))


async def test_큐를_소진하고_성공한_이슈는_큐에서_빠진다() -> None:
    fake = FakeLinear([_issue(1), _issue(2)])

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, f"https://github.com/o/r/pull/{issue.identifier}", "")

    results, query_failed = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert [r.issue.identifier for r in results] == ["APP-1", "APP-2"]
    assert all(r.ok for r in results)
    assert query_failed is False


async def test_실패한_이슈는_Todo로_복귀하고_같은_run에서_재선택되지_않는다() -> None:
    fake = FakeLinear([_issue(1), _issue(2)])
    attempted: list[str] = []

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        attempted.append(issue.identifier)
        if issue.identifier == "APP-1":
            return RunResult(issue, False, None, "실패 사유")
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, "https://github.com/o/r/pull/2", "")

    await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert attempted == ["APP-1", "APP-2"]  # APP-1을 다시 집지 않습니다
    assert ("APP-1", "Todo") in fake.states  # 상태 복귀
    assert fake.comments and fake.comments[0][0] == "APP-1"  # ④ 댓글


async def test_limit이_반복_횟수를_막는다() -> None:
    fake = FakeLinear([_issue(1), _issue(2)])

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, "https://github.com/o/r/pull/1", "")

    results, query_failed = await work(fake, Path("/repo"), limit=1, timeout_s=1, runner=runner)
    assert len(results) == 1
    assert query_failed is False


async def test_runner가_예외를_던져도_루프가_계속되고_실패_처리한다() -> None:
    fake = FakeLinear([_issue(1), _issue(2)])
    attempted: list[str] = []

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        attempted.append(issue.identifier)
        if issue.identifier == "APP-1":
            raise RuntimeError("boom")
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, "https://github.com/o/r/pull/2", "")

    results, query_failed = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert attempted == ["APP-1", "APP-2"]  # 예외가 루프를 죽이지 않습니다
    assert results[0].ok is False
    assert "runner 예외" in results[0].detail
    assert ("APP-1", "Todo") in fake.states  # Todo 복귀 기록
    assert fake.comments and fake.comments[0][0] == "APP-1"  # ④ 댓글
    assert query_failed is False


async def test_큐_조회_실패는_query_failed로_보고된다() -> None:
    class BrokenLinear(FakeLinear):
        def todo_issues(self, label: str = "heymoa-ai") -> list[Issue]:
            raise RuntimeError("linear down")

    fake = BrokenLinear([_issue(1)])

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        return RunResult(issue, True, "https://github.com/o/r/pull/1", "")

    results, query_failed = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert results == []
    assert query_failed is True


async def test_claim이_False면_runner를_띄우지_않고_넘어간다() -> None:
    class ClaimedElsewhere(FakeLinear):
        def claim(self, identifier: str) -> bool:
            self.claimed.append(identifier)
            return identifier != "APP-1"  # APP-1은 다른 run이 잡았습니다

    fake = ClaimedElsewhere([_issue(1), _issue(2)])
    attempted: list[str] = []

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        attempted.append(issue.identifier)
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, "https://github.com/o/r/pull/2", "")

    results, query_failed = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert attempted == ["APP-2"]  # APP-1은 선점 실패로 runner가 뜨지 않습니다
    assert [r.issue.identifier for r in results] == ["APP-2"]  # results에 세지 않습니다
    assert ("APP-1", "Todo") not in fake.states  # 남의 run 진행이므로 복귀시키지 않습니다
    assert query_failed is False


async def test_claim이_예외를_던지면_실패로_집계하되_복귀_댓글은_없다() -> None:
    class ClaimBoom(FakeLinear):
        def claim(self, identifier: str) -> bool:
            self.claimed.append(identifier)
            if identifier == "APP-1":
                raise RuntimeError("linear down")
            return True

    fake = ClaimBoom([_issue(1), _issue(2)])
    attempted: list[str] = []

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        attempted.append(issue.identifier)
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, "https://github.com/o/r/pull/2", "")

    results, query_failed = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert attempted == ["APP-2"]  # claim 예외 이슈는 runner가 뜨지 않습니다
    # 실패로 집계해야 all([]) 참으로 인한 거짓 성공 보고를 막습니다
    app1 = next(r for r in results if r.issue.identifier == "APP-1")
    assert app1.ok is False and "claim 예외" in app1.detail
    # 전이 성공 여부가 불확실하므로 복귀·댓글을 하지 않습니다 (다른 run 선점 밟기 방지)
    assert ("APP-1", "Todo") not in fake.states
    assert not any(c[0] == "APP-1" for c in fake.comments)
    assert query_failed is False


async def test_전건_claim_예외면_실패가_results에_남는다() -> None:
    class AllBoom(FakeLinear):
        def claim(self, identifier: str) -> bool:
            self.claimed.append(identifier)
            raise RuntimeError("linear down")

    fake = AllBoom([_issue(1), _issue(2)])

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        raise AssertionError("runner가 뜨면 안 됩니다")

    results, query_failed = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    # 빈 results가 아니라 실패 result가 남아야 exit이 성공으로 오보되지 않습니다
    assert results and all(r.ok is False for r in results)
    assert query_failed is False


async def test_claim이_runner보다_먼저_불린다() -> None:
    fake = FakeLinear([_issue(1)])
    order: list[str] = []

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        order.append("runner")
        fake.queue = []
        return RunResult(issue, True, "https://github.com/o/r/pull/1", "")

    # claim 기록은 FakeLinear.claim에서, 순서는 order로 확인합니다
    orig_claim = fake.claim

    def claim(identifier: str) -> bool:
        order.append("claim")
        return orig_claim(identifier)

    fake.claim = claim  # type: ignore[method-assign]
    await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert order == ["claim", "runner"]


async def test_run_one은_Linear_없이_이슈를_합성해_실행한다() -> None:
    from scripts.harness_loop.__main__ import run_one

    seen: list[Issue] = []
    branches: list[str | None] = []

    async def runner(
        issue: Issue, repo_root: Path, timeout_s: int, branch: str | None = None
    ) -> RunResult:
        seen.append(issue)
        branches.append(branch)
        return RunResult(issue, True, "https://github.com/o/r/pull/7", "")

    result = await run_one("APP-9", "제목", Path("/repo"), 1, runner=runner)
    assert result.ok and result.pr_url == "https://github.com/o/r/pull/7"
    assert seen[0].identifier == "APP-9" and seen[0].title == "제목"
    assert branches[0] is None  # 기본은 origin/dev에서 새로 팝니다

    result = await run_one("APP-9", "", Path("/repo"), 1, runner=runner)
    assert seen[1].title == "APP-9"  # 제목 생략 시 식별자로 대체합니다

    await run_one("APP-9", "제목", Path("/repo"), 1, runner=runner, branch="feat/app-9/x")
    assert branches[2] == "feat/app-9/x"  # 사람이 하던 브랜치를 그대로 넘깁니다
