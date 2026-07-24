# APP-151 바깥 루프 구현 계획

> **For agentic workers:** 이 문서를 태스크 단위로 실행할 때는 superpowers:subagent-driven-development
> 또는 superpowers:executing-plans를 씁니다. 워커 세션도 마찬가지로 **로스터에서 필요한 직군을
> 선발**해 위임합니다 — 근거는 [전문가 로스터 ADR](../../decisions/2026-07-25-specialist-roster.md).
> (이 문단은 원래 "워커는 orchestrator 단독"이었고, APP-167에서 되돌렸습니다.)
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Linear Todo 큐를 무인으로 소진하는 드라이버(`work`)와, 리뷰 통과 PR을 자동으로 내리는 별개의 merge flow(`land`)를 만듭니다 (하네스 편집 PR만 사람 확인).

**Architecture:** `scripts/harness_loop/` 패키지. `linear.py`(GraphQL 헬퍼, 드라이버·세션 공용 CLI) →
`worker.py`(이슈 1개 = worktree 1개 = SDK `query()` 세션 1개) → `__main__.py`(work 루프·run 리포트)
→ `land.py`(merge·Done·원장 커밋). 원장은 `harness/findings-ledger.md`에 세션이 append만 하고
커밋은 land가 합니다. 상세 결정과 근거는 [spec.md](spec.md).

**Tech Stack:** Python 3.12, claude-agent-sdk, httpx(이미 dev 의존성), gh CLI, git worktree.

## Global Constraints

- 검사 4종 전부 통과: `uv run ruff check .` · `uv run mypy` · `uv run lint-imports --cache-dir .cache/import-linter` · `uv run pytest` (**pytest는 2회 연속**)
- 커밋 제목은 `<type>(scope): 한글 명사형`, Linear 키 금지 (`committing` skill)
- 식별자(파일명·브랜치)는 영어만, 코드 주석·docstring은 한국어 존댓말
- Linear 쿼리는 **state `Todo`만** — Backlog에 절대 손대지 않습니다
- 원장 행 형식: `| 날짜 | 이슈 | PR | 파일 | 등급 | 클래스 | 증상 |`

## 작업 순서

```mermaid
flowchart LR
    T1["Task 1<br/>의존성·스캐폴드"] --> T2["Task 2<br/>linear.py"]
    T2 --> T3["Task 3<br/>worker.py"]
    T3 --> T4["Task 4<br/>work 루프"]
    T2 --> T5["Task 5<br/>land.py"]
    T4 --> T6["Task 6<br/>문서·최종 검사"]
    T5 --> T6
```

---

### Task 1: 의존성·스캐폴드

**Files:**
- Modify: `pyproject.toml` (dev 그룹, mypy files, ruff per-file-ignores)
- Create: `scripts/harness_loop/__init__.py`
- Create: `harness/findings-ledger.md`
- Modify: `.env.example`

**Interfaces:**
- Produces: `claude_agent_sdk` import 가능, `harness/findings-ledger.md` 헤더 존재

- [ ] **Step 1: claude-agent-sdk 추가**

```bash
uv add --group dev claude-agent-sdk
```

- [ ] **Step 2: pyproject.toml 설정 확장**

`[tool.mypy]`의 `files`를 `["src", "tests", "scripts"]`로 바꿉니다.
`[tool.ruff.lint.per-file-ignores]`에 추가:

```toml
"scripts/harness_loop/**" = [
    "S603",                      # subprocess 인자는 코드가 구성합니다 (셸 미사용)
    "S607",                      # git·gh·uv는 PATH로 찾습니다
]
```

- [ ] **Step 3: 스캐폴드 생성**

`scripts/harness_loop/__init__.py`:

```python
"""하네스 바깥 루프 — Linear Todo 큐를 무인으로 소진하는 드라이버입니다.

실행: `uv run python -m scripts.harness_loop work` (무인, 큐→PR)
      `uv run python -m scripts.harness_loop land` (merge flow — 리뷰 통과 PR 자동, 하네스 PR만 사람 확인)
설계: docs/issues/APP-151-self-improving-harness-loop/spec.md
"""
```

`harness/findings-ledger.md`:

```markdown
# findings 원장

codex 리뷰 지적을 누적합니다. **append만 하고 규칙화하지 않습니다** — 같은 클래스가
3회 재발하면 그때 정원사 이슈를 팝니다. 커밋은 `harness_loop land`가 dev에 chore로 남깁니다.

| 날짜 | 이슈 | PR | 파일 | 등급 | 클래스 | 증상 |
|---|---|---|---|---|---|---|
```

