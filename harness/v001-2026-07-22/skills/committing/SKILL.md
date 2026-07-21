---
name: committing
description: Use when the working tree has uncommitted changes and you are about to run git commit — especially when the diff touches more than one directory, mixes new files with edits, or includes changes you did not make in this task
---

# Committing

커밋 하나는 **되돌릴 수 있는 단위 하나**다. 그게 유일한 기준이다.

`git revert <sha>` 했을 때 레포가 말이 되는 상태로 남는가? 아니면 자른 자리가 틀렸다.

## 커밋 하나의 모양

각 커밋은 다음 셋을 전부 만족한다.

1. **한 문장으로 설명된다** — "그리고"가 들어가면 두 개다
2. **혼자 통과한다** — 그 커밋만 체크아웃해도 `uv run pytest`가 돈다
3. **내 것만 들어간다** — 이 작업에서 만든 변경만. 워킹 트리에 원래 있던 남의 변경은 건드리지 않는다

## 자르는 순서

의존 방향의 역순으로 쌓는다. 나중 커밋이 앞 커밋을 필요로 하되, 그 반대는 없어야 한다.

```
1. 설정·의존성          (pyproject.toml, CI)
2. 안쪽 레이어           (domain → application)
3. 바깥 레이어           (infrastructure → presentation)
4. 테스트               (같은 커밋에 넣어도 된다. TDD면 오히려 붙여라)
5. 문서·결정 기록        (docs/, CLAUDE.md)
```

## 형식

```
<type>(<scope>): 한글 평어 한 줄

무엇을 왜 바꿨는지. 무엇은 diff에 있으니 왜에 무게를 둔다.

- 항목이 여럿이면 불릿
```

`type`은 `feat|fix|docs|refactor|chore|test|perf`. **Linear 키(`APP-69`)를 커밋 메시지에 넣지 않는다** —
브랜치명과 PR 본문이 연결한다. 형식 위반은 CI의 `convention` 잡이 막는다.

## 남의 변경이 섞여 있을 때

워킹 트리에 내가 만들지 않은 변경이 있으면 **먼저 사용자에게 알린다.** 같이 커밋하지 않는다.
`git stash push -- <경로>`로 빼두거나, 사용자가 같이 넣으라고 하면 커밋 메시지에 명시한다.

## 흔한 실수

| 실수 | 왜 문제인가 |
|---|---|
| `git add -A` 후 바로 커밋 | 무엇이 들어가는지 안 보고 커밋한 것이다. `git status --short`를 읽어라 |
| "다 같은 작업이니까" 한 덩어리 | 되돌릴 때 같이 되돌아간다. 리뷰어는 5개 관심사를 한 diff에서 분리해야 한다 |
| 리팩터와 기능 추가를 한 커밋에 | 리뷰가 불가능해진다. 리팩터 먼저, 기능 나중 |
| 포맷팅 변경을 로직 변경에 섞기 | 진짜 변경이 공백 diff에 묻힌다 |

## Red Flags

- 커밋 메시지 제목에 "및", "그리고", 쉼표로 나열
- `git status --short`가 10줄을 넘는데 커밋이 1개
- 커밋 메시지에 `APP-`으로 시작하는 식별자
- 내가 안 만든 파일이 스테이지에 있음

**전부 멈추고 다시 자르라는 신호다.**
