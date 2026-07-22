---
name: working-an-issue
description: Use when starting work on a Linear issue in this repo — picking the issue, cutting the branch, deciding brainstorming vs planning, running subagent-driven development, and landing the PR
---

# 이슈 하나를 끝내는 순서

네 단계다. 각 단계에는 **넘어가기 전에 확인할 것**이 하나씩 붙는다.

```
1. 이슈를 고른다  →  2. 브랜치를 판다  →  3. 설계한다  →  4. 구현한다  →  5. 내린다
```

## 1. 이슈를 고른다

Linear, label `heymoa-ai`, **status `Todo`인 것만**. `Backlog`는 선행 조건이 아직 안 풀린 것이다.

고르고 나서 **본문을 다 읽고 코드와 대조한다.** 이슈는 며칠 전 상태를 적어둔 것이라
이미 구현돼 있을 수 있다 — 실제로 APP-99·APP-100은 다른 이슈를 하다가 이미 닫혀 있었고,
APP-101은 절반만 남아 있었다.

| 확인 | 어떻게 |
|---|---|
| 이미 구현됐나 | 이슈의 "할 일" 항목을 하나씩 `grep`으로 짚는다 |
| 계약이 바뀌었나 | `git -C ../docs show origin/main:contracts/heymoa-ai.openapi.yml` — **워킹 트리를 읽지 마라** |
| 부모·형제 이슈가 겹치나 | `parentId`를 따라가 본다. 같은 파일을 두 이슈가 건드리면 하나로 합친다 |

남은 게 이슈 제목과 다르면 **이슈를 먼저 고쳐 쓴다.** 틀린 이슈를 그대로 두고 구현하면
PR 본문과 이슈가 어긋난다.

## 2. 브랜치를 판다

`dev`에서 딴다. 따기 전에 `dev`를 최신으로 맞춘다.

```bash
git checkout dev && git fetch origin && git reset --hard origin/dev
git checkout -b <type>/app-<번호>/<영문-slug>
```

- `app-` 접두는 필수다. Linear는 `app-96` 전체 식별자를 찾지 `96`만으로는 PR을 못 잡는다
- slug는 **영어만**. 식별자에 한글을 쓰지 않는다
- `<type>`은 Conventional Commits 표준. CI의 `convention` 잡이 브랜치명과 커밋 제목을 둘 다 본다

`dev`가 origin과 갈라져 있으면 **reset 전에 로컬 커밋이 origin에 내용상 포함됐는지 확인한다.**

```bash
git log --oneline origin/dev..dev                                   # 로컬에만 있는 커밋
comm -23 <(git ls-tree -r --name-only dev|sort) \
         <(git ls-tree -r --name-only origin/dev|sort)              # 로컬에만 있는 파일
```

## 3. 설계한다

이슈가 "무엇"만 말하는지, "어떻게"까지 스펙에 있는지로 갈린다.

| 상태 | 무엇을 쓰나 |
|---|---|
| 어떻게가 없다 | `superpowers:brainstorming` → 그다음 `superpowers:writing-plans` |
| 어떻게가 스펙에 있다 | `superpowers:writing-plans` 직행 |

**시작 전에 브랜치에 이미 설계가 있는지 본다.** 다른 세션이 계획까지 써두고 끝났을 수 있다.

```bash
git log --oneline dev..HEAD -- docs/superpowers/
```

있으면 그 계획에 맞춘다. 다르게 가야 할 근거가 있으면 계획을 고치고 **왜 고쳤는지 남긴다.**

LangGraph·LangChain API는 **기억으로 답하지 않는다.** context7으로 문서를 당긴다 —
자주 바뀌어서 기억은 대체로 틀리다.

## 4. 구현한다

`superpowers:subagent-driven-development`.

**리뷰어를 붙일 때 `.superpowers/sdd/task-N-review.md`에 판정 전문을 쓰게 지시한다.**
SDD 기본 규약에는 저장 경로가 없어서 그냥 두면 판정이 증발한다.

작업 중 지키는 것.

- 커밋은 `committing` skill. 되돌릴 수 있는 단위 하나가 커밋 하나다
- 검사는 넷 다 돈다: `ruff check` · `mypy` · `lint-imports` · `pytest`
- **테스트는 두 번 돌린다.** `TEST_DATABASE_URL`로 같은 DB를 재사용하면 지난 실행이 남긴
  행 때문에 두 번째부터 깨지는 게 있다. 한 번만 돌리면 못 본다
- 프롬프트를 고쳤으면 `pytest -m eval` (과금된다)

## 5. 내린다

```
PR 올린다  →  @codex review  →  지적 처리  →  없어질 때까지 반복  →  squash merge  →  Linear Done
```

- PR 본문에 `Closes APP-<번호>`. 곁다리로 닫은 이슈가 있으면 전부 적는다
- codex 지적을 고쳤으면 **그 스레드에 무엇을 왜 고쳤는지 답글을 단다.** 다음 리뷰가 같은 걸 또 짚는다
- 지적이 틀렸으면 틀렸다고 쓴다. 고치는 게 항상 옳은 건 아니다
- squash 제목은 `<type>: 한글 평어 한 줄 (#PR번호)`

## 단정하기 전에 한 줄로 확인한다

설계에 "이런 함정이 있으니 이렇게 피한다"를 적으려면 **그 함정이 실재하는지 먼저 확인한다.**
안 그러면 없는 함정을 피하는 구조를 만들고, 그건 되돌리기 어렵다.

한 번의 관측성 작업에서 이렇게 세 번 틀렸다. 전부 명령 한 줄로 확인되는 것이었다.

| 단정한 것 | 실제 | 확인에 든 것 |
|---|---|---|
| uvicorn이 중복 로그를 만든다 | `propagate: false`라 안 만든다 | `LOGGING_CONFIG` 출력 |
| 기존 실패 로그면 충분하다 | 분석 실패는 거기 없었다 | `sed`로 해당 블록 읽기 |
| 새 의존성은 하나다 | 10개였다 | `uv add` 출력 |

**라이브러리의 동작·기본값·의존성은 특히 그렇다.** 문서를 당기거나(`context7`),
값을 직접 찍어보거나, 설치해 보고 되돌리면 된다.

## Red Flags

| 신호 | 뜻 |
|---|---|
| "~하면 ~해진다"를 확인 없이 설계에 적음 | 없는 함정을 피하는 구조가 남는다. 한 줄로 확인부터 |
| 이슈 본문만 읽고 바로 코드를 짜기 시작함 | 이미 구현됐을 수 있다. 대조부터 |
| `../docs`를 `cat`으로 읽음 | 남의 브랜치 내용일 수 있다. `git show origin/main:` |
| 브랜치명에 한글이나 `app-` 누락 | CI가 막고, Linear가 PR을 못 잡는다 |
| 계획이 있는데 안 읽고 다르게 구현함 | 두 사람이 같은 걸 두 번 만든다 |
| 검사를 한 번 통과하고 바로 PR | 두 번째 실행에서 깨지는 게 있다 |