`.env.example` 끝에 추가:

```bash
# 하네스 바깥 루프 (scripts/harness_loop) — Linear personal API key
LINEAR_API_KEY=
```

- [ ] **Step 4: 기존 검사가 여전히 통과하는지 확인**

Run: `uv run ruff check . && uv run mypy`
Expected: 통과. `scripts/register_prompts.py`가 strict에 걸리면 해당 파일만 타입을 보강합니다.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock scripts/harness_loop/__init__.py harness/findings-ledger.md .env.example
git commit -m "chore(harness): 바깥 루프 스캐폴드와 claude-agent-sdk 의존성 추가"
```

---

### Task 2: linear.py — GraphQL 헬퍼 + CLI

**Files:**
- Create: `scripts/harness_loop/linear.py`
- Test: `tests/harness_loop/test_linear.py` (+ 빈 `tests/harness_loop/__init__.py`)

**Interfaces:**
- Produces:
  - `Issue` dataclass: `id: str, identifier: str, title: str, description: str, priority: int, state: str, created_at: str`
  - `LinearClient(api_key: str | None = None, transport: httpx.BaseTransport | None = None)`
    - `.todo_issues(label: str = "heymoa-ai") -> list[Issue]` — Todo만, 우선순위(Urgent 먼저)→오래된 순
    - `.set_state(identifier: str, state_name: str) -> None`
    - `.comment(identifier: str, body: str) -> None`
    - `.show(identifier: str) -> Issue`
  - CLI: `uv run python -m scripts.harness_loop.linear todo-list | show APP-N | comment APP-N "<본문>" | set-state APP-N "<상태>"`

- [ ] **Step 1: 실패하는 테스트 작성**

`tests/harness_loop/test_linear.py`:

```python
"""LinearClient의 GraphQL 파싱·정렬·식별자 해석을 검증합니다. 네트워크는 MockTransport로 대체합니다."""

import json
from typing import Any

import httpx

from scripts.harness_loop.linear import Issue, LinearClient


def _transport(payloads: list[dict[str, Any]]) -> httpx.MockTransport:
    """호출 순서대로 payload를 돌려주는 가짜 Linear 서버입니다."""
    calls = iter(payloads)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=next(calls))

    return httpx.MockTransport(handler)


def _issue_node(num: int, priority: int, created: str, state: str = "Todo") -> dict[str, Any]:
    return {
        "id": f"uuid-{num}",
        "identifier": f"APP-{num}",
        "title": f"이슈 {num}",
        "description": "본문",
        "priority": priority,
        "createdAt": created,
        "state": {"name": state},
    }


def test_todo_issues는_우선순위_먼저_같으면_오래된_순() -> None:
    payload = {"data": {"issues": {"nodes": [
        _issue_node(1, 0, "2026-07-01"),   # priority 0(None)은 맨 뒤
        _issue_node(2, 1, "2026-07-03"),   # Urgent
        _issue_node(3, 3, "2026-07-02"),
        _issue_node(4, 3, "2026-07-01"),
    ]}}}
    client = LinearClient(api_key="k", transport=_transport([payload]))
    got = [i.identifier for i in client.todo_issues()]
    assert got == ["APP-2", "APP-4", "APP-3", "APP-1"]


def test_todo_issues_필터가_Todo와_라벨을_고정한다() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content))
        return httpx.Response(200, json={"data": {"issues": {"nodes": []}}})

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    client.todo_issues()
    variables = captured[0]["variables"]
    assert variables["filter"]["state"]["name"]["eq"] == "Todo"
    assert variables["filter"]["labels"]["name"]["eq"] == "heymoa-ai"


