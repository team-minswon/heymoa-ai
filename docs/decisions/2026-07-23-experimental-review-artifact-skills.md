---
scope: harness
status: reverted
---

# 선제 리뷰·아티팩트 skill 도입과 되돌림 조건

## 결정

harness v002에 skill 둘을 **시험**으로 얹습니다.

- `reviewing-before-commit` — 커밋 직전 로컬 다차원 리뷰 (codex보다 앞)
- `explaining-with-artifact` — 런타임이 바뀐 PR에서 merge 전 애니메이션 아티팩트

둘 다 **skill 형태**로 넣습니다. hook(자동 실행)도, agent 정의도, 스크립트도 아닙니다.

## 근거

v001 하네스에는 리뷰·설명 단계가 비어 있었습니다. 다만 두 skill은 **선제적**입니다 — 아직
실제로 밟은 지뢰가 아니라, 있으면 좋겠다는 판단으로 넣습니다. 이건 하네스 철학("실제로
밟은 지뢰만 적는다, 상상으로 쓴 규칙은 없는 것보다 나쁘다")·writing-skills Iron Law
("실패 베이스라인 없이 skill 없음")와 정면으로 충돌합니다.

그래서 **관리되는 실험**으로 넣습니다. 가장 얇은 형태로 넣고, 값을 증명하면 굳히고, 못 하면 쳐냅니다.

## 왜 skill이지 hook·agent·script가 아닌가

| 대안 | 왜 지금은 아닌가 | 승격 조건 |
|---|---|---|
| hook (커밋마다 자동 리뷰) | 5차원 리뷰를 매 커밋 강제하면 비싸고 시끄럽습니다. 승인은 값진 것입니다 | 값이 증명되면 "리뷰 돌렸나?" 텍스트 리마인더 hook만 (전체 리뷰는 여전히 skill) |
| agent 정의 (`.claude/agents/`) | 아직 안 밟은 지뢰에 고정 인프라를 붓는 것입니다 | dogfood·실사용이 값을 증명하면 named reviewer agent로 |
| script | 리뷰·아티팩트는 판단이라 문서가 맞습니다. 스크립트는 기계적 규칙일 때만 | 해당 없음 |

## 되돌리는 조건 (관측 신호)

```mermaid
stateDiagram-v2
    [*] --> 시험
    시험 --> 안정: 값을 증명함
    시험 --> 폐기: 아래 신호
    폐기 --> [*]: SKILL.md + 심링크만 제거
```

- **`reviewing-before-commit`**: 3이슈 연속 Critical/High를 0건 내거나, codex가 잡은 걸
  사전에 못 잡으면 → 폐기
- **`explaining-with-artifact`**: 5 PR 동안 아무도 아티팩트를 참조·언급하지 않으면 → 폐기

폐기는 쌉니다. 자체 코드가 없어 SKILL.md 2개와 심링크 한 줄만 지우면 끝납니다.

## 재검토일

**2026-08-23** (+1개월). 그날 각 skill의 status를 `active`(안정 승격) 또는 `reverted`로
옮깁니다. 잠정 결정이 방치돼 영구 규칙처럼 굳는 것을 막습니다.

## 첫 데이터포인트

APP-135 자신의 diff를 `reviewing-before-commit`로 dogfood했습니다. 결과는
[`docs/issues/APP-135-harness-v2/dogfood.md`](../issues/APP-135-harness-v2/dogfood.md).

## 결과 — 둘 다 폐기했다 (2026-07-25)

재검토일(2026-08-23)을 기다리지 않았다. 폐기 조건에 먼저 걸렸다.

**`reviewing-before-commit`** — "codex가 잡은 걸 사전에 못 잡으면 폐기"에 걸렸다.
APP-151·163·167을 진행하는 동안 codex가 50건 넘게 잡았는데, 이 skill은 한 번도 실제로
돌지 않았다. 커밋 직전에 열게 되어 있었지만 아무도 열지 않았다.

**`explaining-with-artifact`** — "5 PR 동안 아무도 아티팩트를 참조·언급하지 않으면 폐기"에
걸렸다. PR #23·#24·#25·#26 네 건 모두 "런타임 변경 없음"으로 건너뛰었다. 이 하네스 작업은
서비스 코드를 거의 안 건드려서, 이 skill이 값을 낼 자리가 애초에 없었다.

살아남은 것은 있다. `reviewing-before-commit`의 5차원과 되풀이된 결함 목록은
[`code-review` skill](../../harness/v002-2026-07-23/skills/code-review/SKILL.md)로 옮겨
codex와 리뷰 subagent가 함께 쓴다. 커밋 전에 혼자 도는 절차 대신, 리뷰하는 쪽이 읽는 문서가 됐다.

**되돌리려면**: 서비스 코드를 자주 고치게 되고 런타임 동작이 바뀌는 PR이 늘면
`explaining-with-artifact`를 다시 본다. 커밋 전 자가 점검은 되살리지 않는다 —
같은 일을 두 번 하는 자리였다.
