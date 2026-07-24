---
name: reviewing-before-commit
description: Use when about to git commit in this repo, before staging — to catch layer, security, convention, and correctness problems locally before codex sees them at PR time
---

# 커밋 전 리뷰

> ⚠️ **시험 skill입니다.** 아직 안 밟은 지뢰를 선제적으로 다룹니다. 값을 못 하면 쳐냅니다 —
> 폐기 조건과 재검토일은
> [ADR](../../../../docs/decisions/2026-07-23-experimental-review-artifact-skills.md)이 원본입니다.

커밋 직전, 스테이지 전에 로컬에서 다차원 리뷰를 받습니다.
**codex보다 앞에 섭니다** — codex는 PR·원격에서 보고, 이건 로컬·커밋 전에 봅니다.
원격에 나가기 전에 걸러서 리뷰 왕복을 줄이는 게 목적입니다.

**지적 형식(무엇·어떻게·왜)과 이 레포에서 자주 걸리는 것은
[`AGENTS.md`](../../../../AGENTS.md)가 원본입니다** — 여기 다시 적지 않습니다.
이 skill은 그 리뷰를 **언제·어떤 구조로·무엇에 대고** 돌리는지만 정합니다.

리뷰 대상은 **이 작업에서 만든 변경**입니다.

```bash
git diff dev...HEAD          # 이미 커밋한 것
git diff                     # 아직 안 커밋한 것 (추적되는 파일만)
git status --short           # 추적 안 되는 새 파일까지 — 여기서 빠지면 리뷰 없이 커밋됩니다
```

**새로 만든 파일을 빠뜨리지 마세요.** `git diff`는 추적 안 되는 파일을 안 보여줍니다.
`git status --short`의 `??` 파일을 직접 읽거나 `git add -N <파일>`로 diff에 올려서 봅니다.

## 언제 직렬, 언제 병렬

구조를 상황에 맞춥니다. 병렬을 강제하지 않습니다.

```mermaid
flowchart TB
    A{diff가 작거나<br/>차원이 서로를 참조하나}
    A -->|예| S["직렬 — Agent 1개가<br/>5차원을 순회"]
    A -->|아니오| P["병렬 — 차원당 Agent 1개<br/>(Agent 툴 5개 동시 dispatch)"]
```

- **작은 diff·문서 위주·차원 간 참조**(예: 레이어 지적이 correctness 근거가 됨)면 직렬 1개가 낫습니다. 컨텍스트를 한 번에 쥐고 봅니다
- **크고 독립적인 diff**면 차원당 subagent를 병렬로 띄웁니다. 각 subagent에 diff와 해당 차원 하나만 줍니다

## 5차원

| 차원 | 무엇을 보나 |
|---|---|
| `clean-arch` | 레이어 방향 — `lint-imports`가 강제하는 걸 사람 눈으로도 |
| `clean-code` | 이름·중복·응집. 한 함수가 여러 일을 하나 (lint가 못 잡는 자리) |
| `security` | `toolCredentials` 유출 (CLAUDE.md 규칙 3) |
| `repo-conventions` | 존댓말·명사형 제목·계약 원본 (AGENTS.md·CLAUDE.md) |
| `correctness` | 실제로 터지는가 — "A를 보내면 B가 된다"로 |

## 먼저 훑는 재발 클래스

**[findings 원장](../../../findings-ledger.md)에서 실제로 반복된 것들입니다.** 5차원에 앞서
이것부터 확인하면 codex 회차(1회 약 2분)를 안 씁니다.

| 클래스 | 확인 |
|---|---|
| **예외 격리 누락** | 무인 경로의 외부 호출(subprocess·네트워크·파일)이 전부 격리됐나. 하나의 실패가 루프를 죽이지 않나 |
| **문서·구현 불일치** | 이번 변경이 spec·plan·skill·docstring의 서술과 어긋나지 않나. 고쳤으면 그 문서도 같이 고쳤나 |
| **자기 보고 신뢰** | 세션·에이전트가 보고한 값을 사실 확인 없이 성공 판정에 쓰지 않나 |
| **실패 은폐** | 실패가 종료 코드·리포트에 반영되나. `all([])`처럼 빈 결과가 성공으로 읽히지 않나 |

이 표는 원장이 자라면 갱신합니다 — 상상이 아니라 **관측된 재발만** 올립니다.

## 심각도와 게이트

| 심각도 | 뜻 | 처리 |
|---|---|---|
| Critical | 데이터 손실·시크릿 유출·계약 파괴 | **커밋 전 수정 필수** |
| High | 레이어 위반·명백한 오동작 | **커밋 전 수정 필수** |
| Medium | 냄새·부분적 위험 | 기록하고 후속 |
| Low | 취향·사소 | 기록만 |

Critical/High를 못 고치면 **왜 못 고치는지 사유를 남깁니다.** 이 게이트는 지시 수준입니다 —
git을 막지 않습니다. 스스로 지킵니다.

## codex와 겹치지 않기

codex가 PR에서 잡을 걸 여기서 똑같이 반복하면 값이 없습니다. 이건 **원격에 나가기 전**에
잡아 왕복을 줄이는 자리입니다. 리뷰가 codex 지적과 계속 겹치기만 하면 그게 폐기 신호입니다(위 ADR).

## Red Flags

| 신호 | 뜻 |
|---|---|
| 심각도 없이 "고치면 좋겠다"만 나열 | 게이트가 안 걸립니다. Critical/High를 분리하세요 |
| diff가 큰데 직렬로 대충 훑음 | 독립 차원은 병렬로 각각 깊게 보세요 |
| 리뷰가 매번 codex와 같은 것만 짚음 | 값을 못 하는 겁니다. ADR 폐기 조건을 보세요 |
| 남의 변경까지 리뷰 | 이 작업의 변경만 봅니다 (`git diff dev...HEAD`) |
