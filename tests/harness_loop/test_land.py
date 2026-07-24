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
