# APP-165 — work 루프의 이슈 선점

## 문제

`work`가 Todo 이슈를 고른 뒤 선점 없이 최대 1시간짜리 워커(과금)를 띄운다. 두 run이
겹치면 같은 이슈에 worktree·세션·PR이 두 벌 생긴다. `skipped` 집합은 프로세스 안에서만
유효하다. `harness-work` skill 경로는 선택 직후 In Progress 전이로 사실상 선점하지만,
키 기반 `work` 경로에는 그 단계가 없다.

## 결정

워커 실행 전에 **fresh 상태 확인 + In Progress 전이**를 선점으로 삼는다.

```mermaid
sequenceDiagram
    participant A as work #1
    participant B as work #2
    participant L as Linear
    A->>L: Todo 조회 → APP-N
    B->>L: Todo 조회 → APP-N
    A->>L: claim: 재조회(Todo 확인)→In Progress
    L-->>A: true
    B->>L: claim: 재조회 → 이미 In Progress
    L-->>B: false
    Note over B: skip — 세션·과금 없음
    A->>A: worktree·세션
```

| 항목 | 결정 | 근거 |
|---|---|---|
| 선점 위치 | 드라이버(`work`), 워커 실행 직전 | 과금이 시작되기 전이어야 한다 |
| 선점 수단 | `LinearClient.claim()`: `_resolve`로 fresh 상태 재조회 → Todo가 아니면 `False`, Todo면 In Progress 전이 후 `True` | 재조회~전이 사이 경합은 남지만 이슈가 완전 원자성을 요구하지 않는다. 조회 한 번으로 상태와 stateId를 같이 얻는다 |
| claim `False` (다른 run이 선점) | `skipped`에 넣고 다음 이슈로. `results`에 세지 않는다 | 다른 run의 정상 진행이지 이 run의 실패가 아니다 |
| claim 예외 (Linear 장애) | `results`에 실패로 집계하고 `skipped` 후 다음 이슈로. 단 Todo 복귀·댓글은 안 한다 | 미집계면 전건 실패 시 `all([])` 참으로 exit 0(거짓 성공)이 난다. 전이 성공 여부가 불확실해(응답만 유실됐을 수 있음) 복귀하면 다른 run의 선점을 밟고, Linear가 방금 던졌으니 댓글도 대개 실패한다 |
| 선점 해제 | 실패 경로의 Todo 복귀를 **드라이버가 단독으로** 한다. work 워커 세션은 복귀하지 않는다(프롬프트로 금지) | 세션과 드라이버가 둘 다 복귀하면 그 사이 다른 run B가 재선점한 뒤 뒤늦은 복귀가 B의 선점을 푼다 |
| 완전한 락(CAS) | 안 한다 | 이슈 "조심할 것": 실용 목표는 중복 과금·PR 방지. 필요해지면 별도 수단 |

## 하지 않는 것

- Linear에 CAS가 없으므로 재조회~전이 사이의 짧은 경합 창은 수용한다
- `run-one` 경로는 손대지 않는다 — 선점(In Progress 전이)은 harness-work skill의 세션이 이미 한다
- `linear.py` CLI에 claim 서브커맨드를 추가하지 않는다 — 쓰는 곳이 없다
