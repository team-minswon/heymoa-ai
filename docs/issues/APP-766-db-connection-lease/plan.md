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
| 0 | `0021_run_leases`: 회의·프로젝트 분석 실행 `lease_expires_at`(실시간은 0020 의 열린 시도 인덱스, 1′) | alembic up/down |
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

## 결정과 합의

조사(R1 임대 · R2 체크포인터 · R3 연결 스코프)와 구현 갈래(A 실시간 · B 분석 · D 연결 소스·스코프 · F 채팅·체크포인터)가
같은 쟁점을 따로 보고, 어긋나면 근거로 정한다. 끝나면 반대 계열(Codex) 교차 리뷰가 한 번 더 본다.

| # | 쟁점 | 정한 것 | 근거 | 상태 |
|---|---|---|---|---|
| 1 | 겹침 막기 | advisory lock 을 행 임대로. SQL 한 벌(`PgRowLease`)을 진행 행·실행 행·채팅 턴 표가 같이 쓴다 | 부하: 트랜잭션 중 대기 7.54 → 0.61 · R1: 잡을 때마다 새 토큰(fencing, 결과 쓰기에도 `AND lease_owner=$token`), TTL 60초 + 20초 연장(0행이면 그 단위 취소, DB 오류면 TTL 까지 계속), DB `now()`, `lease_until` 인덱스 없음(HOT) — pg-boss·Oban·procrastinate·Kleppmann | 합의 |
| 2 | 임대 표 | 테이블마다 칸(0021), 채팅은 작은 표 하나 | 표적 변경(이미 짠 A·B 유지) | 합의 |
| 3 | 잡혀 있을 때 | 실시간·색인 건너뜀 · 분석 되돌림(결과 값) · 채팅 기한 있는 대기 | 각 lane 의 재시도 주체 · 채팅은 200ms→1s 폴링 + 기한, LISTEN/NOTIFY·FIFO 는 두지 않음(연결 점유·커밋 직렬화, 턴 빈도 낮음) | 합의 |
| 4 | 연결 | lane 별 연결 소스(세마포어) + `UnitOfWork.stage()` 단계당 `AsyncConnection` 하나 | 부하: cycle 당 세션 12~14번, 풀 14 가득 · R3: contextvar 에 `(task, conn)` + token reset, 세마포어는 첫 연결 때 한 번·`asyncio.timeout(pool_timeout)`, 몫 합 ≤ 풀 − 1, commit 실패는 올림, 202 전 commit 은 `Depends(scope="function")` | 합의 |
| 5 | 체크포인터 | Postgres 유지, 우리 저장기가 풀 모드에서 락 없이 작업마다 연결 하나 · `durability="exit"` · `statement_timeout` | 저장기 락이 전 채팅 직렬화(`aio.py:59,374`) · R2: 풀 모드에서 락이 지키는 정확성 없음(원자성은 `conn.pipeline()`), `_cursor` 만 재정의(upstream #7259·PR #7269 와 같은 판단, 병합되면 걷음), `statement_timeout` 은 풀 `options`, exit 모드의 저장 실패는 우리 저장기가 로그로 남김 | 합의 |
| 6 | 주입·캐시 | 만드는 자리는 `container()` 하나, 한 벌이어야 할 것은 한 번 만들고 닫는다. 순수 계산만 `functools.lru_cache` | 임베딩 클라이언트 8벌·판정 httpx 2벌 누수 | 합의 |
| 7 | 오류와 로그 | 쓸모없는 검증·실패 지점은 두지 않는다(새 예외는 호출자가 다르게 처리해야 할 때만). 결과는 스코프가 한 줄로, 반복은 접는다 | 사용자 원칙, 운영 로그 discovery 398줄 | 합의 |
| 8 | 이번에 안 하는 것 | 고정 풀(`max_overflow=0`) — `max_connections` 확인 뒤 · 체크포인트 보존 정책 — 사람 결정 | | 보류 |

### 2026-09-29 ponytail 재검토 — 있는 것으로 푼다

사용자 결정: 새로 만들던 틀은 버리고 쓸모 있는 것만 흡수한다. 위 표의 1·3·4 는 아래가 덮는다.

| # | 쟁점 | 정한 것 | 근거 |
|---|---|---|---|
| 1′ | 실시간 겹침 | **0020 의 부분 유니크 인덱스(`status='STARTED'`, 회의당 열린 시도 하나)가 곧 잠금.** 모델 호출 전에 `STARTED` 를 넣고, 충돌하면 그 태스크는 멈춘다. 죽은 태스크의 `STARTED` 는 `started_at` 이 cycle 상한보다 오래됐을 때만 기존 회수(`recover_attempt`)가 닫는다. 임대 칸·연장 없음 | procrastinate 부분 유니크 인덱스, 이미 있는 칸 |
| 1″ | 분석 겹침 | SQS 가시성이 임대. DB 는 시작 때 `lease_expires_at = now() + 한 판 기한` 을 **한 번만** 적고 연장하지 않는다. 결과 쓰기의 주인 비교 유지 | 한 판 기한이 코드로 강제됨, ShedLock `lockAtMostFor` |
| 3′ | 채팅 겹침 | Valkey `SET chat:{id} token NX PX <턴 상한>`, 놓기는 토큰이 같을 때만. Postgres 연결 0 | Valkey 가 이미 채팅 경로에 있음 |
| 4′ | 연결 | 연결 소스·UoW·contextvar·세마포어 틀은 **넣지 않는다.** 풀 대기가 지표(`heymoa.db.pool.checked_out`)에 보일 때 넣는다 | 잠금 제거 뒤 N=100 풀 대기 0·간격 p95 평평(실측) |
| 흡수 | D 에서 | 임베딩·판정 클라이언트 한 벌과 닫기, 삭제 스윕 건너뛰기, 백그라운드 작업 죽음 로그 · 교훈: Core 는 모르는 키를 조용히 버린다 | D 갈래 b2c8a671·80892829·c42a2ac9 |

### 2026-09-30 필요성 판단(ponytail) — 목표 ①100건 무지연 ②오류 지점 ③유지보수

| 남김 | 되돌림·멈춤 | 보류 |
|---|---|---|
| 열린 시도로 겹침 막기 · tick 장벽 제거 · 동시 상한 분리 · 흐름 결함 P1/P2 · 관계 이력 증분 · 부하 하네스(A) / 분석 한 번 적는 만료 · 큐 지표(B) / Valkey 턴 잠금 TTL 300초 · `statement_timeout`(F) / 임베딩·판정 한 벌 · 스윕 건너뛰기 · 작업 죽음 로그(D) / 오류 위치 `where`·`fields`(G) / `@on_error`·HTTP 예외 매핑표·`@translates`(R-core) / 규칙 중복 한 곳으로(S7) | 토큰·프롬프트 캐시(A) · 체크포인터 `_cursor` 재정의 · `durability="exit"` · 턴 상한 강제(F) · `@transactional`·`@observed`·`@claimed`·Container 재작성(R-core) · S6 | `@periodic`/`@consumer` · 코드 복제(URL 검사·보관본 파싱·`parsing_error`) · 설정 재읽기·`ToolDeps` 분리 |

## 큰 그림 점검 (단계마다)

사용자 지시(2026-09-30): 각 과정에서 큰 그림에서 적절한지 확인한다. 목표는 셋 — ① 회의 100건을 DB 잠금 지연 없이 ② 로그로 오류 지점을 찾는다 ③ 사람이 유지보수한다.

| 언제 | 누가 | 무엇을 묻나 |
|---|---|---|
| 설계를 정하기 전 | 주 세션 | 목표 셋 중 무엇을 푸나 · 이미 있는 것으로 되나(ponytail 사다리) · 실측 근거가 있나 |
| 갈래가 끝날 때(보고) | 그 갈래 | 아래 다섯 줄 자기 점검을 보고 끝에 붙인다 |
| 갈래를 합치기 전 | 새 문맥의 검토자(구현한 적 없는 에이전트) | 같은 다섯 줄을 독립적으로 판정. 어긋나면 합치지 않고 되돌림·축소 목록을 낸다 |
| 합친 뒤 | 주 세션 | 부하 하네스·pair 로 목표 ①②를 수치로, 지운 줄 ≥ 더한 줄로 ③을 판정 |

**다섯 줄 자기 점검**
1. 목표: 이 변경이 ①②③ 중 무엇을 푸나(없으면 되돌림 후보)
2. 필요성: 이미 있는 것·더 단순한 것으로 되지 않나
3. 실패 지점: 새로 생긴 실패 경로·예외·설정 값은 몇 개인가, 없앤 것은 몇 개인가
4. 구조: 규칙이 한 곳에 있나, 경계(안쪽은 올리고 경계에서만 잡음)를 지키나, 사람이 위에서 아래로 읽히나
5. 비용: 지운 줄 / 더한 줄, 다른 갈래와 겹치는 파일

## 접기 한 벌로 옮길 대상

이어진 실패 로그 접기가 `RepeatedFailureLog`(`application/services/repeated_failures.py`) 밖에 두 벌 더 있다.
통합에서는 그대로 합쳤고, 한 벌로 옮기는 것은 별도 작업이다.

| 어디 | 무엇 | 들어온 커밋 |
|---|---|---|
| `workers/live_dispatch.py` `_resume_failed` | 인증 차단 lane 되살리기 실패를 같은 오류 종류면 한 번만 | live-lease 7de800a6 |
| `live_dispatch/service.py` `_FoldedLog` | discovery 이어진 실패를 첫 줄·회복 줄로 | live-lease d76f7a3c |
