# APP-773 두 단계 분류 — 추출과 정밀 판정

## 왜

한 프롬프트에 추출과 정밀 거르기를 함께 시킨 실험(v1~v6)에서 잡음과 없는 결정은 55~70% 줄었지만 놓친
결정·할 일이 2.4배(13회의 두 회차 합 12 → 29)였다. 두 역할을 노드 둘로 가른다.

## 결정

| 무엇 | 결정 |
|---|---|
| 추출 | 운영 프롬프트 `live/context` 그대로. 재현율 우선 |
| 정밀 판정 | 분류 그래프의 새 노드 `precision-judge`. 새 결정·할 일·현안을 한 호출로 유지·종류 변경·버림 |
| 판정 기준 | `prompts.yml` 의 `live/precision`. v5 의 거르기 규칙(진행 잡음·받아들이는 말 없는 외부 권유·허락하는 조언·투표 중 개인 선호)을 옮기고, 자기 약속·진행자 배정은 할 일, 확신이 없으면 남김 |
| 실패 | 호출 실패·상한 초과·항목 전부 틀림이면 추출 결과 그대로. 틀린 항목만 버리고 그 명제는 남김 |
| 정책 | `live.yml` 의 `precision_judge`, **기본 켬**, `judge_source: model` |
| Jev | 코드는 둔다. `judge_source: model` 이면 새 명제 거름에서 빠지고 관계에만 쓴다 |
| 관측 | `LiveClassifierObserver.judged` 가 판정 수·실패를 지표와 로그로 |

## 순서

```mermaid
flowchart LR
    A[정책·판정 적용 함수<br/>application] --> B[출력 스키마·호출<br/>agent/live] --> C[그래프 노드·관측] --> D[조립: Jev 거름 전환] --> E[재생 팔·문서]
```

## 되돌리는 조건

실제 회의 재생(`tests/replay/arms.py --arm two-stage` 와 `deploy-after` 맞대기)에서 놓친 결정·할 일이
판정 없는 추출보다 늘면 `judge_source: jev` 로 돌린다. 끄지 않고 판정 기준을 먼저 고친다(사용자 방침).
