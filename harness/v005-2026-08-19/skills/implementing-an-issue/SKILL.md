---
name: implementing-an-issue
description: Use when a HeyMoa issue already has plan.md and the code needs to be written — runs implementer, tester, the four checks, and codex review in order, then hands off to landing-a-pr
metadata:
  short-description: plan.md 에서 PR 까지 한 판
---

# 이슈 하나를 구현하는 순서

**설계는 여기서 안 합니다.** 무엇을 왜 할지(`/moa:spec`)와 어떤 순서로 할지(`/moa:plan`)는
[heymoa-harness 플러그인](https://github.com/team-minswon/heymoa-harness)이 이미 정했습니다.
이 skill 은 `plan.md` 를 받아 코드로 만들고 PR 까지 끌고 갑니다.

```mermaid
flowchart LR
    P{"`plan.md`<br/>있나"} -->|없다| M["/moa:plan 으로 돌려보낸다<br/>여기서 멈춘다"]
    P -->|있다| B{이슈 워크트리<br/>안인가}
    B -->|아니다| BR[워크트리를 파고<br/>Linear 를 In Progress 로]
    B -->|맞다| I
    BR --> I["implementer<br/>plan 단계 하나"]
    I --> H{"사람이 그 단계<br/>diff 를 읽는다"}
    H -->|고칠 것이 있다| I
    H -->|다음 단계가 있다| I
    H -->|단계가 끝났다| T[tester]
    T --> TT["무엇을 테스트했나 표"]
    TT --> C{검사 넷}
    C -->|거절| I
    C -->|통과| PR["아티팩트 커밋 → push → PR"]
    PR --> R{"리뷰를 부르나<br/>(프로토콜이 정한다)"}
    R -->|아니오| L
    R -->|예| RV[codex review]
    RV -->|"`P1`·`P2` 남음"| I
    RV -->|"`P1`·`P2` 0건"| L["landing-a-pr<br/>squash · Linear"]
```

## 0. 전제를 먼저 봅니다

`docs/issues/APP-<번호>-<slug>/plan.md` 가 없으면 **여기서 멈춥니다.** `/moa:plan APP-<번호>`
를 먼저 돌리라고 말하고 끝냅니다. 계획 없이 시작하면 직군이 스스로 설계하게 되고,
그때 나온 구조는 사람이 승인한 적이 없습니다.

**Linear 상태가 `Todo` 인 것만 착수합니다.** `Backlog` 는 선행 조건이 안 풀린 것이라
`plan.md` 가 남아 있어도 시작하지 않습니다. 무엇이 막고 있는지 말하고 멈춥니다.

**이슈 하나가 워크트리 하나입니다.** 이미 그 이슈의 워크트리 안이면 그대로 갑니다.
아니면 팝니다 — 러너가 대신 파주던 것이 없어져서 이제 여기서 합니다.

```bash
git worktree add ../heymoa-ai-app-<번호> -b <type>/app-<번호>/<영문-slug> <기준 브랜치>
```

**살아 있는 부모 브랜치가 있으면 거기서 갈라집니다.** 부모가 이미 Done 이거나 부모가
없으면 `dev` 입니다 — 끝난 이슈의 브랜치는 삭제돼서 거기서 갈라질 수가 없습니다.
`.env` 는 워크트리에 안 따라오므로 옮깁니다.

워크트리를 파는 순간 Linear 를 In Progress 로 옮기고 착수 댓글을 답니다.

## 1. implementer

`Agent` 도구로 `implementer` 를 부릅니다. 프롬프트에 실어 보내는 것은 셋입니다.

- 이슈 키와 `plan.md` 경로
- spec 이 있으면 그 경로 (docs 레포. `/moa:issue` 가 알려줍니다)
- 지난 회차가 있으면 무엇을 고치라고 했는지

**한 단계에 직군 하나입니다.** 조사·설계·구현을 나눠 띄우면 같은 레포를 여러 번 읽습니다.
실측으로 1,468 초가 110 초가 된 자리가 이것입니다.

### `plan.md` 의 단계 하나를 끝내면 멈춥니다

**끝까지 가지 않습니다.** `implementer` 는 단계 하나를 커밋하고 돌아옵니다. 그 diff 를
사람이 읽고 다음 단계로 넘깁니다.

무엇을 보는지는 [`ai-slop.md`](../../rules/ai-slop.md) 가 갖습니다 — 주석, 배치, 박힌 상수,
방어 코드. 여기 다시 적지 않습니다.

**왜 끝에 한 번이 아닌가.** 끝에 몰아 보면 diff 가 커서 배치와 상수가 눈에 안 들어오고,
고치자고 하면 그 위에 쌓인 것까지 되돌아갑니다. 실제로 그렇게 쌓인 것을 사람이 납득하지
못해 APP-298 이 통째로 되돌아갔습니다.

**codex 가 이 자리를 대신하지 못합니다.** 리뷰는 P1·P2 를 봅니다. "이 파일에 클래스가
셋" 이나 "상수가 네 파일로 퍼졌다" 는 정확성 결함이 아니라서 거기서 안 걸립니다.

## 2. tester

**부르기 전에 커밋이 실제로 있는지 봅니다.**

```bash
git log --oneline "$(git merge-base HEAD <기준 브랜치>)"..HEAD
git status --short
```

보고의 `DONE` 과 SHA 를 믿지 않습니다 — 이 레포에서 되풀이된 결함 종류가
「자기 보고 신뢰」입니다. 커밋이 없으면 `tester` 가 안 짜인 코드를 덮습니다.
안 커밋한 변경이 남아 있어도 그대로 갑니다. 둘 다 1번으로 돌아갑니다.

`Agent` 도구로 `tester` 를 부릅니다.

**`tester` 는 표를 함께 냅니다.** 사람은 테스트 코드를 읽지 않고 이 표를 읽습니다.

| 무엇을 | 무엇이 깨지면 빨개지나 | 제품 동작인가 |
|---|---|---|

세 번째 칸이 「설정」이나 「CI」 이면 그 테스트는 지웁니다 — 제품이 아니라 장치를 재는
것입니다 ([`testing.md`](../../rules/testing.md) 「걷어내는 것도 tester 의 일입니다」).

**순서는 구현 다음 테스트입니다. TDD 를 쓰지 않습니다.** 이 레포의 일감은 이미 도는
코드의 모양을 바꾸는 것이 대부분이라, 테스트를 먼저 쓰면 아직 정하지 않은 모양에 테스트를
고정시키고 그다음부터는 그 테스트가 설계를 잡습니다. 단계마다 사람이 diff 를 읽는 것도
같은 이유입니다 — 모양을 먼저 합의하고 그 위에 테스트를 얹습니다. superpowers 의
`test-driven-development` skill 을 이 흐름에 끼워 넣지 마세요.

**왜 나누나.** `implementer` 도 테스트를 씁니다. 다른 것은 시선입니다. 짠 사람은 자기
구현이 도는 것을 보고, `tester` 는 무엇이 잘못됐을 때 실패로 잡히는지를 봅니다.
자기가 짠 코드의 실패 경로는 자기 눈에 잘 안 보입니다.

## 3. 검사 넷

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

**거절이면 리뷰로 안 보냅니다.** 통과 못 한 코드를 리뷰에 보내면 지적이 전부 그것으로
덮여서, 정작 봐야 할 설계 문제가 안 보입니다. `implementer` 를 다시 부릅니다.

`pytest` 에 `-m` 을 직접 주지 마세요. `addopts` 의 `not eval` 이 풀려서 과금되는 eval 이
같이 돕니다. 꼭 줘야 하면 `not eval` 을 같이 적습니다.

## 4. PR 을 열고 codex 리뷰

**리뷰보다 PR 이 먼저입니다.** 리뷰 대상이 PR 의 diff 이고 회차 기록이 PR 코멘트라,
PR 이 없으면 리뷰가 남을 자리가 없습니다.

```bash
git push -u origin "$(git branch --show-current)"
gh pr create --base <부모 브랜치 또는 dev> --title "[APP-n] …" --body "…"
```

`gh pr create` 는 upstream 이 없으면 어디로 push 할지 물어서 비대화식으로는 멈춥니다.

**아티팩트를 PR 전에 커밋합니다.** 리뷰 뒤에 붙이면 병합되는 HEAD 가 마지막 리뷰가
본 SHA 와 달라집니다. 제목·본문·`Closes`·아티팩트의 형식은
[`landing-a-pr`](../landing-a-pr/SKILL.md) 이 갖습니다.

```bash
codex review "$(cat .claude/skills/code-review/codex-review-prompt.md)"
```

여기가 유일한 다른 눈입니다. 다른 프로세스이고 다른 모델이라 그것만으로 다른 눈이 됩니다.

**언제 부르고 언제 멈추는지는 여기서 정하지 않습니다.**
[codex 리뷰 프로토콜](../code-review/codex-review-protocol.md)이 갖습니다 — 부르는 조건
(여러 파일·구조·계약이면 부르고, 한 파일 몇 줄이면 안 부릅니다), 회차, 기록, 종료 조건이
전부 거기 있습니다. **같은 규칙을 두 문서가 갖게 하지 않습니다.** 갈라지면 실행하는
쪽이 어느 것을 따를지 못 정합니다.

## 5. 내리기

**`P1`·`P2` 가 0건이면 내립니다.** `P3` 는 병합을 안 막습니다 — `review.md` 에 적고
후속으로 넘깁니다. [`landing-a-pr`](../landing-a-pr/SKILL.md) 이 나머지를 갖습니다 —
squash 본문, 흡수한 자식 이슈 정리, Linear Done. 아티팩트는 4단계에서 이미 실렸습니다.

## 되돌아가는 자리

| 무엇이 | 어디로 |
|---|---|
| `plan.md` 가 없다 | `/moa:plan`. 여기서 멈춥니다 |
| 검사 넷이 거절했다 | 1번. `implementer` 를 다시 |
| **사람이 단계에서 물렸다** | 1번. 그 단계만 다시. 뒤 단계로 넘어가지 않습니다 |
| 리뷰에 `P1`·`P2` 가 남았다 | 1번. 지적을 실어서. **회차가 넘어도 안 넘깁니다** |
| **plan 이 틀렸다** | `/moa:plan` 을 먼저 고칩니다. 코드만 다르게 가면 plan 이 거짓말이 됩니다 |

같은 파일·함수·결함 종류가 3 회째 나오면 패치를 멈춥니다. 그 자리는 설계가 틀린 것이라
조건을 하나 더 붙일 자리가 아닙니다.

## 어긋났을 때 알아채는 법

`plan.md` 없이 `implementer` 를 불렀으면 사람이 승인 안 한 설계가 코드가 됩니다.
단계를 여럿 몰아 커밋했으면 사람이 읽을 크기를 넘긴 것입니다.
`tester` 가 표 없이 테스트만 냈으면 무엇을 쟀는지 아무도 안 본 것입니다.
검사가 거절인데 리뷰를 돌렸으면 지적이 린트로 덮입니다.
`tester` 가 정상 경로만 덮었으면 `implementer` 와 같은 눈으로 본 것입니다.
PR 을 올렸는데 Linear 가 Todo 이면 상태 전이를 빠뜨렸습니다.
