---
name: explaining-with-artifact
description: Use when a PR changes runtime behavior (request sequence, LangGraph state transitions, failure fallback) and is about to merge, to give reviewers a shareable animated view
---

# 아티팩트로 설명하기

> ⚠️ **시험 skill입니다.** 아직 값이 증명되지 않았습니다. 값을 못 하면 쳐냅니다 —
> 폐기 조건과 재검토일은
> [ADR](../../../../docs/decisions/2026-07-23-experimental-review-artifact-skills.md)이 원본입니다.

merge 전에, **런타임 동작이 바뀐 PR**에서 팀원이 볼 애니메이션 아티팩트를 만들어 PR에 링크합니다.
정적 그림으로는 안 보이는 **시간 축의 변화**(요청이 오가는 순서, 상태가 노드마다 바뀌는 모양,
장애가 어디로 새는지)를 움직여서 보입니다.

## 언제 발동, 언제 스킵

```mermaid
flowchart TB
    A{런타임 동작이 바뀌었나<br/>시퀀스·상태 전이·fallback}
    A -->|예| M["아티팩트 만들고 PR에 링크"]
    A -->|아니오| S["스킵하고 그렇게 말한다"]
```

**안 바뀌면 만들지 않습니다.** 문서·하네스·리팩터 PR은 스킵하고 "런타임 변경 없어 스킵"이라고
PR에 적습니다. 정적 mermaid 한 장으로 충분하면 그걸로 끝냅니다 — 아티팩트는 움직임이 값을 할 때만입니다.

## 무엇을 애니메이션하나

| 바뀐 것 | 무엇으로 보이나 |
|---|---|
| 요청 흐름 | 시퀀스가 단계마다 진행되는 애니메이션 |
| LangGraph 상태 전이 | 노드를 지날 때마다 state가 어떻게 바뀌는지 |
| 장애 fallback | 정상 경로 vs 장애 시 갈라지는 경로 |

## 만드는 법

**전제:** 이 하네스 런타임에 `Artifact` 툴과 `artifact-design` skill이 있어야 합니다.
없는 환경이면(공용 하네스가 다른 곳에서 돌 때) 애니메이션 대신 **정적 mermaid를 PR 본문에**
넣고 "아티팩트 툴 없어 정적 그림으로 대체"라고 적습니다.

1. **REQUIRED SUB-SKILL: `artifact-design`을 먼저 엽니다.** 디자인 투자 수준을 그 skill이 정합니다
2. 커스텀 SVG/JS로 위 런타임 동작을 애니메이션하는 자기완결 페이지를 만듭니다 (외부 호스트 금지 — CSP가 막습니다)
3. `Artifact` 툴로 publish합니다. **기본 비공개**입니다 — 사용자가 공유를 정합니다
4. 나온 공유 URL을 **PR 본문**에 링크합니다

## Red Flags

| 신호 | 뜻 |
|---|---|
| 런타임 안 바뀐 PR에 아티팩트를 만듦 | 스킵할 자리입니다. 값을 못 합니다 |
| 정적 mermaid로 될 걸 애니메이션함 | 움직임이 필요할 때만입니다 (YAGNI) |
| 실제 조직·인물·기록을 흉내낸 페이지 | publish 금지입니다 (`Artifact` 규약) |
| 만들고 PR에 링크를 안 함 | 아무도 못 봅니다. 링크가 목적입니다 |
