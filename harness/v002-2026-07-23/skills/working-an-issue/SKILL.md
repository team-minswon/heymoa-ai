---
name: working-an-issue
description: Use when starting work on a Linear issue in this repo (label heymoa-ai, status Todo)
---

# 이슈 하나를 끝내는 순서

다섯 단계입니다. 각 단계에는 **넘어가기 전에 확인할 것**이 하나씩 붙습니다.

```
1. 이슈를 고른다  →  2. 브랜치를 판다  →  3. 설계한다  →  4. 구현한다  →  5. 내린다
```

## 1. 이슈를 고릅니다

Linear, label `heymoa-ai`, **status `Todo`인 것만** 고릅니다. `Backlog`는 선행 조건이 아직 안 풀린 것입니다.

고르고 나서 **본문을 다 읽고 코드와 대조하세요.** 이슈는 며칠 전 상태를 적어둔 것이라
이미 구현돼 있을 수 있습니다. 실제로 APP-99·APP-100은 다른 이슈를 하다가 이미 닫혔고,
APP-101은 절반만 남아 있었습니다.

| 확인 | 어떻게 |
|---|---|
| 이미 구현됐나 | 이슈의 "할 일" 항목을 하나씩 `grep`으로 짚습니다 |
| 계약이 바뀌었나 | `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml`을 씁니다. **워킹 트리를 읽지 마세요** |
| 부모·형제 이슈가 겹치나 | `parentId`를 따라가 봅니다. 같은 파일을 두 이슈가 건드리면 하나로 합칩니다 |

남은 게 이슈 제목과 다르면 **이슈를 먼저 고쳐 쓰세요.** 틀린 이슈를 그대로 두고 구현하면
PR 본문과 이슈가 어긋납니다.

## 2. 브랜치를 팝니다

`dev`에서 땁니다. 따기 전에 `dev`를 최신으로 맞춥니다.

```bash
git checkout dev && git fetch origin && git reset --hard origin/dev
git checkout -b <type>/app-<번호>/<영문-slug>
```

- `app-` 접두는 필수입니다. Linear는 `app-96` 전체 식별자를 찾지 `96`만으로는 PR을 못 잡습니다
- slug는 **영어만** 씁니다. 식별자에 한글을 쓰지 않습니다
- `<type>`은 Conventional Commits 표준입니다. CI의 `convention` 잡이 브랜치명과 커밋 제목을 둘 다 봅니다

`dev`가 origin과 갈라져 있으면 **reset 전에 로컬 커밋이 origin에 내용상 포함됐는지 확인하세요.**

```bash
git log --oneline origin/dev..dev                                   # 로컬에만 있는 커밋
comm -23 <(git ls-tree -r --name-only dev|sort) \
         <(git ls-tree -r --name-only origin/dev|sort)              # 로컬에만 있는 파일
```

## 3. 설계합니다

이슈가 "무엇"만 말하는지, "어떻게"까지 스펙에 있는지로 갈립니다.

| 상태 | 무엇을 쓰나 |
|---|---|
| 어떻게가 없다 | `superpowers:brainstorming` → 그다음 `superpowers:writing-plans` |
| 어떻게가 스펙에 있다 | `superpowers:writing-plans` 직행 |

**쓰는 자리는 `docs/issues/APP-<번호>-<slug>/`입니다.** superpowers의 기본 경로가 아닙니다.
`docs-layout` rule에 있고 매 세션 로드되니 여기서 반복하지 않습니다.

**시작 전에 브랜치에 이미 설계가 있는지 보세요.** 다른 세션이 계획까지 써두고 끝났을 수 있습니다.

```bash
git log --oneline dev..HEAD -- docs/issues/
```

있으면 그 계획에 맞춥니다. 다르게 가야 할 근거가 있으면 계획을 고치고 **왜 고쳤는지 남기세요.**

LangGraph·LangChain API는 **기억으로 답하지 않습니다.** context7으로 문서를 당깁니다.
자주 바뀌어서 기억은 대체로 틀립니다.

## 4. 구현합니다

