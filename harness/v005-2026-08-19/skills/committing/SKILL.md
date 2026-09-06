---
name: committing
description: Use when the working tree has uncommitted changes and you are about to run git commit — especially when the diff touches more than one directory, mixes new files with edits, or includes changes you did not make in this task
---

# 커밋

커밋 하나는 되돌릴 수 있는 단위 하나입니다. 그게 유일한 기준입니다.
`git revert <sha>` 했을 때 레포가 정상적으로 동작하지 않으면 커밋을 나눈 경계가 잘못된 것입니다.

## 커밋 하나의 조건

한 문장으로 설명되어야 합니다. "그리고"가 들어가면 두 개입니다.

그 커밋만 체크아웃해도 `uv run pytest`가 돌아야 합니다.

이 작업에서 만든 변경만 들어 있어야 합니다. 워킹 트리에 원래 있던 남의 변경은
건드리지 않습니다.

## 자르는 순서

의존 방향의 역순으로 커밋합니다. 나중 커밋이 앞 커밋을 필요로 하되, 그 반대는 없어야 합니다.

1. 설정과 의존성 (`pyproject.toml`, CI)
2. 안쪽 레이어 (domain → application)
3. 바깥 레이어 (infrastructure → presentation)
4. 테스트 (같은 커밋에 넣어도 됩니다. TDD면 오히려 붙이세요)
5. 문서와 결정 기록 (`docs/`, `CLAUDE.md`)

## 메시지 형식

```
<type>(<scope>): 한글 명사형 한 줄

무엇을 왜 바꿨는지 씁니다. 변경 내용은 diff에서 확인할 수 있으므로 이유를 중심으로 설명합니다.

- 항목이 여럿이면 불릿
```

제목은 명사형으로 끝냅니다(`~추가`·`~정정`이지 `~한다`·`~합니다`가 아닙니다). 서술어는
본문에 씁니다. `landing-a-pr` skill의 "명사형 제목"과 같은 규칙이고, 커밋 제목에는
PR 번호를 붙이지 않습니다.

`type`은 Conventional Commits 표준을 따릅니다. Linear 키(`APP-69`)는 커밋 제목에 넣어도
되고 안 넣어도 됩니다. 조직 표준이 커밋에는 선택으로 두고 브랜치와 PR에만 필수로 요구합니다.
형식 검사는 `.githooks/commit-msg` 가 `scripts/check-conventions.sh` 로 합니다.
GitHub CI 는 2026-08-03 에 지웠습니다 — `--no-verify` 로 우회되니 hook 이 유일한 자리입니다.

## 남의 변경이 섞여 있을 때

워킹 트리에 내가 만들지 않은 변경이 있으면 먼저 사용자에게 알립니다. 같이 커밋하지 않습니다.
`git stash push -- <경로>`로 빼두거나, 사용자가 같이 넣으라고 하면 커밋 메시지에 명시합니다.

## 흔한 실수

| 실수 | 왜 문제인가 |
|---|---|
| `git add -A` 후 바로 커밋 | 무엇이 들어가는지 안 보고 커밋한 것입니다. `git status --short`를 읽으세요 |
| "다 같은 작업이니까" 한 덩어리 | 되돌릴 때 같이 되돌아갑니다. 리뷰어가 한 diff에서 다섯 가지를 갈라 읽어야 합니다 |
| 리팩터와 기능 추가를 같은 커밋에 | 리뷰가 불가능해집니다. 리팩터 먼저, 기능 나중입니다 |
| 포맷팅 변경을 로직 변경에 섞기 | 진짜 변경이 공백 diff에 묻힙니다 |

## 멈추고 다시 잘라야 하는 경우

커밋 제목에 "및"이나 "그리고"가 있거나 쉼표로 나열했을 때, `git status --short`가 10줄을
넘는데 커밋이 하나일 때, 내가 안 만든 파일이 스테이지에 있을 때입니다.
