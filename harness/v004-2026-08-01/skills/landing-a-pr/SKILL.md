---
name: landing-a-pr
description: Use when the code is done and the work needs to land — PR title and body form, artifact, squash message, and what to leave in Linear
metadata:
  short-description: 다 만든 것을 내리는 절차
---

# 내리는 절차

v003 `working-an-issue`의 "5. 내리기"를 옮긴 것입니다. 설계·구현·리뷰는 `work`
파이프라인이 돌리고, 여기 남은 것은 **기계가 판정할 수 없는 형식과 순서**뿐입니다.

```
검사 넷 통과 → 아티팩트 → PR → (변경이 크면 codex 리뷰) → squash merge → Linear Done
```

## PR

본문에 `Closes APP-<번호>`를 넣습니다. 곁다리로 닫은 이슈가 있으면 전부 적습니다.

`docs/issues/APP-<번호>-<slug>/spec.md`의 성공 기준을 하나씩 **결정적 명령으로 돌려**
통과·실패를 가릅니다. 기계로 못 가리는 기준은 '불가'로 명시하고 근거를 PR 본문에 적습니다.
"구현했습니다"는 판정이 아닙니다.

## 명사형 제목

PR과 squash, 커밋 제목은 명사형으로 끝냅니다. 서술어(`~한다`·`~합니다`·`~붙입니다`)는
본문 설명에 씁니다. Linear가 PR 제목을 이슈에 붙여 보여줘서, 서술어 제목은 목록에서
혼자 튑니다.

| 이렇게 | 이러지 말고 |
|---|---|
| `feat(chat): 채팅 SSE 루프 + Postgres checkpointer 추가` | ~~`… checkpointer를 붙입니다`~~ |
| `fix(chat): 도구 이름을 provider 형식으로 정정` | ~~`… 형식으로 고친다`~~ |

| 자리 | 형식 |
|---|---|
| 커밋 제목 | `<type>(scope): 한글 명사형`. PR 번호를 안 붙입니다 (커밋 시점엔 PR이 없습니다) |
| PR 제목 | `[APP-번호] 한글 명사형`. type 접두를 안 붙입니다 |
| squash 제목 | `<type>: [APP-번호] 한글 명사형 (#PR번호)` |
| squash 본문 | 무엇이 왜 달라졌나 3~6줄. 병합 뒤 손으로 할 것이 있으면 반드시 |

**squash 제목에만 type이 PR 제목과 다르게 붙습니다.** 조직 표준이 "PR 제목은
`[APP-69] 제목`, commit은 conventional commit"으로 정했는데, `dev`에 실제로 남는 커밋은
squash 하나뿐입니다. GitHub이 PR 제목을 그대로 채워주는 대로 두면 그 하나가 type을 잃고,
`git log --oneline dev`에서 무엇이 기능이고 무엇이 문서인지 안 보입니다. 병합 화면에서
제목 앞에 type을 손으로 답니다.

**squash 본문을 GitHub 기본값으로 두지 않습니다.** 기본은 그 PR의 커밋 메시지를 전부 이어
붙인 것이라, 커밋이 서른을 넘으면 `git log`에서 못 읽습니다. `dev`의 커밋 하나가 그 작업
전체를 설명하는 유일한 자리이니 거기서 다시 씁니다.

## 아티팩트

이슈마다 한 장씩 남깁니다. 팀원이 코드를 안 열고도 무엇이 바뀌었는지 알게 하는 것입니다.

1. `docs/issues/APP-<번호>-<slug>/artifact.html`에 자기완결 HTML 한 장. CSS와 JS를 전부
   인라인합니다. 외부 호스트를 참조하면 CSP가 막습니다
2. 이 파일을 PR에 커밋합니다. **파일이 원본이고 URL은 편의입니다.** 아티팩트 URL은
   만료되지만 레포는 남습니다
3. `Artifact` 툴로 publish 하고 URL을 PR 본문에 적습니다. publish가 안 되면 파일만
   커밋하고 그 사실을 본문에 적습니다
4. publish한 것은 비공개로 시작합니다. PR 본문 끝에 `아티팩트 공유 필요: <url>` 한 줄을
   남깁니다. 공유 전환은 사람이 합니다
5. merge 뒤 Linear 이슈에 파일과 URL을 둘 다 첨부합니다. URL만 붙이면 만료된 뒤 죽은
   링크만 남습니다

## 리뷰

변경이 여러 파일에 걸치거나 구조가 바뀌었으면 마지막에 한 번 돌립니다. **PR마다 도는
게이트가 아닙니다.** 언제 부르는지와 명령 형태, 회차, 기록 형식은
[codex 리뷰 프로토콜](../code-review/codex-review-protocol.md)에 있습니다.
cloud 봇(`@codex review`)은 안 씁니다.

지적이 틀렸으면 틀렸다고 적습니다. 고치는 게 항상 옳은 건 아닙니다. 절반만 맞으면
나머지 절반도 같이 고치고 그렇게 적습니다.

## 어긋났을 때 알아채는 법

성공 기준을 명령으로 안 돌리고 PR을 올렸으면 "됐다"의 근거가 없습니다.
아티팩트를 URL로만 남기면 만료된 뒤 아무것도 안 남습니다.
squash 본문을 기본값으로 두면 `dev` 로그가 못 읽는 덩어리가 됩니다.