def test_set_state는_식별자를_uuid와_stateId로_푼다() -> None:
    resolve = {"data": {"issues": {"nodes": [{
        **_issue_node(151, 0, "2026-07-01"),
        "team": {"states": {"nodes": [
            {"id": "st-todo", "name": "Todo"},
            {"id": "st-done", "name": "Done"},
        ]}},
    }]}}}
    update = {"data": {"issueUpdate": {"success": True}}}
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        return httpx.Response(200, json=resolve if "issues(" in body["query"] else update)

    client = LinearClient(api_key="k", transport=httpx.MockTransport(handler))
    client.set_state("APP-151", "Done")
    assert captured[-1]["variables"] == {"id": "uuid-151", "stateId": "st-done"}
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/harness_loop/test_linear.py -v`
Expected: FAIL — `ModuleNotFoundError: scripts.harness_loop.linear`

- [ ] **Step 3: 구현**

`scripts/harness_loop/linear.py`:

```python
"""Linear GraphQL 헬퍼입니다. 드라이버와 워커 세션(Bash CLI)이 같은 경로로 씁니다.

세션에서: `uv run python -m scripts.harness_loop.linear comment APP-151 "<본문>"`
키는 `.env`의 LINEAR_API_KEY를 읽습니다.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass
from typing import Any

import httpx
from dotenv import load_dotenv

API_URL = "https://api.linear.app/graphql"

_ISSUES_QUERY = """
query Issues($filter: IssueFilter!) {
  issues(filter: $filter, first: 50) {
    nodes {
      id identifier title description priority createdAt
      state { name }
      team { states { nodes { id name } } }
    }
  }
}
"""

_UPDATE_MUTATION = """
mutation Update($id: String!, $stateId: String!) {
  issueUpdate(id: $id, input: { stateId: $stateId }) { success }
}
"""

_COMMENT_MUTATION = """
mutation Comment($id: String!, $body: String!) {
  commentCreate(input: { issueId: $id, body: $body }) { success }
}
"""


@dataclass
class Issue:
    id: str
    identifier: str
    title: str
    description: str
    priority: int
    state: str
    created_at: str


class LinearError(RuntimeError):
    """Linear API가 에러를 돌려줬습니다."""


class LinearClient:
    def __init__(self, api_key: str | None = None, transport: httpx.BaseTransport | None = None):
        if api_key is None:
            load_dotenv()
            api_key = os.environ.get("LINEAR_API_KEY", "")
        if not api_key:
            raise LinearError("LINEAR_API_KEY가 없습니다. .env를 확인해 주세요.")
        self._http = httpx.Client(
            transport=transport,
            headers={"Authorization": api_key, "Content-Type": "application/json"},
            timeout=30.0,
        )

    def _gql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        resp = self._http.post(API_URL, json={"query": query, "variables": variables})
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        if data.get("errors"):
            raise LinearError(str(data["errors"]))
        result: dict[str, Any] = data["data"]
        return result

    @staticmethod
    def _parse(node: dict[str, Any]) -> Issue:
        return Issue(
            id=node["id"],
            identifier=node["identifier"],
            title=node["title"],
            description=node.get("description") or "",
            priority=node["priority"],
            state=node["state"]["name"],
            created_at=node["createdAt"],
        )

    def todo_issues(self, label: str = "heymoa-ai") -> list[Issue]:
        """Todo 상태만 집습니다 — Backlog는 쿼리 자체가 배제합니다."""
        data = self._gql(_ISSUES_QUERY, {"filter": {
            "labels": {"name": {"eq": label}},
            "state": {"name": {"eq": "Todo"}},
        }})
        issues = [self._parse(n) for n in data["issues"]["nodes"]]
        # priority: 1=Urgent … 4=Low, 0=None은 맨 뒤로
        return sorted(issues, key=lambda i: (i.priority or 5, i.created_at))

    def _resolve(self, identifier: str) -> dict[str, Any]:
        team_key, _, number = identifier.partition("-")
        data = self._gql(_ISSUES_QUERY, {"filter": {
            "team": {"key": {"eq": team_key}},
            "number": {"eq": int(number)},
        }})
        nodes = data["issues"]["nodes"]
        if not nodes:
            raise LinearError(f"{identifier} 이슈를 찾지 못했습니다.")
        node: dict[str, Any] = nodes[0]
        return node

    def show(self, identifier: str) -> Issue:
        return self._parse(self._resolve(identifier))

    def set_state(self, identifier: str, state_name: str) -> None:
        node = self._resolve(identifier)
        states = {s["name"]: s["id"] for s in node["team"]["states"]["nodes"]}
        if state_name not in states:
            raise LinearError(f"상태 '{state_name}'가 없습니다. 가능: {sorted(states)}")
        self._gql(_UPDATE_MUTATION, {"id": node["id"], "stateId": states[state_name]})

    def comment(self, identifier: str, body: str) -> None:
        node = self._resolve(identifier)
        self._gql(_COMMENT_MUTATION, {"id": node["id"], "body": body})


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="harness_loop.linear", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("todo-list")
    p = sub.add_parser("show")
    p.add_argument("identifier")
    p = sub.add_parser("comment")
    p.add_argument("identifier")
    p.add_argument("body")
    p = sub.add_parser("set-state")
    p.add_argument("identifier")
    p.add_argument("state")
    args = parser.parse_args(argv)

    client = LinearClient()
    if args.cmd == "todo-list":
        for issue in client.todo_issues():
            print(f"{issue.identifier}\tP{issue.priority}\t{issue.title}")
    elif args.cmd == "show":
        issue = client.show(args.identifier)
        print(f"{issue.identifier} [{issue.state}] {issue.title}\n\n{issue.description}")
    elif args.cmd == "comment":
        client.comment(args.identifier, args.body)
        print("댓글을 남겼습니다.")
    elif args.cmd == "set-state":
        client.set_state(args.identifier, args.state)
        print(f"{args.identifier} → {args.state}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

`tests/harness_loop/__init__.py`는 빈 파일로 만듭니다.

- [ ] **Step 4: 통과 확인**

Run: `uv run pytest tests/harness_loop/test_linear.py -v`
Expected: PASS 3건

- [ ] **Step 5: Commit**

```bash
git add scripts/harness_loop/linear.py tests/harness_loop/
git commit -m "feat(harness): Linear GraphQL 헬퍼와 세션 공용 CLI 추가"
```

---

### Task 3: worker.py — 이슈 1개 실행

**Files:**
- Create: `scripts/harness_loop/worker.py`
- Test: `tests/harness_loop/test_worker.py`

**Interfaces:**
- Consumes: `Issue` (Task 2)
- Produces:
  - `RunResult` dataclass: `issue: Issue, ok: bool, pr_url: str | None, detail: str`
  - `build_prompt(issue: Issue, repo_root: Path) -> str`
  - `extract_pr_url(text: str) -> str | None`
  - `async run_issue(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult`
  - `worktree_path(repo_root: Path, identifier: str, attempt: int) -> Path` — `<repo부모>/harness-loop/<identifier소문자>-try-<NN>` (시도당 새 worktree)
  - `next_attempt(repo_root: Path, identifier: str) -> int` — 보존된 이전 시도 옆 다음 일련번호

- [ ] **Step 1: 실패하는 테스트 작성**

`tests/harness_loop/test_worker.py`:

```python
"""워커의 프롬프트 구성·PR URL 추출·실패 경로를 검증합니다. SDK 세션은 가짜로 대체합니다."""

from pathlib import Path

from scripts.harness_loop.linear import Issue
from scripts.harness_loop.worker import build_prompt, extract_pr_url


def _issue() -> Issue:
    return Issue(
        id="uuid-9", identifier="APP-9", title="테스트 이슈", description="본문",
        priority=3, state="Todo", created_at="2026-07-01",
    )


def test_프롬프트에_필수_지시가_전부_들어간다() -> None:
    prompt = build_prompt(_issue(), Path("/repo"))
    assert "APP-9" in prompt
    assert "working-an-issue" in prompt
    assert "autonomous-run" in prompt
    assert "origin/dev" in prompt                      # 브랜치 보정
    assert "merge는 하지" in prompt                     # merge 금지
    assert "/repo/harness/findings-ledger.md" in prompt  # 원장 절대 경로
    assert "scripts.harness_loop.linear" in prompt       # 헬퍼 CLI


def test_PR_URL을_마지막_줄에서_뽑는다() -> None:
    text = "작업을 마쳤습니다.\nPR: https://github.com/o/r/pull/42"
    assert extract_pr_url(text) == "https://github.com/o/r/pull/42"
    assert extract_pr_url("FAILED: 테스트가 깨졌습니다") is None
    assert extract_pr_url(None) is None


def test_worktree는_시도당_일련번호로_네이밍된다(tmp_path: Path) -> None:
    from scripts.harness_loop.worker import next_attempt, worktree_path

    repo = tmp_path / "repo"
    assert worktree_path(repo, "APP-9", 1).name == "app-9-try-01"
    assert worktree_path(repo, "APP-9", 1).parent == tmp_path / "harness-loop"

    (tmp_path / "harness-loop" / "app-9-try-01").mkdir(parents=True)
    (tmp_path / "harness-loop" / "app-9-try-02").mkdir()
    assert next_attempt(repo, "APP-9") == 3          # 보존된 실패 옆 다음 번호
    assert next_attempt(repo, "APP-10") == 1
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/harness_loop/test_worker.py -v`
Expected: FAIL — 모듈 없음

- [ ] **Step 3: 구현**

`scripts/harness_loop/worker.py`:

```python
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

_PR_RE = re.compile(r"PR:\s*(https://github\.com/\S+)")

_PROMPT = """무인 워커 세션입니다. Linear 이슈 {identifier}({title})를 처리해 주세요.

