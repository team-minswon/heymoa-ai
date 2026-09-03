---
name: implementing-an-issue
description: Use when a HeyMoa issue already has plan.md and the code needs to be written — the session implements one plan step at a time, stops for the human to read each diff, then runs tester, the four checks, and codex review, and hands off to landing-a-pr
metadata:
  short-description: plan.md 에서 PR 까지 한 판
---

# 이슈 하나를 구현하는 순서

**설계는 여기서 안 합니다.** 무엇을 왜 할지(`/moa:spec`)와 어떤 순서로 할지(`/moa:plan`)는
[heymoa-harness 플러그인](https://github.com/team-minswon/heymoa-harness)이 이미 정했습니다.
이 skill 은 `plan.md` 를 받아 코드로 만들고 PR 까지 끌고 갑니다.

## 로딩 지침

1. 착수 조건과 구현이 지키는 것을 확인할 때 `references/rules.md` 를 읽습니다.
2. 착수가 가능하면 `references/flow.md` 를 읽습니다.
3. 단계 하나를 시작하기 직전에 `references/step.md` 를 읽습니다.
4. `tester` 를 부르기 직전에 `references/tests.md` 를 읽습니다.
5. 리뷰를 부를지 정할 때만 [`code-review`](../code-review/codex-review-protocol.md) 를 읽습니다.

`plan.md` 가 없으면 구현하지 않습니다. 첫 동작이 그 확인입니다.
