"""워커의 프롬프트 구성·PR URL 추출·실패 경로를 검증합니다. SDK 세션은 가짜로 대체합니다."""

from pathlib import Path

import pytest
from scripts.harness_loop.linear import Issue
from scripts.harness_loop.worker import build_prompt, extract_pr_url, run_issue


def _issue() -> Issue:
    return Issue(
        id="uuid-9",
        identifier="APP-9",
        title="테스트 이슈",
        description="본문",
        priority=3,
        state="Todo",
        created_at="2026-07-01",
    )


def test_프롬프트에_필수_지시가_전부_들어간다() -> None:
    prompt = build_prompt(_issue(), Path("/repo"))
    assert "APP-9" in prompt
    assert "working-an-issue" in prompt
    assert "autonomous-run" in prompt
    assert "origin/dev" in prompt  # 브랜치 보정
    assert "merge는 하지" in prompt  # merge 금지
    assert "/repo/harness/findings-ledger.md" in prompt  # 원장 절대 경로
    assert "scripts.harness_loop.linear" in prompt  # 헬퍼 CLI


def test_PR_URL을_마지막_줄에서_뽑는다() -> None:
    text = "작업을 마쳤습니다.\nPR: https://github.com/o/r/pull/42"
    assert extract_pr_url(text) == "https://github.com/o/r/pull/42"
    assert extract_pr_url("FAILED: 테스트가 깨졌습니다") is None
    assert extract_pr_url(None) is None


def test_PR_URL은_본문_중간이_아니라_마지막_줄을_우선한다() -> None:
    text = (
        "PR: https://github.com/o/r/pull/1 을 잠깐 언급합니다.\nPR: https://github.com/o/r/pull/2"
    )
    assert extract_pr_url(text) == "https://github.com/o/r/pull/2"


def test_마지막_줄이_PR_형식이_아니면_None() -> None:
    text = "PR: https://github.com/o/r/pull/1\n작업을 마쳤습니다."
    assert extract_pr_url(text) is None


def test_PR_URL이_pull_경로가_아니면_None() -> None:
    assert extract_pr_url("PR: https://github.com/o/r/issues/42") is None
    assert extract_pr_url("PR: https://github.com/o/r") is None


async def test_worktree_생성_실패는_RunResult_실패로_격리된다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.harness_loop import worker

    def _boom(repo_root: Path, identifier: str) -> Path:
        raise RuntimeError("worktree 생성 검증 실패")

    monkeypatch.setattr(worker, "add_worktree", _boom)
    result = await run_issue(_issue(), tmp_path, timeout_s=10)
    assert result.ok is False
    assert result.pr_url is None
    assert "worktree 생성 실패" in result.detail


def test_worktree는_시도당_일련번호로_네이밍된다(tmp_path: Path) -> None:
    from scripts.harness_loop.worker import next_attempt, worktree_path

    repo = tmp_path / "repo"
    assert worktree_path(repo, "APP-9", 1).name == "app-9-try-01"
    assert worktree_path(repo, "APP-9", 1).parent == tmp_path / "harness-loop"

    (tmp_path / "harness-loop" / "app-9-try-01").mkdir(parents=True)
    (tmp_path / "harness-loop" / "app-9-try-02").mkdir()
    assert next_attempt(repo, "APP-9") == 3  # 보존된 실패 옆 다음 번호
    assert next_attempt(repo, "APP-10") == 1


def test_run_one용_프롬프트는_Linear_접근을_금지한다() -> None:
    prompt = build_prompt(_issue(), Path("/repo"), linear_in_worker=False)
    assert "Linear를 만지지 마세요" in prompt
    assert "scripts.harness_loop.linear" not in prompt

    default = build_prompt(_issue(), Path("/repo"))
    assert "scripts.harness_loop.linear" in default  # 기존 work 경로는 그대로입니다


def test_work_워커는_실패시_Todo_복귀를_드라이버에_맡긴다() -> None:
    # 세션과 드라이버가 둘 다 복귀하면 다른 run의 선점을 밟습니다 — 복귀 소유권을 드라이버로 단일화
    prompt = build_prompt(_issue(), Path("/repo"))
    assert "Todo 복귀는 하지 마세요" in prompt


def test_브랜치를_주면_새로_파지_않고_이어받는_프롬프트가_된다() -> None:
    resume = build_prompt(_issue(), Path("/repo"), branch="feat/app-9/slug")
    assert "이어받는 작업입니다" in resume
    assert "feat/app-9/slug" in resume
    assert "git checkout -b" not in resume  # 새로 파라는 지시가 남으면 브랜치가 갈라집니다

    fresh = build_prompt(_issue(), Path("/repo"))
    assert "git checkout -b" in fresh
    assert "이어받는 작업입니다" not in fresh


def test_아티팩트_지시가_프롬프트에_들어간다() -> None:
    prompt = build_prompt(_issue(), Path("/repo"))
    assert "artifact.html" in prompt
    assert "커밋합니다" in prompt  # URL이 아니라 파일이 원본입니다
    assert "공유 필요" in prompt  # 비공개로 생성되니 사람이 전환해야 합니다


def test_이어받을_때는_그_브랜치로_worktree를_판다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scripts.harness_loop import worker

    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(worker, "_git", lambda repo, *a: calls.append(a) or "")  # type: ignore[func-returns-value]
    # `Path.exists`를 통째로 참으로 만들면 next_attempt의 while이 안 끝납니다. 함수를 갈아끼웁니다
    monkeypatch.setattr(worker, "next_attempt", lambda repo, ident: 1)
    monkeypatch.setattr(worker, "worktree_path", lambda repo, ident, n: tmp_path / "wt")
    (tmp_path / "wt" / ".git").mkdir(parents=True)

    worker.add_worktree(Path("/repo"), "APP-9", branch="feat/app-9/slug")
    assert ("fetch", "origin", "feat/app-9/slug") in calls
    assert any(a[0] == "worktree" and "--detach" not in a for a in calls)

    calls.clear()
    worker.add_worktree(Path("/repo"), "APP-9")
    assert ("fetch", "origin", "dev") in calls
    assert any("--detach" in a for a in calls)  # 새로 팔 때는 detach가 유지됩니다


def test_다른_이슈_번호의_브랜치는_PR로_인정하지_않는다(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from scripts.harness_loop import worker

    monkeypatch.setattr(worker, "_git", lambda *a, **k: "feat/app-999/other")
    assert worker._pr_url_from_branch(Path("/wt"), "APP-151") is None
