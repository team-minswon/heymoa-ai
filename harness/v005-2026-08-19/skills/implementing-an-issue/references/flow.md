# 구현 흐름

```mermaid
flowchart LR
    P{"`plan.md`<br/>있나"} -->|없다| M["/moa:plan 으로 돌려보낸다<br/>여기서 멈춘다"]
    P -->|있다| B{이슈 워크트리<br/>안인가}
    B -->|아니다| BR[워크트리를 파고<br/>Linear 를 In Progress 로]
    B -->|맞다| I
    BR --> I["단계 하나를 구현한다"]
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
    R -->|예| RV[상대 제공자의 CLI 리뷰]
    RV -->|"`P1`·`P2` 남음"| I
    RV -->|"`P1`·`P2` 0건"| L["landing-a-pr<br/>squash · Linear"]
```

## 0. 워크트리

해당 이슈의 워크트리에서 작업 중이면 그대로 진행합니다. 아니면 워크트리를 만듭니다.

```bash
git worktree add ../heymoa-ai-app-<번호> -b <type>/app-<번호>/<영문-slug> <기준 브랜치>
```

**살아 있는 부모 브랜치가 있으면 거기서 갈라집니다.** 부모가 이미 Done 이거나 부모가 없으면
프로젝트 브랜치이고, 그것도 없으면 `dev` 입니다 — 끝난 이슈의 브랜치는 삭제돼서 거기서
갈라질 수가 없습니다. `.env` 는 워크트리에 안 따라오므로 옮깁니다.

워크트리를 만들 때 Linear 를 In Progress 로 옮기고 착수 댓글을 답니다.

## 1. 단계 하나를 구현한다

`plan.md` 의 「순서」에서 **다음 단계 하나만** 합니다. 무엇을 적고 무엇을 내는지는
[`step.md`](step.md)를 따릅니다.

끝까지 가지 않습니다. 단계 하나를 커밋하고 멈춥니다.

## 2. 사람이 diff 를 읽는다

`git show` 로 해당 커밋의 diff를 사용자에게 보여 줍니다. 보는 목록은
[`ai-slop.md`](../../../rules/ai-slop.md) 입니다.

**왜 끝에 한 번이 아닌가.** 끝에 몰아 보면 diff 가 커서 배치와 상수가 눈에 안 들어오고,
고치자고 하면 그 위에 쌓인 것까지 되돌아갑니다. 실제로 그렇게 쌓인 것을 사람이 납득하지
못해 APP-298 이 통째로 되돌아갔습니다.

**피어 리뷰가 사람의 확인을 대신하지는 못합니다.** 리뷰는 P1·P2 를 봅니다. "이 파일에 클래스가 셋"
이나 "상수가 네 파일로 퍼졌다" 는 정확성 결함이 아니라서 거기서 안 걸립니다.

수정 요청을 받으면 해당 단계만 다시 진행합니다. 뒤 단계로 넘어가지 않습니다.
남은 단계가 있으면 1번으로 돌아갑니다.

## 3. tester

**부르기 전에 커밋이 실제로 있는지 봅니다.**

```bash
git log --oneline "$(git merge-base HEAD <기준 브랜치>)"..HEAD
git status --short
```

보고의 `DONE` 과 SHA 를 믿지 않습니다 — 이 레포에서 되풀이된 결함 종류가 「자기 보고 신뢰」
입니다. 커밋이 없으면 `tester`가 구현되지 않은 코드를 대상으로 테스트하게 됩니다.
커밋이 없거나 미커밋 변경이 남아 있으면 모두 1번으로 돌아갑니다.

Claude에서는 `Agent`, Codex에서는 [Codex 연결 안내](../../../../../.agents/README.md)의
서브에이전트 도구로 `tester`를 부릅니다. 산출물 형식은 [`tests.md`](tests.md)를 따릅니다.

## 4. 검사 넷

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

**검사에 실패하면 리뷰를 진행하지 않습니다.** 통과 못 한 코드를 리뷰에 보내면 지적이 전부 그것으로
덮여서, 정작 봐야 할 설계 문제가 안 보입니다. 1번으로 돌아갑니다.

`pytest` 에 `-m` 을 직접 주지 마세요. `addopts` 의 `not eval` 이 풀려서 과금되는 eval 이
같이 돕니다. 꼭 줘야 하면 `not eval` 을 같이 적습니다.

## 5. PR 을 열고 교차 피어 리뷰

**리뷰보다 PR 이 먼저입니다.** 리뷰 대상이 PR 의 diff 이고 회차 기록이 PR 코멘트라, PR 이
없으면 리뷰가 남을 자리가 없습니다.

```bash
git push -u origin "$(git branch --show-current)"
gh pr create --base <부모 브랜치 또는 프로젝트 브랜치> --title "[APP-n] …" --body "…"
```

`gh pr create` 는 upstream 이 없으면 어디로 push 할지 물어서 비대화식으로는 멈춥니다.

**아티팩트를 PR 전에 커밋합니다.** 리뷰 뒤에 붙이면 병합되는 HEAD 가 마지막 리뷰가 본 SHA
와 달라집니다. 제목·본문·`Closes`·아티팩트의 형식은
[`landing-a-pr`](../../landing-a-pr/SKILL.md)를 따릅니다.

작성 주체가 Codex면 Claude CLI, Claude면 Codex CLI를 사용합니다.
명령과 도구 제한은 [교차 리뷰 실행](../../code-review/peer-review.md)을 따릅니다.

**언제 부르고 언제 멈추는지는 여기서 정하지 않습니다.**
[공통 리뷰 프로토콜](../../code-review/codex-review-protocol.md)을 따릅니다. 같은 규칙을 두
문서에 중복해서 적지 않습니다.

## 6. 내리기

`P1`·`P2` 가 0건이면 내립니다. `P3` 는 병합을 안 막습니다 — `review.md` 에 적고 후속으로
넘깁니다. 나머지 절차는 [`landing-a-pr`](../../landing-a-pr/SKILL.md)를 따릅니다.

## 되돌아가는 자리

| 무엇이 | 어디로 |
|---|---|
| `plan.md` 가 없다 | `/moa:plan`. 여기서 멈춥니다 |
| **사용자가 해당 단계의 수정을 요청했다** | 그 단계만 다시. 뒤 단계로 넘어가지 않습니다 |
| 검사 넷에 실패했다 | 1번 |
| 리뷰에 `P1`·`P2` 가 남았다 | 1번. 지적 내용을 함께 전달합니다. **회차가 넘어도 안 넘깁니다** |
| **plan 이 틀렸다** | `/moa:plan` 을 먼저 고칩니다. 코드만 바꾸면 plan과 구현이 달라집니다 |
