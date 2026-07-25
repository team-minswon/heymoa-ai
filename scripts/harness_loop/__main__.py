"""바깥 루프 진입점입니다. work(무인)와 land(사람)를 서브커맨드로 제공합니다."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

from .linear import Issue, LinearClient
from .worker import RunResult, run_issue, run_issue_solo

log = logging.getLogger("harness_loop")

Runner = Callable[[Issue, Path, int], Awaitable[RunResult]]
SoloRunner = Callable[[Issue, Path, int, str | None], Awaitable[RunResult]]


class LinearPort(Protocol):
    """work 루프가 쓰는 Linear 동작 — 테스트에서 가짜로 대체합니다."""

    def todo_issues(self, label: str = "heymoa-ai") -> list[Issue]: ...
    def claim(self, identifier: str) -> bool: ...
    def set_state(self, identifier: str, state: str) -> None: ...
    def comment(self, identifier: str, body: str) -> None: ...


async def work(
    client: LinearPort,
    repo_root: Path,
    limit: int,
    timeout_s: int,
    runner: Runner = run_issue,
) -> tuple[list[RunResult], bool]:
    """Todo 큐를 소진합니다. 실패한 이슈는 skip 목록에 넣고 Todo로 되돌립니다.

    반환값의 두 번째 원소는 큐 조회 실패 여부입니다 — 실패 시 `results`가 빈 리스트라도
    `all([])`이 참이 되어 run이 성공으로 잘못 보고되는 것을 막기 위함입니다.
    """
    results: list[RunResult] = []
    skipped: set[str] = set()
    while len(results) < limit:
        try:
            queue = [i for i in client.todo_issues() if i.identifier not in skipped]
        except Exception:  # Linear 조회 실패로 run이 죽으면 안 됩니다 — 리포트를 내고 끝냅니다
            log.exception("Todo 큐 조회 실패 — run을 종료합니다")
            return results, True
        if not queue:
            log.info("Todo 큐가 비었습니다 — 종료합니다.")
            break
        issue = queue[0]
        # 워커(과금)를 띄우기 전에 선점합니다.
        try:
            claimed = client.claim(issue.identifier)
        except Exception as exc:  # claim 예외는 루프를 죽이지 않되 실패로 집계합니다
            # results에 실패를 남겨야 all([]) 참으로 인한 거짓 성공(exit 0) 보고를 막습니다.
            # 단 Todo 복귀·댓글은 하지 않습니다 — 전이 성공 여부가 불확실해(응답만 유실됐을
            # 수 있음) 복귀하면 다른 run의 선점을 밟을 수 있고, Linear가 방금 던졌으니 댓글도
            # 대개 실패합니다.
            log.exception("%s: claim 예외 — 실패로 집계하고 건너뜁니다", issue.identifier)
            results.append(RunResult(issue, False, None, f"claim 예외: {exc!r}"))
            skipped.add(issue.identifier)
            continue
        if not claimed:
            # 다른 run의 정상 선점입니다 — 이 run의 실패가 아니므로 results에 세지 않고
            # 조용히 skip합니다 (limit 미소모).
            log.info("%s: 다른 run이 선점했습니다 — 건너뜁니다", issue.identifier)
            skipped.add(issue.identifier)
            continue
        log.info("=== %s: %s ===", issue.identifier, issue.title)
        try:
            result = await runner(issue, repo_root, timeout_s)
        except Exception as exc:  # runner 예외가 루프를 죽이면 안 됩니다 — 실패 run으로 격리
            log.exception("%s: runner 예외", issue.identifier)
            result = RunResult(issue, False, None, f"runner 예외: {exc!r}")
        results.append(result)
        # 성공·실패 무관하게 이번 run에서는 다시 안 집습니다 — 세션이 Linear 전이를
        # 빠뜨려 이슈가 Todo에 남아 있어도 중복 PR·과금이 나지 않게 합니다
        skipped.add(issue.identifier)
        if not result.ok:
            try:
                client.set_state(issue.identifier, "Todo")
            except Exception:  # Todo 복귀 실패가 ④ 댓글까지 막으면 안 됩니다
                log.exception("%s: Todo 복귀 실패", issue.identifier)
            try:
                client.comment(
                    issue.identifier,
                    "무인 루프가 이 이슈에서 손을 뗐습니다.\n\n"
                    f"막힌 것: {result.detail}\n\n다음 run 전에 확인이 필요합니다.",
                )
            except Exception:  # 댓글 실패가 루프를 죽이면 안 됩니다
                log.exception("%s: ④ 댓글 실패", issue.identifier)
        log.info("%s → %s", issue.identifier, result.pr_url or result.detail)
    return results, False


async def run_one(
    identifier: str,
    title: str,
    repo_root: Path,
    timeout_s: int,
    runner: SoloRunner = run_issue_solo,
    branch: str | None = None,
) -> RunResult:
    """이슈 하나만 실행합니다 — 드라이버도 워커도 Linear에 접촉하지 않습니다.

    전후(큐 선택·실패 복구·merge·Done)는 harness-work skill을 따르는 세션이
    Linear 플러그인(OAuth)으로 담당합니다. 그래서 이 경로는 LINEAR_API_KEY가 필요 없습니다.

    branch를 주면 사람이 설계·구현하다 만 브랜치를 워커가 이어받습니다.
    """
    issue = Issue(
        id="",
        identifier=identifier,
        title=title or identifier,
        description="",
        priority=0,
        state="Todo",
        created_at="",
    )
    return await runner(issue, repo_root, timeout_s, branch)


def _report(results: list[RunResult]) -> str:
    lines = ["", "# run 리포트", ""]
    for r in results:
        mark = "✅" if r.ok else "❌"
        lines.append(f"{mark} {r.issue.identifier} {r.pr_url or ''} {r.detail}".rstrip())
    ok = sum(r.ok for r in results)
    lines.append(f"\n{len(results)}건 중 {ok}건 성공. land로 내릴 PR을 확인해 주세요.")
    return "\n".join(lines)


def _setup_logging(repo_root: Path) -> Path:
    logdir = repo_root / ".cache" / "harness-loop"
    logdir.mkdir(parents=True, exist_ok=True)
    logfile = logdir / f"{time.strftime('%Y%m%d-%H%M%S')}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(logfile)],
    )
    return logfile


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness_loop", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser(
        "work", help="Todo 큐를 무인으로 소진합니다 (큐→PR, LINEAR_API_KEY 필요 — 완전 무인 배치용)"
    )
    p.add_argument("--limit", type=int, default=100, help="이번 run 최대 이슈 수")
    p.add_argument("--timeout", type=int, default=3600, help="이슈당 세션 타임아웃(초)")
    p = sub.add_parser(
        "run-one",
        help="이슈 하나만 실행합니다 (Linear 무접촉 — 전후는 harness-work skill의 세션이 담당)",
    )
    p.add_argument("identifier", help="이슈 식별자 (예: APP-42)")
    p.add_argument("--title", default="", help="이슈 제목 (세션 프롬프트에 담깁니다)")
    p.add_argument("--timeout", type=int, default=3600, help="세션 타임아웃(초)")
    p.add_argument(
        "--branch",
        default=None,
        help="이어받을 브랜치. 사람이 설계·구현하다 만 것을 워커에게 넘길 때 씁니다 "
        "(생략하면 origin/dev에서 새로 팝니다)",
    )
    p = sub.add_parser("land", help="merge flow — 리뷰 통과 PR을 내립니다 (merge→Done→원장 커밋)")
    p.add_argument(
        "prs",
        nargs="*",
        type=int,
        help="merge할 PR 번호. 생략하면 리뷰 통과 PR을 자동 발견합니다 (하네스 편집 PR 제외)",
    )
    args = parser.parse_args(argv)

    # Claude 인증은 계정 credential(claude CLI 로그인)만 씁니다 — API key가 있으면
    # SDK가 그걸 집어가므로 여기서 제거해 강제합니다 (spec 결정 표)
    os.environ.pop("ANTHROPIC_API_KEY", None)

    repo_root = Path(__file__).resolve().parents[2]
    logfile = _setup_logging(repo_root)
    log.info("로그: %s", logfile)

    if args.cmd == "work":
        results, query_failed = asyncio.run(
            work(LinearClient(), repo_root, args.limit, args.timeout)
        )
        print(_report(results))
        if query_failed:
            print("\n큐 조회 실패로 중단했습니다.")
            return 1
        return 0 if all(r.ok for r in results) else 1
    if args.cmd == "run-one":
        result = asyncio.run(
            run_one(args.identifier, args.title, repo_root, args.timeout, branch=args.branch)
        )
        print(f"PR: {result.pr_url}" if result.ok else f"FAILED: {result.detail}")
        return 0 if result.ok else 1
    from .land import land  # gh CLI가 없는 환경에서 work만 쓸 수 있게 지연 import

    return land(LinearClient(), repo_root, args.prs)


if __name__ == "__main__":
    sys.exit(main())
