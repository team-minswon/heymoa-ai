# codex 리뷰 프로토콜 — CLI만 씁니다

`working-an-issue`의 "5. 내립니다"에서 분리한 상세입니다. codex 리뷰를 어떻게
돌리고, 반복하고, 기록하고, 언제 병합해도 되는지를 다룹니다.

## 왜 CLI만인가

GitHub `@codex review`(cloud 봇)는 왕복이 5~15분이라 반복 수정마다 느립니다.
**cloud 리뷰는 쓰지 않습니다.** 리뷰는 전부 로컬 `codex review` CLI로 돌립니다 —
즉시 나오고, 왕복이 없고, 회차를 우리가 통제합니다.

## 절차

```mermaid
flowchart TB
    O[PR 오픈] --> L["`codex review --base dev` (CLI)"]
    L --> R{P1·P2 지적 있나}
    R -->|예| F["고친다 + 커밋<br/>+ 회차를 PR 코멘트로"]
    F --> L
    R -->|아니오| M[병합]
```

1. PR을 열면 **`codex review --base dev`**로 브랜치를 리뷰합니다. GitHub 봇(`@codex review`)은 부르지 않습니다
2. 지적을 고치면 **다시 `codex review --base dev`**. P1·P2가 없어질 때까지 반복합니다
3. **회차마다 기록합니다 — 회차 서사용 새 레포 파일을 만들지 않습니다.** 지적은 그 회차 결과를
   **PR 코멘트**로 남기고, 무엇을 왜 고쳤는지는 **커밋 메시지**에 남깁니다. 이미 있는 표면만 씁니다.
   **예외 하나:** 지적의 파일·등급·클래스·증상은 [`harness/findings-ledger.md`](../../../findings-ledger.md)
   원장에 한 행씩 append합니다 — 재발 관측용 데이터이지 회차 기록이 아닙니다
4. P1·P2가 0건이면 병합합니다

## `codex review` CLI 사용법

**리뷰 지침(프롬프트)을 반드시 함께 넘깁니다.** 기본 리뷰는 레포 맥락이 없어 오탐이 납니다
(예: 런타임에 있는 툴을 없다고 지적). 프롬프트 원본은
[`codex-review-prompt.md`](codex-review-prompt.md)이고, **리뷰 범위(dev 대비 diff)를 프롬프트
첫 줄에 담고 있습니다.**

```bash
codex review "$(cat .claude/skills/working-an-issue/codex-review-prompt.md)"
```

> ⚠️ `codex review`는 **`--base`/`--uncommitted`/`--commit`과 프롬프트를 같이 못 씁니다**
> (`error: --base cannot be used with [PROMPT]`). 그래서 범위 플래그 대신 **범위를 프롬프트
> 문장으로** 적습니다. 커밋 안 한 변경만 보려면 프롬프트 첫 줄을 "커밋 안 한 변경을
> 리뷰해 주세요"로 바꿔 넘깁니다.

PR마다 **특히 봐줬으면 하는 곳**이 있으면 프롬프트 뒤에 한 줄 덧붙입니다.

**새로 만든 파일은** 커밋한 뒤 리뷰하거나 `git add -N <파일>`(intent-to-add)로 diff에 올립니다.

## PR 코멘트 형식

회차마다 PR에 이렇게 남깁니다(`gh pr comment`).

```markdown
codex CLI 리뷰 회차 N — HEAD `<SHA>`
- P1: 무엇
- P2: 무엇
- 없으면 "P1·P2 없음"
```

처리(무엇을 왜 고쳤나 / 반려면 사유)는 커밋 메시지에 남깁니다.

## Red Flags

| 신호 | 뜻 |
|---|---|
| `@codex review` cloud 봇을 부름 | 왕복이 느립니다. 우리는 CLI만 씁니다 |
| CLI 리뷰 회차를 아무 데도 안 남김 | 무엇이 걸렸는지 남이 못 봅니다. PR 코멘트로 남깁니다 |
| 회차 기록용 새 레포 파일을 만듦 | 커밋·PR과 같은 사실이 세 곳이 됩니다. PR 코멘트 + 커밋만 씁니다 |
| P1·P2가 남았는데 병합함 | 게이트를 안 지킨 겁니다 |