- `working-an-issue` skill을 열어 그 순서대로 진행하되, **PR까지만 갑니다. merge는 하지 않습니다** (별도 land flow가 합니다).
- 무인 구간이므로 `autonomous-run` rule을 적용합니다. 통과시킨 승인 게이트는 이슈 폴더 `decisions.md`에 기록합니다.
- 이 worktree는 detach 상태입니다. `git checkout dev` 대신 **`git checkout -b <type>/app-{number}/<slug> origin/dev`**로 브랜치를 만드세요.
- Linear 상태 전이·댓글은 이 CLI로 합니다 (MCP 없음):
  `uv run python -m scripts.harness_loop.linear show|comment|set-state {identifier} …`
- codex 리뷰 회차가 끝날 때마다 지적을 원장에 append 하세요 (커밋은 하지 마세요 — land가 합니다):
  경로: {ledger}
  행: `| YYYY-MM-DD | {identifier} | PR번호 | 파일 | P1/P2 | 클래스 | 증상 한 줄 |`
- 끝나면 마지막 메시지의 마지막 줄을 정확히 `PR: <url>` 로 끝내세요. 실패했으면 `FAILED: <사유>` 로 끝내세요.
"""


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


def build_prompt(issue: Issue, repo_root: Path) -> str:
    return _PROMPT.format(
        identifier=issue.identifier,
        title=issue.title,
        number=issue.identifier.split("-")[1],
        ledger=repo_root / "harness" / "findings-ledger.md",
    )


def extract_pr_url(text: str | None) -> str | None:
    if not text:
        return None
    m = _PR_RE.search(text)
    return m.group(1) if m else None


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )
    return proc.stdout.strip()


def add_worktree(repo_root: Path, identifier: str) -> Path:
    path = worktree_path(repo_root, identifier, next_attempt(repo_root, identifier))
    path.parent.mkdir(parents=True, exist_ok=True)
    _git(repo_root, "fetch", "origin", "dev")
    _git(repo_root, "worktree", "add", "--detach", str(path), "origin/dev")
    if not (path / ".git").exists():
        # 생성 검증 — 깨진 worktree에 세션(과금)을 태우지 않습니다
        raise RuntimeError(f"worktree 생성 검증 실패: {path}")
    return path


def remove_worktree(repo_root: Path, path: Path) -> None:
    _git(repo_root, "worktree", "remove", "--force", str(path))


def _pr_url_from_branch(worktree: Path) -> str | None:
    """세션이 마지막 줄 규약을 어겼을 때의 대비 — 브랜치명으로 PR을 찾습니다."""
    try:
        branch = _git(worktree, "rev-parse", "--abbrev-ref", "HEAD")
        if branch == "HEAD":
            return None
        out = subprocess.run(
            ["gh", "pr", "list", "--head", branch, "--json", "url", "--jq", ".[0].url"],
            check=True, capture_output=True, text=True, cwd=worktree,
        ).stdout.strip()
        return out or None
    except subprocess.CalledProcessError:
        return None


async def run_issue(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
    wt = add_worktree(repo_root, issue.identifier)
    log.info("%s: worktree %s, 세션 시작", issue.identifier, wt)
    last: ResultMessage | None = None
    try:
        async with asyncio.timeout(timeout_s):
            async for message in query(
                prompt=build_prompt(issue, repo_root),
                options=ClaudeAgentOptions(
                    cwd=str(wt),
                    permission_mode="bypassPermissions",
                    model="claude-fable-5",  # orchestrator는 fable — 모델 정책 (spec 결정 표)
                ),
            ):
                if isinstance(message, ResultMessage):
                    last = message
    except TimeoutError:
        return RunResult(issue, False, None, f"{timeout_s}s 타임아웃 — worktree 보존: {wt}")
    except Exception as exc:  # 세션 하나의 실패가 루프를 죽이면 안 됩니다
        return RunResult(issue, False, None, f"세션 예외: {exc!r} — worktree 보존: {wt}")

    if last is None or last.is_error:
        detail = f"세션 에러({last.subtype if last else '결과 없음'}): {last.errors if last else ''}"
        return RunResult(issue, False, None, f"{detail} — worktree 보존: {wt}")

    pr_url = extract_pr_url(last.result) or _pr_url_from_branch(wt)
    if pr_url is None:
        return RunResult(issue, False, None, f"PR을 찾지 못했습니다 — worktree 보존: {wt}")
    remove_worktree(repo_root, wt)
    return RunResult(issue, True, pr_url, f"{last.num_turns} turns, ${last.total_cost_usd}")
```

- [ ] **Step 4: 통과 확인**

Run: `uv run pytest tests/harness_loop/test_worker.py -v`
Expected: PASS 2건

- [ ] **Step 5: Commit**

```bash
git add scripts/harness_loop/worker.py tests/harness_loop/test_worker.py
git commit -m "feat(harness): 이슈 1개를 worktree·새 세션으로 처리하는 워커 추가"
```

---

### Task 4: __main__.py — work 루프·실패 처리·run 리포트

**Files:**
- Create: `scripts/harness_loop/__main__.py`
- Test: `tests/harness_loop/test_main.py`

**Interfaces:**
- Consumes: `LinearClient.todo_issues/set_state/comment` (Task 2), `run_issue`, `RunResult` (Task 3)
- Produces: `async work(client, repo_root, limit, timeout_s, runner) -> list[RunResult]` —
  `runner`는 테스트 주입용(기본 `run_issue`). CLI `work [--limit N] [--timeout S]`, `land <PR…>`(Task 5에서 배선)

- [ ] **Step 1: 실패하는 테스트 작성**

`tests/harness_loop/test_main.py`:

```python
"""work 루프의 큐 소진·실패 격리(skip)·Todo 복귀를 검증합니다."""

from pathlib import Path
from typing import Any

from scripts.harness_loop.__main__ import work
from scripts.harness_loop.linear import Issue
from scripts.harness_loop.worker import RunResult


def _issue(num: int) -> Issue:
    return Issue(
        id=f"uuid-{num}", identifier=f"APP-{num}", title=f"이슈 {num}", description="",
        priority=3, state="Todo", created_at=f"2026-07-0{num}",
    )


class FakeLinear:
    """호출마다 큐를 재조회하는 드라이버 동작을 흉내 냅니다."""

    def __init__(self, queue: list[Issue]):
        self.queue = queue
        self.states: list[tuple[str, str]] = []
        self.comments: list[tuple[str, str]] = []

    def todo_issues(self, label: str = "heymoa-ai") -> list[Issue]:
        return list(self.queue)

    def set_state(self, identifier: str, state: str) -> None:
        self.states.append((identifier, state))

    def comment(self, identifier: str, body: str) -> None:
        self.comments.append((identifier, body))


async def test_큐를_소진하고_성공한_이슈는_큐에서_빠진다() -> None:
    fake = FakeLinear([_issue(1), _issue(2)])

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, f"https://github.com/o/r/pull/{issue.identifier}", "")

    results = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert [r.issue.identifier for r in results] == ["APP-1", "APP-2"]
    assert all(r.ok for r in results)


async def test_실패한_이슈는_Todo로_복귀하고_같은_run에서_재선택되지_않는다() -> None:
    fake = FakeLinear([_issue(1), _issue(2)])
    attempted: list[str] = []

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        attempted.append(issue.identifier)
        if issue.identifier == "APP-1":
            return RunResult(issue, False, None, "실패 사유")
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, "https://github.com/o/r/pull/2", "")

    results = await work(fake, Path("/repo"), limit=10, timeout_s=1, runner=runner)
    assert attempted == ["APP-1", "APP-2"]          # APP-1을 다시 집지 않습니다
    assert ("APP-1", "Todo") in fake.states          # 상태 복귀
    assert fake.comments and fake.comments[0][0] == "APP-1"  # ④ 댓글


async def test_limit이_반복_횟수를_막는다() -> None:
    fake = FakeLinear([_issue(1), _issue(2)])

    async def runner(issue: Issue, repo_root: Path, timeout_s: int) -> RunResult:
        fake.queue = [i for i in fake.queue if i.identifier != issue.identifier]
        return RunResult(issue, True, "https://github.com/o/r/pull/1", "")

    results = await work(fake, Path("/repo"), limit=1, timeout_s=1, runner=runner)
    assert len(results) == 1
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/harness_loop/test_main.py -v`
Expected: FAIL — 모듈 없음

- [ ] **Step 3: 구현**

`scripts/harness_loop/__main__.py`:

```python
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
from .worker import RunResult, run_issue

log = logging.getLogger("harness_loop")

Runner = Callable[[Issue, Path, int], Awaitable[RunResult]]


class LinearPort(Protocol):
    """work 루프가 쓰는 Linear 동작 — 테스트에서 가짜로 대체합니다."""

    def todo_issues(self, label: str = "heymoa-ai") -> list[Issue]: ...
    def set_state(self, identifier: str, state: str) -> None: ...
    def comment(self, identifier: str, body: str) -> None: ...


async def work(
    client: LinearPort,
    repo_root: Path,
    limit: int,
    timeout_s: int,
    runner: Runner = run_issue,
) -> list[RunResult]:
    """Todo 큐를 소진합니다. 실패한 이슈는 skip 목록에 넣고 Todo로 되돌립니다."""
    results: list[RunResult] = []
    skipped: set[str] = set()
    while len(results) < limit:
        queue = [i for i in client.todo_issues() if i.identifier not in skipped]
        if not queue:
            log.info("Todo 큐가 비었습니다 — 종료합니다.")
            break
        issue = queue[0]
        log.info("=== %s: %s ===", issue.identifier, issue.title)
        result = await runner(issue, repo_root, timeout_s)
        results.append(result)
        if not result.ok:
            skipped.add(issue.identifier)
            try:
                client.set_state(issue.identifier, "Todo")
                client.comment(
                    issue.identifier,
                    "무인 루프가 이 이슈에서 손을 뗐습니다.\n\n"
                    f"막힌 것: {result.detail}\n\n다음 run 전에 확인이 필요합니다.",
                )
            except Exception:  # Linear 복구 실패가 루프를 죽이면 안 됩니다
                log.exception("%s: Linear 복구 실패", issue.identifier)
        log.info("%s → %s", issue.identifier, result.pr_url or result.detail)
    return results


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
    p = sub.add_parser("work", help="Todo 큐를 무인으로 소진합니다 (큐→PR)")
    p.add_argument("--limit", type=int, default=100, help="이번 run 최대 이슈 수")
    p.add_argument("--timeout", type=int, default=3600, help="이슈당 세션 타임아웃(초)")
    p = sub.add_parser("land", help="리뷰 통과한 PR을 내립니다 (merge→Done→원장 커밋)")
    p.add_argument("prs", nargs="*", type=int, help="merge할 PR 번호 (생략 시 자동 발견)")
    args = parser.parse_args(argv)

    # Claude 인증은 계정 credential(claude CLI 로그인)만 씁니다 — API key가 있으면
    # SDK가 그걸 집어가므로 여기서 제거해 강제합니다 (spec 결정 표)
    os.environ.pop("ANTHROPIC_API_KEY", None)

    repo_root = Path(__file__).resolve().parents[2]
    logfile = _setup_logging(repo_root)
    log.info("로그: %s", logfile)

    if args.cmd == "work":
        results = asyncio.run(work(LinearClient(), repo_root, args.limit, args.timeout))
        print(_report(results))
        return 0 if all(r.ok for r in results) else 1
    from .land import land  # gh CLI가 없는 환경에서 work만 쓸 수 있게 지연 import

    return land(LinearClient(), repo_root, args.prs)


if __name__ == "__main__":
    sys.exit(main())
```

주의: Task 5 전까지는 `.land` import 줄이 깨지므로, **이 Task에서는 `from .land import land` 두 줄을
`raise SystemExit("land는 Task 5에서 구현됩니다")`로 임시 대체**하고 Task 5에서 되돌립니다.

- [ ] **Step 4: 통과 확인**

Run: `uv run pytest tests/harness_loop/ -v`
Expected: PASS (test_main 3건 포함)

- [ ] **Step 5: Commit**

```bash
git add scripts/harness_loop/__main__.py tests/harness_loop/test_main.py
git commit -m "feat(harness): work 루프와 실패 격리·run 리포트 추가"
```

---

### Task 5: land.py — merge·Done·원장 커밋

**Files:**
- Create: `scripts/harness_loop/land.py`
- Modify: `scripts/harness_loop/__main__.py` (임시 SystemExit를 실제 import로)
- Test: `tests/harness_loop/test_land.py`

**Interfaces:**
- Consumes: `LinearPort` (Task 4), gh CLI
- Produces: `land(client, repo_root, prs: list[int]) -> int` — prs가 비면 리뷰 통과 PR 자동 발견(`discover_reviewed_prs`), 하네스 편집 PR은 번호 명시 실행에서만 재확인 후 merge,
  `pr_touches_harness(files: list[str]) -> bool`, `identifier_from_branch(branch: str) -> str | None`

- [ ] **Step 1: 실패하는 테스트 작성**

`tests/harness_loop/test_land.py`:

```python
"""land의 순수 판정 로직만 검증합니다 — gh·git 실행은 E2E에서 봅니다."""

from scripts.harness_loop.land import identifier_from_branch, pr_touches_harness


def test_하네스_경로_변경을_감지한다() -> None:
    assert pr_touches_harness(["harness/v002-2026-07-23/rules/a.md"])
    assert pr_touches_harness([".claude/settings.json"])
    assert pr_touches_harness(["CLAUDE.md"])
    assert not pr_touches_harness(["src/heymoa_ai/app.py", "tests/test_a.py"])


def test_브랜치명에서_이슈_식별자를_뽑는다() -> None:
    assert identifier_from_branch("feat/app-151/self-improving") == "APP-151"
    assert identifier_from_branch("fix/app-9/bug") == "APP-9"
    assert identifier_from_branch("main") is None
```

- [ ] **Step 2: 실패 확인**

Run: `uv run pytest tests/harness_loop/test_land.py -v`
Expected: FAIL — 모듈 없음

- [ ] **Step 3: 구현**

`scripts/harness_loop/land.py`:

```python
"""land flow입니다. 사람이 PR 번호를 지정하는 것 자체가 승인 게이트입니다."""

from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path

from .worker import remove_worktree, worktree_path

# LinearPort는 __main__에 있지만 순환을 피해 구조적 타이핑으로 받습니다
from typing import TYPE_CHECKING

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


def land(client: LinearPort, repo_root: Path, prs: list[int]) -> int:
    failed = 0
    for number in prs:
        data = json.loads(_gh(
            "pr", "view", str(number), "--json", "url,title,headRefName,files,body",
            cwd=repo_root,
        ))
        files = [f["path"] for f in data["files"]]
        # 하네스 변경 재확인은 우회 경로를 두지 않습니다 (사람 게이트)
        if pr_touches_harness(files):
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
            for wt in sorted((repo_root.parent / "harness-loop").glob(f"{identifier.lower()}-try-*")):
                remove_worktree(repo_root, wt)
        log.info("PR #%s merge 완료 (%s)", number, identifier or "이슈 미확인")
    _commit_ledger(repo_root)
    return 1 if failed else 0
```

`__main__.py`의 임시 `SystemExit`를 원래 계획대로 되돌립니다:

```python
    from .land import land  # gh CLI가 없는 환경에서 work만 쓸 수 있게 지연 import

    return land(LinearClient(), repo_root, args.prs)
```

- [ ] **Step 4: 통과 확인**

Run: `uv run pytest tests/harness_loop/ -v`
Expected: PASS 전부

- [ ] **Step 5: Commit**

```bash
git add scripts/harness_loop/land.py scripts/harness_loop/__main__.py tests/harness_loop/test_land.py
git commit -m "feat(harness): land flow — squash merge·Linear Done·원장 커밋"
```

---

### Task 6: 문서 한 줄 + 최종 검사

**Files:**
- Modify: `CLAUDE.md` (명령어 블록)

- [ ] **Step 1: 실행 방법 한 줄 문서화**

`CLAUDE.md`의 `## 명령어` 코드 블록 마지막에 추가:

```bash
uv run python -m scripts.harness_loop work   # 무인 루프: Todo 큐→PR (land <PR…>로 merge)
```

- [ ] **Step 2: 검사 4종 + pytest 2회**

```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter
uv run pytest && uv run pytest
```
Expected: 전부 통과. 두 번째 pytest도 통과해야 합니다(상태 누수 확인).

- [ ] **Step 3: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: 바깥 루프 실행 방법 한 줄 추가"
```

---

## E2E 검증 (구현 뒤, 과금 1회)

1. `.env`에 `LINEAR_API_KEY` 설정, `codex`·`gh` 로그인 상태 확인
2. Linear에 작고 안전한 Todo 이슈가 있는지 확인 (없으면 이 검증은 다음 이슈 착수 때로 미룹니다)
3. `uv run python -m scripts.harness_loop work --limit 1 --timeout 3600`
4. run 리포트·로그(`.cache/harness-loop/`)로 확인: 새 세션 실행, Backlog 무접근(로그의 쿼리 필터),
   원장 append, PR 생성
5. 결과를 Linear ⑤ 댓글과 PR 본문에 기록. **한 번만 돌립니다** (`autonomous-run`의 과금 규칙)

## Self-Review 결과

- spec의 결정 표 10건 ↔ Task 1~6에 전부 대응됨 (큐 필터=Task 2, 세션 격리·브랜치 보정·프롬프트=Task 3, 실패 처리·리포트=Task 4, land·하네스 경고·원장 커밋=Task 5, 문서=Task 6)
- placeholder 없음, Task 간 시그니처 일치 확인 (`RunResult`·`LinearPort`·`worktree_path`)
- E2E는 실제 Todo 이슈가 필요해 계획 밖 수동 단계로 분리
