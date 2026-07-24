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
