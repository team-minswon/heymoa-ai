---
date: 2026-08-19
scope: harness
status: active
---
# 하네스는 구현부터만 갖고, 러너 대신 skill 이 순서를 갖는다

`heymoa-harness` 플러그인이 결정·PRD·이슈·spec·plan 을 `/moa:*` 로 갖게 되면서
v004 러너의 앞 절반이 통째로 겹쳤다. `ideate-linear-issue` 는 `/moa:decide`·`/moa:project`
와, `08-design` 은 `/moa:spec` 과, `10-plan` 의 `planner` 는 `/moa:plan` 과 같은 것을 냈다.

겹친 쪽을 걷어내니 워크플로가 하나 남았다. **하나짜리 파이프라인을 위해 셸 2,700 줄이
화면 선언·중첩 소유권·게이트·워크트리 격리·직군 실행기를 유지할 값이 없다.**

## 무엇을 정했나

| | v004 | v005 |
|---|---|---|
| 순서를 갖는 것 | `bin/flow` + `lib/run.sh` | `implementing-an-issue` skill |
| 진입점 | `flow work-an-issue APP-n` | `/implement APP-n` |
| 직군 | 여섯 (`run.sh` + `lib/agent.sh`) | 둘 (`AGENT.md` 만. `Agent` 도구가 부른다) |
| 검사 넷 | `bin/checks` + 트리 해시 캐시 | 명령 한 줄 |
| 계측 | `hooks/record.sh` → `harness/metrics.tsv` | 플러그인 `transition.sh` → `measurements.tsv` |
| 무인 실행 | `work-an-issue-auto` + `approver` | 없다 |
| 셸 | 3,112 줄 | 86 줄 (직군 차단 훅 하나) |

검사 캐시를 지운 것은 러너가 직군마다 검사를 세 번 돌려서 있던 것이기 때문이다.
순서가 skill 하나로 접히면 검사는 끝에 한 번이라 캐시할 대상이 없다.

원장 셋(`findings-ledger.md`·`gates-ledger.tsv`·`metrics.tsv`)을 지웠다. 러너가 쓰던
것이고, 지난 값은 git 히스토리에 있다.

## 무엇을 잃나

- **직군별 토큰 귀속.** `measurements.tsv` 는 state 구간 단위라 "implementer 가 얼마"를
  못 센다
- **게이트와 무인 실행.** 사람이 앉지 않으면 안 돈다
- **워크트리 격리 강제.** 이슈 하나에 워크트리 하나는 그대로지만 러너가 대신 파주지
  않는다 — `implementing-an-issue` 가 사람에게 파라고 말할 뿐이다
- **Bash 로 하네스를 고치는 것.** 훅은 Write·Edit 만 본다. 명령 문자열로 판정하던 때
  리뷰가 다섯 번 뚫었고 `git commit` 을 오차단해서 걷었다. 진짜 관문은 `harness/` 를
  건드린 PR diff 를 사람이 보는 것이다
- **순서 강제.** skill 은 지시이고 셸은 강제였다. 직군을 건너뛰어도 아무것도 안 막는다

## 되돌리는 조건

셋 중 하나라도 관측되면 되돌린다.

```mermaid
stateDiagram-v2
    [*] --> v005
    v005 --> v004: 순서를 건너뛴 회차가 반복된다
    v005 --> v004: 직군 격리가 없어서 사고가 난다
    v005 --> 부분복구: 직군별 토큰이 다시 필요해진다
    부분복구 --> v005: SubagentStop 훅 하나만 되살린다
```

되돌리는 법은 `harness/current` 를 `v004-2026-08-01` 로 돌리고 `.claude/` 심링크와
`settings.json` 의 훅 등록을 되살리는 것이다. v004 는 지우지 않았다.

**"순서를 건너뛴 회차"의 판정 기준을 미리 적어 둔다.** `plan.md` 없이 커밋이 올라오거나,
`tester` 없이 PR 이 열리거나, 검사 넷이 거절인 채로 리뷰를 돈 것이 **세 이슈에서
반복되면** 러너가 없어서 생긴 문제로 본다. 한두 번은 사람의 실수로 본다.
