---
name: working-an-issue
description: Use when starting work on a Linear issue in this repo (label heymoa-ai, status Todo)
---

# 이슈 하나를 끝내는 순서

다섯 단계입니다. 각 단계에는 넘어가기 전에 확인할 것이 하나씩 붙습니다.

```
1. 이슈를 고른다  →  2. 브랜치를 판다  →  3. 설계한다  →  4. 구현한다  →  5. 내린다
```

## 1. 이슈 고르기

Linear에서 label `heymoa-ai`, status `Todo`인 것만 고릅니다. `Backlog`는 선행 조건이 아직
안 풀린 것입니다.

**이미 배정받은 이슈로 시작했다면 이 절을 건너뜁니다.** 무인 루프(`work`)와 `harness-work`
세션은 Todo에서 고른 뒤 **워커를 띄우기 전에 In Progress로 옮겨 선점합니다**. 그래서 워커가
받는 이슈는 이미 In Progress이고, 그것이 정상입니다. 상태가 Todo가 아니라고 되돌리거나
다른 이슈를 찾지 마세요.

고르고 나서 본문을 다 읽고 코드와 대조합니다. 이슈는 며칠 전 상태를 적어둔 것이라 이미
구현돼 있을 수 있습니다. 실제로 APP-99와 APP-100은 다른 이슈를 하다가 이미 닫혔고,
APP-101은 절반만 남아 있었습니다.

| 확인 | 어떻게 |
|---|---|
| 이미 구현됐나 | 이슈의 "할 일" 항목을 하나씩 `grep`으로 짚습니다 |
| 계약이 바뀌었나 | `git -C ../docs show origin/main:develop/MVP1/contracts/openapi3-ai.yml`을 씁니다. 워킹 트리를 읽지 마세요 |
| 부모·형제 이슈가 겹치나 | `parentId`를 따라가 봅니다. 같은 파일을 두 이슈가 건드리면 하나로 합칩니다 |

남은 게 이슈 제목과 다르면 이슈를 먼저 고쳐 씁니다. 틀린 이슈를 그대로 두고 구현하면
PR 본문과 이슈가 어긋납니다.

## 2. 브랜치 파기

`dev`에서 땁니다. 따기 전에 `dev`를 최신으로 맞춥니다.

```bash
git checkout dev && git fetch origin && git reset --hard origin/dev
git checkout -b <type>/app-<번호>/<영문-slug>
```

`app-` 접두는 필수입니다. Linear는 `app-96` 전체 식별자를 찾지 `96`만으로는 PR을 못
잡습니다. slug는 영어만 쓰고, 식별자에 한글을 넣지 않습니다. `<type>`은 Conventional
Commits 표준이고 CI의 `convention` 잡이 브랜치명과 커밋 제목을 둘 다 봅니다.

`dev`가 origin과 갈라져 있으면 reset 전에 로컬 커밋이 origin에 내용상 포함됐는지
확인합니다.

```bash
git log --oneline origin/dev..dev                                   # 로컬에만 있는 커밋
comm -23 <(git ls-tree -r --name-only dev|sort) \
         <(git ls-tree -r --name-only origin/dev|sort)              # 로컬에만 있는 파일
```

## 3. 설계

이슈가 "무엇"만 말하는지, "어떻게"까지 스펙에 있는지로 갈립니다. 어떻게가 없으면
`superpowers:brainstorming`을 거쳐 `superpowers:writing-plans`로 가고, 어떻게가 스펙에
있으면 `superpowers:writing-plans`로 바로 갑니다.

쓰는 자리는 `docs/issues/APP-<번호>-<slug>/`입니다. superpowers의 기본 경로가 아닙니다.
`docs-layout` rule에 있고 매 세션 로드되니 여기서 반복하지 않습니다.

시작 전에 브랜치에 이미 설계가 있는지 봅니다. 다른 세션이 계획까지 써두고 끝났을 수 있습니다.

```bash
git log --oneline dev..HEAD -- docs/issues/
```

있으면 그 계획에 맞춥니다. 다르게 가야 할 근거가 있으면 계획을 고치고 왜 고쳤는지 남깁니다.

