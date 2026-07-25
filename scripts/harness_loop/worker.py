"""이슈 1개를 처리합니다: worktree를 파고, 새 SDK 세션을 돌리고, 결과를 회수합니다."""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

from .linear import Issue

log = logging.getLogger(__name__)

_PR_RE = re.compile(r"^PR:\s*(https://github\.com/[^/\s]+/[^/\s]+/pull/\d+)\s*$")

_PROMPT = """무인 워커 세션입니다. Linear 이슈 {identifier}({title})를 처리해 주세요.

- `working-an-issue` skill을 열어 그 순서대로 진행합니다. **PR까지만 갑니다. merge는 하지 마세요.** merge는 land가 따로 합니다.
- **당신이 이 이슈의 orchestrator입니다.** `.claude/agents`에 있는 직군 중 필요한 사람만 골라 맡기세요.
  - **`reviewer`는 반드시 맡깁니다.** 리뷰를 직접 하지 마세요. 구현한 쪽이 리뷰하면 자기가 자기를 채점하는 셈입니다.
  - **나머지는 당신이 고릅니다.** planner, implementer, qa-engineer, langgraph-engineer, llmops-engineer, issue-writer가 있습니다. 전부 쓸 필요도, 혼자 다 할 필요도 없습니다.
  - **누구를 왜 썼는지 PR 본문에 한 줄 남기세요.** 잘 골랐는지는 그 기록으로만 알 수 있습니다.
  - 목록에 없는 직군이 필요하면 만들지 말고 보고하세요. 새 직군은 사람이 승인해야 늘어납니다.
- 무인 구간이라 `autonomous-run` rule을 적용합니다. 스스로 통과시킨 승인 게이트는 이슈 폴더 `decisions.md`에 남깁니다.
{branch_block}
{linear_block}
- **아티팩트를 반드시 남깁니다.** 팀원이 코드를 안 열고도 이 이슈가 무엇을 바꿨는지 알게 하는 산출물입니다.
  1. `docs/issues/{folder}/artifact.html`에 **자기완결 HTML 한 장**을 씁니다. CSS·JS를 전부 인라인하고 외부 호스트를 참조하지 않습니다(CSP가 막습니다). 이 파일이 원본이고 **PR에 같이 커밋합니다** — URL이 만료돼도 남아야 하기 때문입니다.
  2. 그 파일을 `Artifact` 툴로 publish 하고 URL을 PR 본문에 적습니다. 툴이 없거나 실패하면 **파일만 커밋하고 PR 본문에 "아티팩트 publish 실패"라고 적습니다.** 파일이 우선입니다.
  3. publish한 아티팩트는 **비공개로 시작합니다.** PR 본문 끝에 `아티팩트 공유 필요: <url>` 한 줄을 남기세요. 공유 전환은 사람이 합니다.
- codex 리뷰 회차가 끝날 때마다 지적을 원장에 append 하세요. 커밋은 하지 마세요. land가 합니다.
  경로: {ledger}
  행: `| YYYY-MM-DD | {identifier} | PR번호 | 파일 | P1/P2/P3 | 클래스 | 증상 한 줄 |`
  P3도 남깁니다. 병합을 안 막을 뿐이지 재발 관측 대상은 같습니다.
- 끝나면 마지막 메시지의 마지막 줄을 정확히 `PR: <url>` 로 끝내세요. 실패했으면 `FAILED: <사유>` 로 끝내세요.
"""

_BRANCH_NEW = """- 이 worktree는 detach 상태입니다. `git checkout dev`가 안 됩니다. **`git checkout -b <type>/app-{number}/<slug> origin/dev`**로 브랜치를 만드세요."""

_BRANCH_RESUME = """- **이어받는 작업입니다.** 이 worktree는 이미 브랜치 `{branch}` 위에 있습니다. 새로 브랜치를 파지 마세요.
  먼저 `git log --oneline origin/dev..HEAD`와 `docs/issues/`의 spec·plan을 읽고 **어디까지 됐는지 파악한 뒤 이어서** 진행하세요. 이미 된 것을 다시 하지 않습니다.
  - **설계는 사람이 이미 봤습니다.** plan.md가 있으면 `planner`를 부르지 말고 그 계획대로 갑니다. 로스터는 `implementer` + `reviewer`가 기본이고, 경로에 걸리면 도메인 전문가(qa·langgraph·llmops)를 더합니다.
  - 계획과 다르게 가야 할 근거를 찾으면 **고치기 전에 PR 본문에 무엇이 왜 달랐는지 적으세요.** 사람이 승인한 계획을 말없이 바꾸지 않습니다."""

