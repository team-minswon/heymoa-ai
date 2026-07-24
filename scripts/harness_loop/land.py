"""land flow입니다. 사람이 PR 번호를 지정하는 것 자체가 승인 게이트입니다."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path

# LinearPort는 __main__에 있지만 순환을 피해 구조적 타이핑으로 받습니다
from typing import TYPE_CHECKING

from .worker import remove_worktree

if TYPE_CHECKING:
    from .__main__ import LinearPort

log = logging.getLogger("harness_loop.land")

_HARNESS_PREFIXES = ("harness/", ".claude/", "CLAUDE.md", "AGENTS.md")
_BRANCH_RE = re.compile(r"\bapp-(\d+)\b")
_LEDGER = "harness/findings-ledger.md"


def pr_touches_harness(files: list[str]) -> bool:
    return any(f.startswith(_HARNESS_PREFIXES) for f in files)


def identifier_from_branch(branch: str) -> str | None:
    m = _BRANCH_RE.search(branch)
    return f"APP-{m.group(1)}" if m else None


_DONE_SECTION_RES = tuple(
    re.compile(rf"^\*\*{s}\*\*\s*$", re.MULTILINE) for s in ("된 것", "안 된 것", "설계와 달라진 것")
)


def build_done_comment(url: str, body: str) -> str:
    """⑤ 완료 댓글 최소 형식. PR 본문에 세 규약 섹션이 독립 제목 줄로 전부 있으면 그대로 인용합니다."""
    if all(section.search(body) for section in _DONE_SECTION_RES):
        return f"PR: {url}\n\n{body}"
    return (
        f"PR: {url}\n\n"
        f"**된 것**\n{body}\n\n"
        "**안 된 것**\n"
        "PR 본문에 명시되지 않았습니다 — 확인이 필요합니다\n\n"
        "**설계와 달라진 것**\n"
        "PR 본문에 명시되지 않았습니다 — 확인이 필요합니다"
    )


def _gh(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["gh", *args], check=True, capture_output=True, text=True, cwd=cwd
    ).stdout


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit_ledger(repo_root: Path) -> None:
    """work가 append한 원장을 dev에 chore로 남깁니다 — land가 유일한 커밋 주체입니다."""
    if not _git(repo_root, "status", "--porcelain", _LEDGER):
        return
    if _git(repo_root, "rev-parse", "--abbrev-ref", "HEAD") != "dev":
        log.warning("원장이 변경됐지만 현재 브랜치가 dev가 아니라 커밋하지 않았습니다.")
        return
    _git(repo_root, "add", _LEDGER)
    _git(repo_root, "commit", "-m", "chore(harness): findings 원장 append")
    log.info("원장을 dev에 커밋했습니다 — push를 잊지 마세요.")


def latest_round_clean(round_bodies: list[str]) -> bool:
    """codex 회차 코멘트들 중 마지막 회차가 P1·P2 없음인지 판정합니다."""
    return bool(round_bodies) and "P1·P2 없음" in round_bodies[-1]


def discover_reviewed_prs(repo_root: Path) -> list[int]:
    """dev 대상 열린 PR 중 마지막 codex 회차 코멘트가 'P1·P2 없음'인 것을 찾습니다."""
    items = json.loads(_gh(
        "pr", "list", "--base", "dev", "--state", "open", "--json", "number", cwd=repo_root
    ))
    numbers: list[int] = []
    for item in items:
        comments = json.loads(_gh(
            "pr", "view", str(item["number"]), "--json", "comments", cwd=repo_root
        ))["comments"]
        rounds = [c["body"] for c in comments if c["body"].startswith("codex CLI 리뷰 회차")]
        if latest_round_clean(rounds):
            numbers.append(item["number"])
    return numbers


def land(client: LinearPort, repo_root: Path, prs: list[int]) -> int:
    """merge flow — PR 생산(work)과 별개로 도는 flow입니다. 무인 실행이 기본입니다.

    번호를 생략하면 리뷰 통과 PR을 스스로 찾아 내립니다. 사람 확인은
    하네스 편집 PR(무인 자동 머지 금지)에만 남습니다 — 번호를 명시해 실행할 때만
    'yes' 재확인으로 통과할 수 있습니다.
    """
    explicit = bool(prs)
    if not prs:
        prs = discover_reviewed_prs(repo_root)
        if not prs:
            log.info("리뷰 통과(P1·P2 없음) 상태의 열린 PR이 없습니다.")
            _commit_ledger(repo_root)
            return 0
        log.info("리뷰 통과 PR 자동 발견: %s", prs)
    failed = 0
    for number in prs:
        try:
            data = json.loads(_gh(
                "pr", "view", str(number), "--json",
                "url,title,headRefName,baseRefName,files,body",
                cwd=repo_root,
            ))
            if data["baseRefName"] != "dev":
                log.warning(
                    "PR #%s의 대상 브랜치가 dev가 아니라 %s라서 merge하지 않습니다",
                    number,
                    data["baseRefName"],
                )
                failed += 1
                continue
            files = [f["path"] for f in data["files"]]
            identifier = identifier_from_branch(data["headRefName"])
            if identifier is None:
                log.warning(
                    "PR #%s의 브랜치(%s)에서 이슈 식별자를 뽑지 못해 merge하지 않습니다",
                    number,
                    data["headRefName"],
                )
                failed += 1
                continue
            # 하네스 편집 PR은 무인 자동 머지 금지 — 유일한 사람 게이트입니다
            if pr_touches_harness(files):
                if not explicit:
                    log.warning(
                        "PR #%s는 하네스를 건드려 무인 merge 대상에서 뺍니다 — "
                        "확인 후 번호를 명시해 실행해 주세요: %s",
                        number,
                        [f for f in files if f.startswith(_HARNESS_PREFIXES)],
                    )
                    continue
                answer = input(
                    f"⚠️  PR #{number}가 하네스를 건드립니다: "
                    f"{[f for f in files if f.startswith(_HARNESS_PREFIXES)]}\n"
                    "무인 산출물의 하네스 편집은 자동 머지 금지입니다. 계속하려면 'yes': "
                )
                if answer.strip() != "yes":
                    log.info("PR #%s 건너뜀", number)
                    failed += 1
                    continue
            _gh("pr", "merge", str(number), "--squash", "--delete-branch", cwd=repo_root)
            aftercare_failed = False
            try:
                client.set_state(identifier, "Done")
            except Exception:
                aftercare_failed = True
                log.exception("PR #%s (%s) set_state 실패", number, identifier)
            try:
                client.comment(identifier, build_done_comment(data["url"], data["body"]))
            except Exception:
                aftercare_failed = True
                log.exception("PR #%s (%s) 완료 댓글 작성 실패", number, identifier)
            # 이 이슈의 모든 시도 worktree를 정리합니다 (try-01, try-02, …)
            for wt in sorted(
                (repo_root.parent / "harness-loop").glob(f"{identifier.lower()}-try-*")
            ):
                try:
                    remove_worktree(repo_root, wt)
                except Exception:
                    aftercare_failed = True
                    log.exception("worktree 정리 실패: %s", wt)
            if aftercare_failed:
                # merge는 됐지만 후처리(Linear·정리)가 남았습니다 — 성공으로 은폐하지 않습니다
                failed += 1
            log.info("PR #%s merge 완료 (%s)", number, identifier)
        except Exception:  # PR 하나의 실패가 나머지 PR 처리를 막으면 안 됩니다
            log.exception("PR #%s 처리 실패 — 다음 PR로 넘어갑니다", number)
            failed += 1
    _commit_ledger(repo_root)
    return 1 if failed else 0