`superpowers:subagent-driven-development`를 씁니다.

**리뷰어를 붙일 때 `.superpowers/sdd/task-N-review.md`에 판정 전문을 쓰게 지시하세요.**
SDD 기본 규약에는 저장 경로가 없어서 그냥 두면 판정이 사라집니다.

작업 중 지킬 것들입니다.

- 커밋은 `committing` skill을 따릅니다. 되돌릴 수 있는 단위 하나가 커밋 하나입니다
- 검사는 넷 다 돕니다. `ruff check` · `mypy` · `lint-imports` · `pytest`입니다
- **테스트는 두 번 돌립니다.** `TEST_DATABASE_URL`로 같은 DB를 재사용하면 지난 실행이 남긴
  행 때문에 두 번째부터 깨지는 게 있습니다. 한 번만 돌리면 못 봅니다
- 프롬프트를 고쳤으면 `pytest -m eval`을 돌립니다 (과금됩니다)

## 5. 내립니다

```
구현 완료 → 아티팩트 → commit → PR 올린다 → codex 리뷰 → 지적 처리
         → P1·P2가 없어질 때까지 반복 → squash merge → Linear Done + 아티팩트 첨부
```

- PR 본문에 `Closes APP-<번호>`를 넣습니다. 곁다리로 닫은 이슈가 있으면 전부 적습니다
- **제목은 명사형으로 끝냅니다.** 서술어는 본문에 씁니다 (아래 [제목](#제목은-명사형입니다))

### 아티팩트를 남길 때

**이슈마다 한 장씩 남깁니다.** 팀원이 코드를 안 열고도 무엇이 바뀌었는지 알게 하는 산출물입니다.

1. `docs/issues/APP-<번호>-<slug>/artifact.html`에 **자기완결 HTML 한 장**을 씁니다.
   CSS·JS를 전부 인라인합니다. 외부 호스트를 참조하면 CSP가 막습니다
2. **이 파일을 PR에 커밋합니다.** 아티팩트 URL은 만료되지만 레포는 남습니다.
   원본은 파일이고 URL은 편의입니다. 순서를 거꾸로 하지 마세요
3. `Artifact` 툴로 publish 하고 URL을 PR 본문에 적습니다. publish가 안 되면
   **파일만 커밋하고 그 사실을 PR 본문에 적습니다.** 파일이 우선입니다
4. publish한 아티팩트는 **비공개로 시작합니다.** PR 본문 끝에
   `아티팩트 공유 필요: <url>` 한 줄을 남깁니다. 공유 전환은 사람이 합니다
5. merge 뒤 Linear 이슈에 **파일과 URL을 둘 다** 첨부합니다.
   URL만 붙이면 만료된 뒤 죽은 링크만 남습니다

`explaining-with-artifact` skill을 폐기하고 이 자리로 옮겼습니다. 근거는
[ADR](../../../../docs/decisions/2026-07-23-experimental-review-artifact-skills.md)에 있습니다.

### 리뷰를 돌릴 때

리뷰는 **cloud 봇 없이 `codex review` CLI**로 돌립니다. 절차와 명령은
[codex 리뷰 프로토콜](codex-review-protocol.md)에 있고, 리뷰 지침(프롬프트)의 원본은
[`codex-review-prompt.md`](codex-review-prompt.md)입니다.

PR마다 **특히 봐줬으면 하는 곳**(확신이 덜한 자리)이 있으면 프롬프트 뒤에 한 줄 덧붙입니다.
codex가 읽는 리뷰 규약(무엇·어떻게·왜, 존댓말, mermaid)은
[`AGENTS.md`](../../../../AGENTS.md)에 있습니다.

### 지적을 처리할 때

- CLI 리뷰엔 GitHub 스레드가 없습니다. **처리는 커밋 메시지에, 회차 결과는 PR 코멘트에**
  남깁니다([codex 리뷰 프로토콜](codex-review-protocol.md))
- 지적이 틀렸으면 틀렸다고 적으세요. 고치는 게 항상 옳은 건 아닙니다
- 지적이 절반만 맞으면 나머지 절반도 같이 고치고 그렇게 적으세요

### 제목은 명사형입니다

**PR·squash·커밋 제목은 명사형으로 끝냅니다.** 서술어(`~한다`·`~합니다`·`~붙입니다`)는
본문 설명에 씁니다. Linear가 PR 제목을 이슈에 붙여 보여줘서, 서술어 제목은 목록에서 혼자 튑니다.

| 자리 | 이렇게 | 이러지 말고 |
|---|---|---|
| 제목 | `feat(chat): 채팅 SSE 루프 + Postgres checkpointer 추가` | ~~`… checkpointer를 붙입니다`~~ |
| 제목 | `fix(chat): 도구 이름을 provider 형식으로 정정` | ~~`… 형식으로 고친다`~~ |
| 본문 | "~를 붙였습니다. ~때문에 ~로 정했습니다" (서술어) | — |

| 자리 | 형식 |
|---|---|
| 커밋 제목 | `<type>(scope): 한글 명사형`. **PR 번호를 안 붙입니다** (커밋 시점엔 PR이 없습니다) |
| PR 제목 | `<type>(scope): 한글 명사형` |
| squash 제목 | `<type>(scope): 한글 명사형 (#PR번호)`. 병합 시점이라 번호가 있습니다 |

### codex 리뷰는 CLI만 씁니다

**cloud 봇(`@codex review`)은 쓰지 않습니다.** 리뷰는 전부 **`codex review --base dev`**
CLI로 돌립니다. 즉시 나오고 왕복이 없습니다. 지적을 고치면 다시 돌려 P1·P2가 없어질 때까지
반복합니다. 회차는 PR 코멘트에, 처리는 커밋 메시지에 남깁니다.

전체 절차·CLI 사용법·기록 형식은
[`codex-review-protocol.md`](codex-review-protocol.md)에 있습니다.

## 단정하기 전에 한 줄로 확인합니다

설계에 "이런 함정이 있으니 이렇게 피한다"를 적으려면 **그 함정이 실재하는지 먼저 확인하세요.**
안 그러면 없는 함정을 피하는 구조를 만들게 되고, 그건 되돌리기 어렵습니다.

한 번의 관측성 작업에서 이렇게 세 번 틀렸습니다. 전부 명령 한 줄로 확인되는 것이었습니다.

| 단정한 것 | 실제 | 확인에 든 것 |
|---|---|---|
| uvicorn이 중복 로그를 만든다 | `propagate: false`라 안 만듭니다 | `LOGGING_CONFIG` 출력 |
| 기존 실패 로그면 충분하다 | 분석 실패는 거기 없었습니다 | `sed`로 해당 블록 읽기 |
| 새 의존성은 하나다 | 10개였습니다 | `uv add` 출력 |

**라이브러리의 동작·기본값·의존성은 특히 그렇습니다.** 문서를 당기거나(`context7`),
값을 직접 찍어보거나, 설치해 보고 되돌리면 됩니다.

## Red Flags

| 신호 | 뜻 |
|---|---|
| "~하면 ~해진다"를 확인 없이 설계에 적음 | 없는 함정을 피하는 구조가 남습니다. 한 줄로 확인부터 하세요 |
| 이슈 본문만 읽고 바로 코드를 짜기 시작함 | 이미 구현됐을 수 있습니다. 대조부터 하세요 |
| `../docs`를 `cat`으로 읽음 | 남의 브랜치 내용일 수 있습니다. `git show origin/main:`을 쓰세요 |
| 브랜치명에 한글이나 `app-` 누락 | CI가 막고, Linear가 PR을 못 잡습니다 |
| 계획이 있는데 안 읽고 다르게 구현함 | 두 사람이 같은 걸 두 번 만듭니다 |
| 검사를 한 번 통과하고 바로 PR | 두 번째 실행에서 깨지는 게 있습니다 |
| 아티팩트를 URL로만 남김 | 만료되면 아무것도 안 남습니다. 파일을 커밋하세요 |
