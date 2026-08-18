---
description: 설계가 선 이슈를 구현하고 PR까지 끌고 갑니다
argument-hint: "[APP-번호]"
---

## 지금 여기

- 브랜치: !`git branch --show-current`
- 트리: !`git status --short | head -20`

## 할 일

`implementing-an-issue` skill 을 열어 그 순서대로 $ARGUMENTS 를 구현합니다.

먼저 `docs/issues/APP-<번호>-<slug>/plan.md` 가 있는지 봅니다.
**없으면 `/moa:plan APP-<번호>` 를 먼저 돌리라고 말하고 멈춥니다.**