_LINEAR_BLOCK_WORKER = """- Linear 상태 전이와 다섯 순간 댓글은 이렇게 합니다.
  **세션에 Linear 도구가 보이면 그것을 쓰세요**(계정 OAuth).
  없으면 `uv run python -m scripts.harness_loop.linear show|comment|set-state {identifier} …` CLI를 씁니다(LINEAR_API_KEY가 필요합니다).
  둘 다 안 되면 남길 내용을 PR 본문에 담으세요. 착수와 마무리를 맡은 세션이 대신 남깁니다.
  - **실패로 손을 뗄 때 Todo 복귀는 하지 마세요 — 드라이버가 합니다.** 복귀가 두 곳에서 일어나면 다른 run의 선점을 밟습니다."""

_LINEAR_BLOCK_NONE = """- **Linear를 만지지 마세요.** 상태 전이와 다섯 순간 댓글은 바깥 세션이 처리합니다.
  설계를 정한 것, 설계와 달라진 것, 막힌 것을 전부 PR 본문에 담으세요."""


@dataclass
class RunResult:
    issue: Issue
    ok: bool
    pr_url: str | None
    detail: str


def worktree_path(repo_root: Path, identifier: str, attempt: int) -> Path:
    """시도당 새 worktree — `<이슈>-try-<NN>` 일련번호로 실패 보존분과 재시도를 분리합니다."""
    return repo_root.parent / "harness-loop" / f"{identifier.lower()}-try-{attempt:02d}"


def next_attempt(repo_root: Path, identifier: str) -> int:
    attempt = 1
    while worktree_path(repo_root, identifier, attempt).exists():
        attempt += 1
    return attempt


def build_prompt(
    issue: Issue,
    repo_root: Path,
    linear_in_worker: bool = True,
    branch: str | None = None,
) -> str:
    """linear_in_worker=False면 워커에게 Linear 접근을 금지합니다 — run-one(전후는 바깥
    세션이 담당)의 무접촉 계약이 워커 안에서 깨지지 않게 하기 위해서입니다.

    branch가 있으면 사람이 만들다 만 브랜치를 이어받는 프롬프트가 됩니다.
    """
    linear_block = _LINEAR_BLOCK_WORKER if linear_in_worker else _LINEAR_BLOCK_NONE
    number = issue.identifier.split("-")[1]
    branch_block = (
        _BRANCH_RESUME.format(branch=branch) if branch else _BRANCH_NEW.format(number=number)
    )
    return _PROMPT.format(
        identifier=issue.identifier,
        title=issue.title,
        folder=f"{issue.identifier}-<slug>",
        ledger=repo_root / "harness" / "findings-ledger.md",
        branch_block=branch_block,
        linear_block=linear_block.format(identifier=issue.identifier),
    )


def extract_pr_url(text: str | None) -> str | None:
    """마지막 줄만 봅니다 — 본문 중간의 `PR: <url>`을 집으면 다른 PR을 성공 처리할 수 있습니다."""
    if not text:
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return None
    m = _PR_RE.match(lines[-1])
    return m.group(1) if m else None


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )
    return proc.stdout.strip()


def add_worktree(repo_root: Path, identifier: str, branch: str | None = None) -> Path:
    """branch가 있으면 그 브랜치를 체크아웃해 이어받습니다. 없으면 origin/dev에서 새로 팝니다."""
    path = worktree_path(repo_root, identifier, next_attempt(repo_root, identifier))
    path.parent.mkdir(parents=True, exist_ok=True)
    if branch:
        # 원격에만 있는 브랜치도 받아옵니다. 이미 로컬에 있으면 fetch가 최신으로 맞춥니다
        _git(repo_root, "fetch", "origin", branch)
        _git(repo_root, "worktree", "add", str(path), branch)
    else:
        _git(repo_root, "fetch", "origin", "dev")
        _git(repo_root, "worktree", "add", "--detach", str(path), "origin/dev")
    if not (path / ".git").exists():
        # 생성 검증 — 깨진 worktree에 세션(과금)을 태우지 않습니다
        raise RuntimeError(f"worktree 생성 검증 실패: {path}")
    return path


def remove_worktree(repo_root: Path, path: Path) -> None:
    _git(repo_root, "worktree", "remove", "--force", str(path))


