"""land의 순수 판정 로직만 검증합니다 — gh·git 실행은 E2E에서 봅니다."""

from scripts.harness_loop.land import (
    build_done_comment,
    identifier_from_branch,
    pr_touches_harness,
)


def test_하네스_경로_변경을_감지한다() -> None:
    assert pr_touches_harness(["harness/v002-2026-07-23/rules/a.md"])
    assert pr_touches_harness([".claude/settings.json"])
    assert pr_touches_harness(["CLAUDE.md"])
    assert not pr_touches_harness(["src/heymoa_ai/app.py", "tests/test_a.py"])


def test_브랜치명에서_이슈_식별자를_뽑는다() -> None:
    assert identifier_from_branch("feat/app-151/self-improving") == "APP-151"
    assert identifier_from_branch("fix/app-9/bug") == "APP-9"
    assert identifier_from_branch("main") is None


def test_PR_본문에_규약_섹션이_있으면_그대로_인용한다() -> None:
    body = "**된 것**\n- 동작함\n\n**안 된 것**\n- 없음\n\n**설계와 달라진 것**\n- 없음"
    comment = build_done_comment("https://github.com/x/y/pull/1", body)
    assert comment == f"PR: https://github.com/x/y/pull/1\n\n{body}"


def test_PR_본문에_규약_섹션이_없으면_최소_형식을_채운다() -> None:
    body = "그냥 설명만 있습니다."
    comment = build_done_comment("https://github.com/x/y/pull/2", body)
    assert comment.startswith("PR: https://github.com/x/y/pull/2\n\n")
    assert f"**된 것**\n{body}" in comment
    assert comment.count("PR 본문에 명시되지 않았습니다 — 확인이 필요합니다") == 2
    assert "**안 된 것**" in comment
    assert "**설계와 달라진 것**" in comment


def test_마지막_회차가_깨끗해야_리뷰_통과다() -> None:
    from scripts.harness_loop.land import latest_round_clean

    assert latest_round_clean(["codex CLI 리뷰 회차 1\n- P1·P2 없음"])
    assert not latest_round_clean([])
    assert not latest_round_clean(
        ["codex CLI 리뷰 회차 1\n- P1·P2 없음", "codex CLI 리뷰 회차 2\n- P1: 문제"]
    )
