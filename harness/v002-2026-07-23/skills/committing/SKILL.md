---
name: committing
description: Use when the working tree has uncommitted changes and you are about to run git commit — especially when the diff touches more than one directory, mixes new files with edits, or includes changes you did not make in this task
---

# Committing

커밋 하나는 **되돌릴 수 있는 단위 하나**입니다. 그게 유일한 기준입니다.

`git revert <sha>` 했을 때 레포가 말이 되는 상태로 남습니까? 아니라면 자른 자리가 틀린 겁니다.

## 커밋 하나의 모양

각 커밋은 다음 셋을 전부 만족해야 합니다.

1. **한 문장으로 설명됩니다.** "그리고"가 들어가면 두 개입니다
2. **혼자 통과합니다.** 그 커밋만 체크아웃해도 `uv run pytest`가 돕니다
3. **내 것만 들어갑니다.** 이 작업에서 만든 변경만 넣습니다. 워킹 트리에 원래 있던 남의 변경은 건드리지 않습니다

## 자르는 순서

의존 방향의 역순으로 쌓습니다. 나중 커밋이 앞 커밋을 필요로 하되, 그 반대는 없어야 합니다.

```
1. 설정·의존성          (pyproject.toml, CI)
2. 안쪽 레이어           (domain → application)
3. 바깥 레이어           (infrastructure → presentation)
4. 테스트               (같은 커밋에 넣어도 됩니다. TDD면 오히려 붙이세요)
5. 문서·결정 기록        (docs/, CLAUDE.md)
```

## 형식

```
<type>(<scope>): 한글 명사형 한 줄

무엇을 왜 바꿨는지 씁니다. 무엇은 diff에 있으니 왜에 무게를 둡니다.

- 항목이 여럿이면 불릿
```

**제목은 명사형으로 끝냅니다** (`~추가`·`~정정`, `~한다`·`~합니다` 아님). 서술어는 본문에 씁니다.
`working-an-issue` skill의 "제목은 명사형입니다"와 같은 규칙입니다. 커밋 제목엔 PR 번호를 안 붙입니다.

`type`은 Conventional Commits 표준을 따릅니다. **Linear 키(`APP-69`)를 커밋 메시지에 넣지 않습니다.**
브랜치명과 PR 본문이 연결합니다. 허용 타입 목록과 형식 검사는 CI의 `convention` 잡이 갖습니다.

## 남의 변경이 섞여 있을 때

워킹 트리에 내가 만들지 않은 변경이 있으면 **먼저 사용자에게 알리세요.** 같이 커밋하지 않습니다.
`git stash push -- <경로>`로 빼두거나, 사용자가 같이 넣으라고 하면 커밋 메시지에 명시합니다.

## 흔한 실수

| 실수 | 왜 문제인가 |
|---|---|
| `git add -A` 후 바로 커밋 | 무엇이 들어가는지 안 보고 커밋한 겁니다. `git status --short`를 읽으세요 |
| "다 같은 작업이니까" 한 덩어리 | 되돌릴 때 같이 되돌아갑니다. 리뷰어가 한 diff에서 서로 다른 다섯 가지를 갈라 읽어야 합니다 |
| 리팩터와 기능 추가를 한 커밋에 | 리뷰가 불가능해집니다. 리팩터 먼저, 기능 나중입니다 |
| 포맷팅 변경을 로직 변경에 섞기 | 진짜 변경이 공백 diff에 묻힙니다 |

## Red Flags

- 커밋 메시지 제목에 "및", "그리고", 쉼표로 나열
- `git status --short`가 10줄을 넘는데 커밋이 1개
- 커밋 메시지에 `APP-`으로 시작하는 식별자
- 내가 안 만든 파일이 스테이지에 있음

**전부 멈추고 다시 자르라는 신호입니다.**