def _pr_url_from_branch(worktree: Path, identifier: str) -> str | None:
    """PR 성공 판정 — 그 이슈의 브랜치에 dev 대상 PR이 있는지 확인합니다.

    브랜치가 **처리 중인 이슈의 것**인지도 봅니다. 워커가 지시를 어기고 다른 번호로
    브랜치를 파면 land가 브랜치명에서 그 번호를 뽑아 엉뚱한 이슈를 Done으로 닫습니다.
    """
    try:
        branch = _git(worktree, "rev-parse", "--abbrev-ref", "HEAD")
        if branch == "HEAD":
            return None
        number = identifier.rsplit("-", 1)[-1]
        if not re.search(rf"\bapp-{number}\b", branch):
            log.warning(
                "%s: 브랜치(%s)가 이 이슈의 것이 아니라 PR로 인정하지 않습니다",
                identifier,
                branch,
            )
            return None
        out = subprocess.run(
            # --base dev: main 등 다른 브랜치 대상 PR을 성공으로 오인하면 land가 못 찾습니다
            [
                "gh",
                "pr",
                "list",
                "--head",
                branch,
                "--base",
                "dev",
                "--json",
                "url",
                "--jq",
                ".[0].url",
            ],
            check=True,
            capture_output=True,
            text=True,
            cwd=worktree,
        ).stdout.strip()
        return out or None
    except Exception:  # gh 부재(FileNotFoundError) 등도 fallback 실패로 취급합니다
        return None


def _log_progress(identifier: str, message: object) -> None:
    """세션이 무엇을 하고 있는지 한 줄씩 로그로 냅니다.

    이게 없으면 최대 1시간 도는 동안 로그에 시작과 끝 두 줄만 남습니다.
    `tail -f`로 봐도 빈 화면이라 멈춘 것과 일하는 것을 구분할 수 없습니다.
    """
    for block in getattr(message, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            first = text.strip().splitlines()[0] if text.strip() else ""
            if first:
                log.info("%s | %s", identifier, first[:160])
            continue
        name = getattr(block, "name", None)
        if name:
            log.info("%s | 도구 %s", identifier, name)


async def run_issue_solo(
    issue: Issue, repo_root: Path, timeout_s: int, branch: str | None = None
) -> RunResult:
    """run-one용 — 워커의 Linear 접근을 금지한 채 실행합니다."""
    return await run_issue(issue, repo_root, timeout_s, linear_in_worker=False, branch=branch)


async def run_issue(
    issue: Issue,
    repo_root: Path,
    timeout_s: int,
    linear_in_worker: bool = True,
    branch: str | None = None,
) -> RunResult:
    try:
        wt = add_worktree(repo_root, issue.identifier, branch)
    except Exception as exc:  # 세션 하나의 실패가 루프를 죽이면 안 됩니다 (OSError 등도 격리)
        return RunResult(issue, False, None, f"worktree 생성 실패: {exc}")
    log.info("%s: worktree %s, 세션 시작", issue.identifier, wt)
    last: ResultMessage | None = None
    try:
        async with asyncio.timeout(timeout_s):
            async for message in query(
                prompt=build_prompt(issue, repo_root, linear_in_worker, branch),
                options=ClaudeAgentOptions(
                    cwd=str(wt),
                    permission_mode="bypassPermissions",
                    model="claude-fable-5",  # orchestrator는 fable — 모델 정책 (spec 결정 표)
                ),
            ):
                _log_progress(issue.identifier, message)
                if isinstance(message, ResultMessage):
                    last = message
    except TimeoutError:
        return RunResult(issue, False, None, f"{timeout_s}s 타임아웃 — worktree 보존: {wt}")
    except Exception as exc:  # 세션 하나의 실패가 루프를 죽이면 안 됩니다
        return RunResult(issue, False, None, f"세션 예외: {exc!r} — worktree 보존: {wt}")

    if last is None or last.is_error:
        detail = (
            f"세션 에러({last.subtype if last else '결과 없음'}): {last.errors if last else ''}"
        )
        return RunResult(issue, False, None, f"{detail} — worktree 보존: {wt}")

    # 성공 판정은 gh 브랜치 조회(사실)로만 합니다. 세션이 보고한 URL은 다른 저장소·브랜치의
    # PR일 수 있어 검증 불가면 실패 detail의 참고 정보로만 남깁니다
    pr_url = _pr_url_from_branch(wt, issue.identifier)
    if pr_url is None:
        claimed = extract_pr_url(last.result)
        hint = f" (세션 주장: {claimed} — 검증 불가)" if claimed else ""
        return RunResult(
            issue, False, None, f"PR을 확인하지 못했습니다{hint} — worktree 보존: {wt}"
        )

    detail = f"{last.num_turns} turns, ${last.total_cost_usd}"
    try:
        remove_worktree(repo_root, wt)
    except Exception as exc:  # 정리 실패도 세션 실패로 루프를 죽이면 안 됩니다
        log.warning("%s: worktree 정리 실패 — 보존: %s (%r)", issue.identifier, wt, exc)
        detail = f"{detail}, worktree 정리 실패 — 보존: {wt}"
    return RunResult(issue, True, pr_url, detail)