LangGraph와 LangChain API는 기억으로 답하지 않고 context7으로 문서를 당깁니다.
자주 바뀌어서 기억은 대체로 틀립니다.

## 4. 구현

`superpowers:subagent-driven-development`를 씁니다.

리뷰어를 붙일 때 `.superpowers/sdd/task-N-review.md`에 판정 전문을 쓰게 지시하세요.
SDD 기본 규약에는 저장 경로가 없어서 그냥 두면 판정이 사라집니다.

커밋은 `committing` skill을 따릅니다. 되돌릴 수 있는 단위 하나가 커밋 하나입니다.

검사는 넷 다 돌립니다. `ruff check`, `mypy`, `lint-imports`, `pytest`입니다.

테스트는 두 번 돌립니다. `TEST_DATABASE_URL`로 같은 DB를 재사용하면 지난 실행이 남긴 행
때문에 두 번째부터 깨지는 게 있습니다. 한 번만 돌리면 못 봅니다.

프롬프트를 고쳤으면 `pytest -m eval`을 돌립니다. 과금됩니다.

## 5. 내리기

```
구현 완료 → 아티팩트 → commit → completion-gate 판정 → PR 올린다 → codex 리뷰 → 지적 처리
         → P1·P2가 없어질 때까지 반복 → squash merge → Linear Done + 아티팩트 첨부
```

