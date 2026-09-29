# APP-766 모델 호출 동안 DB 연결을 쥐지 않는 구조 — 구현 계획

이슈: [APP-766](https://linear.app/minswon/issue/APP-766) · 브랜치 `fix/app-766/db-connection-lease` → `dev`

advisory lock 이 모델 호출 내내 연결을 쥐는 자리를 행 임대로 바꾸고, lane 별 연결 몫을 실제로 강제한다.
참고 구현은 `fix/app-600/live-lease`(실시간)·`fix/app-600/chat-analysis-lease`(분석·채팅)이고 기준이
e0864fc9 라 새 dev 위에서 다시 짠다. 수치 근거는 이슈 본문(부하 하네스, 모의 LLM 회의 100건).

```mermaid
flowchart LR
    M[0 마이그레이션 0021] --> A[A 실시간 임대 · tick 장벽 제거 · 부하 하네스]
    M --> B[B 분석·프로젝트 실행 임대 · 채팅 동시 상한]
    A --> C[C lane 몫 세마포어 · 중복 조회 제거]
    B --> C
    C --> V[V 섞인 부하 재측정 · pair]
```

| 단계 | 무엇 | 판정 |
|---|---|---|
| 0 | `0021_run_leases`: `live_context_progress.lease_owner·lease_until`, 회의·프로젝트 분석 실행 `lease_expires_at` | alembic up/down |
| A | 실시간 lane·색인 작업의 `PgSingleFlight` → `PgLeaseSingleFlight`, 임대 중 회의는 상태 조회에서 거름, 동시 상한을 연결 몫에서 분리, `serving()` 으로 tick 장벽 제거, `tests/load` 하네스 | 단위·통합, 부하 N=100 간격 p95 ≈ N=25 |
| B | 회의 분석 실행 임대(APP-756 의 자리 세기·종료 순서 위), **임대는 짧게 잡고 도는 동안 연장**, **예외가 나면 그 자리에서 놓기**, 프로젝트 분석도 같은 실행 임대, 채팅 턴은 잠금 앞 동시 상한 | 단위·통합, 태스크가 죽은 뒤 재실행이 서버 기한(420초) 안 |
| C | lane 별 연결 몫을 세마포어로 강제(엔진 하나 유지), 임대를 잡으며 상태를 돌려받아 상태 읽기 한 번, 대기 칸이 없으면 조회 건너뛰기 | 부하에서 lane 몫 초과 0 |
| V | 부하 하네스에 분석·채팅 부하를 섞어 재측정, 검사 넷·통합·pair | 이슈 완료 기준 |

**이번에 안 하는 것**(사용자 결정 뒤): cycle 세션을 단계당 하나로(port 모양 변경), 고정 풀(`max_overflow=0`, 운영
`max_connections` 확인 필요), 채팅 턴 잠금 자체를 임대로(폴링 비용 판단).

A 와 B 는 파일이 겹치지 않게 나눈다 — A 는 `live_dispatch/`·`persistence/live/`·`workers/live_*`·
`container/lanes.py` 의 실시간 조립, B 는 `meeting_*`·`project_analysis*`·`chat_message.py`·
`limited_single_flight.py`·`container/lanes.py` 의 분석·채팅 조립. `heymoa.yml`·`runtime.py` 는 둘 다 건드리니
합칠 때 손으로 맞춘다.
