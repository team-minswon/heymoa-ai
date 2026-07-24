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


def land(client: LinearPort, repo_root: Path, prs: list[int], assume_yes: bool = False) -> int:
    failed = 0
    for number in prs:
        try:
            data = json.loads(_gh(
                "pr", "view", str(number), "--json", "url,title,headRefName,files,body",
                cwd=repo_root,
            ))
            files = [f["path"] for f in data["files"]]
            if pr_touches_harness(files) and not assume_yes:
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
            identifier = identifier_from_branch(data["headRefName"])
            if identifier:
                client.set_state(identifier, "Done")
                client.comment(identifier, f"PR: {data['url']}\n\n{data['body']}")
                # 이 이슈의 모든 시도 worktree를 정리합니다 (try-01, try-02, …)
                for wt in sorted(
                    (repo_root.parent / "harness-loop").glob(f"{identifier.lower()}-try-*")
                ):
                    remove_worktree(repo_root, wt)
            log.info("PR #%s merge 완료 (%s)", number, identifier or "이슈 미확인")
        except Exception:  # PR 하나의 실패가 나머지 PR 처리를 막으면 안 됩니다
            log.exception("PR #%s 처리 실패 — 다음 PR로 넘어갑니다", number)
            failed += 1
    _commit_ledger(repo_root)
    return 1 if failed else 0