PR 본문에 `Closes APP-<번호>`를 넣습니다. 곁다리로 닫은 이슈가 있으면 전부 적습니다.
제목은 명사형으로 끝내고 서술어는 본문에 씁니다(아래 [제목](#명사형-제목)).

PR을 올리기 전에 `completion-gate` skill로 성공 기준을 판정합니다. 각 체크박스를 결정적
명령으로 돌려 통과·실패를 가르고, 기계로 못 가리는 기준은 '불가'로 명시해 PR 본문에 근거와 함께 적습니다.

### 아티팩트를 남길 때

이슈마다 한 장씩 남깁니다. 팀원이 코드를 안 열고도 무엇이 바뀌었는지 알게 하는
산출물입니다.

1. `docs/issues/APP-<번호>-<slug>/artifact.html`에 자기완결 HTML 한 장을 씁니다.
   CSS와 JS를 전부 인라인합니다. 외부 호스트를 참조하면 CSP가 막습니다
2. 이 파일을 PR에 커밋합니다. 아티팩트 URL은 만료되지만 레포는 남습니다.
   원본은 파일이고 URL은 편의이니 순서를 거꾸로 하지 마세요
3. `Artifact` 툴로 publish 하고 URL을 PR 본문에 적습니다. publish가 안 되면 파일만
   커밋하고 그 사실을 PR 본문에 적습니다. 파일이 우선입니다
4. publish한 아티팩트는 비공개로 시작합니다. PR 본문 끝에 `아티팩트 공유 필요: <url>`
   한 줄을 남깁니다. 공유 전환은 사람이 합니다
5. merge 뒤 Linear 이슈에 파일과 URL을 둘 다 첨부합니다. URL만 붙이면 만료된 뒤 죽은
   링크만 남습니다

`explaining-with-artifact` skill을 폐기하고 이 자리로 옮겼습니다. 근거는
[ADR](../../../../docs/decisions/2026-07-23-experimental-review-artifact-skills.md)에 있습니다.

### 리뷰를 돌릴 때

리뷰는 cloud 봇 없이 `codex review` CLI로 돌립니다. 절차와 명령은
[codex 리뷰 프로토콜](codex-review-protocol.md)에 있고, 리뷰 지침(프롬프트)의 원본은
[`codex-review-prompt.md`](codex-review-prompt.md)입니다.

PR마다 특히 봐줬으면 하는 곳, 즉 확신이 덜한 자리가 있으면 프롬프트 뒤에 한 줄
덧붙입니다. codex가 읽는 리뷰 규약(무엇·어떻게·왜, 존댓말, mermaid)은
[`AGENTS.md`](../../../../AGENTS.md)에 있습니다.

### 지적을 처리할 때

CLI 리뷰에는 GitHub 스레드가 없습니다. 처리는 커밋 메시지에, 회차 결과는 PR 코멘트에
남깁니다([codex 리뷰 프로토콜](codex-review-protocol.md)).

지적이 틀렸으면 틀렸다고 적습니다. 고치는 게 항상 옳은 건 아닙니다. 절반만 맞으면
나머지 절반도 같이 고치고 그렇게 적습니다.

### 명사형 제목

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

**squash 제목에만 type이 PR 제목과 다르게 붙습니다.** 조직 표준(docs
`pm/tools/github/README.md`)이 "PR 제목은 `[APP-69] 제목`, commit은 conventional commit으로
통일한다"고 정했는데, `dev`에 실제로 남는 커밋은 squash 하나뿐입니다. GitHub이 PR 제목을
그대로 채워주는 대로 두면 그 하나가 type을 잃고, `git log --oneline dev`에서 무엇이
기능이고 무엇이 문서·수정인지 안 보입니다. 병합 화면에서 제목 앞에 type을 손으로 답니다.

**squash 본문을 GitHub 기본값으로 두지 않습니다.** 기본은 그 PR의 커밋 메시지를 전부 이어
붙인 것이라, 커밋이 서른을 넘으면 `git log`에서 읽을 수가 없습니다. `dev`의 커밋 하나가
그 작업 전체를 설명하는 유일한 자리이니 거기서 다시 씁니다.

PR 제목의 `[APP-번호]`는 같은 조직 표준이 세 리포에 정한 형식이고 heymoa-server와
같습니다. Linear 키는 브랜치와 PR에 필수, 커밋에는 선택입니다.

### CLI만 쓰는 codex 리뷰

cloud 봇(`@codex review`)은 쓰지 않습니다. 리뷰는 전부 `codex review` CLI로
돌립니다. 즉시 나오고 왕복이 없습니다. 지적을 고치면 다시 돌려 P1·P2가 없어질 때까지
반복합니다. 회차는 PR 코멘트에, 처리는 커밋 메시지에 남깁니다.

전체 절차와 CLI 사용법, 기록 형식은
[`codex-review-protocol.md`](codex-review-protocol.md)에 있습니다.

## 단정하기 전 한 줄 확인

설계에 "이런 함정이 있으니 이렇게 피한다"를 적으려면 그 함정이 실재하는지 먼저
확인합니다. 안 그러면 없는 함정을 피하는 구조를 만들게 되고, 그건 되돌리기 어렵습니다.

한 번의 관측성 작업에서 이렇게 세 번 틀렸습니다. 전부 명령 한 줄로 확인되는 것이었습니다.

| 단정한 것 | 실제 | 확인에 든 것 |
|---|---|---|
| uvicorn이 중복 로그를 만든다 | `propagate: false`라 안 만듭니다 | `LOGGING_CONFIG` 출력 |
| 기존 실패 로그면 충분하다 | 분석 실패는 거기 없었습니다 | `sed`로 해당 블록 읽기 |
| 새 의존성은 하나다 | 10개였습니다 | `uv add` 출력 |

라이브러리의 동작과 기본값, 의존성은 특히 그렇습니다. 문서를 당기거나(context7),
값을 직접 찍어보거나, 설치해 보고 되돌리면 됩니다.

## 어긋났을 때 알아채는 법

확인 없이 "~하면 ~해진다"를 설계에 적었으면 없는 함정을 피하는 구조가 남습니다.
이슈 본문만 읽고 바로 코드를 짜기 시작했으면 이미 구현됐을 수 있으니 대조부터 합니다.
`../docs`를 `cat`으로 읽으면 남의 브랜치 내용일 수 있으니 `git show origin/main:`을 씁니다.
브랜치명에 한글이 있거나 `app-`이 빠지면 CI가 막고 Linear가 PR을 못 잡습니다.
계획이 있는데 안 읽고 다르게 구현하면 두 사람이 같은 걸 두 번 만듭니다.
검사를 한 번만 통과하고 PR을 올리면 두 번째 실행에서 깨지는 게 남습니다.
아티팩트를 URL로만 남기면 만료된 뒤 아무것도 안 남습니다.
