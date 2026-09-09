# APP-461 규칙 재검토

## 프로젝트 실행 관측 — 커밋 전 점검

작성 Codex, 점검 Claude CLI. 기준 `9154072`, diff SHA-256
`c5027c20f2c8ba6956ad6fdff7aa4570c1a330b5d9f92fbee9f756136823197d`.
범위는 실행 서비스·단계 보고·observer·container 연결과 관련 검사다. 전체 PR 리뷰는 아니다.
CLI 종료 0, is_error=false, P1·P2 0건이다.

수용: 중복 서비스 로그 제거, __all__ 명시, 주입 시계의 125ms 검증, 관련 결과 단언 묶음.
가변 보고 객체는 현재 두 실패 경로 모두 사유를 설정하며 observer 호출 뒤 수정하지 않는다.
추가 불변 타입 도입은 현재 결함 재현이 없어 보류한다. asyncio 외 취소는 이 FastAPI 실행 경로의 대상이 아니다.
수용 후 변경은 관련 검증을 다시 수행하며 다음 교차 점검에 포함한다.

관련 PG·observer 12개 통과. 실패/취소를 success로 바꾸는 메모리 내 변이에서 3개가 실패했다.
관측과 별도로 실제 PG 연결 2개를 서로 다른 두 실행의 advisory lock이 점유하면
둘 다 후속 상태 조회에서 pool timeout이 발생함을 재현했다. 다음 구현에서 수정한다.

## 점검 원문

검토를 마쳤습니다. 확인 대상 다섯 항목의 판정과 지적을 한 번에 드립니다.

**확인 항목 판정**

| 항목 | 판정 | 근거 |
|---|---|---|
| 실행 절차 의미 변경 | 없음 | `_measure` 는 예외를 전부 재전파하고 `finally` 에서 동기 호출만 합니다. lock 안에 새 await 지점이 생기지 않았습니다 (`project_execution.py:122-144`) |
| 멱등성 | 유지 | `_load(previous)` 는 같은 `run_id` 로 조회하고, `accept` 재접수 경로는 그대로입니다 (`:57-63`, `:115-120`) |
| 취소 | 별도 outcome | `CancelledError` → `cancelled` 뒤 재전파 (`:130-133`). 삼키지 않으니 `concurrency.md` 「취소는 삼키지 않습니다」에 맞습니다 |
| 저장과 전달 분리 | 유지 | `save_result` 와 `callback` 이 각각 다른 stage 로 재지고, callback 실패는 TERMINAL 보관 뒤에 납니다 (`:97-98`, `:77-78`) |
| 관측 실패 격리 | 됨 | observer 예외는 `Exception` 만 잡아 debug 로 접습니다 (`:141-144`). 통합 테스트가 보관·재전달 유지까지 확인합니다 |
| 비밀·본문 | 없음 | 라벨은 `purpose`·`stage`·`outcome`·`error_type` 넷이고, `error_type` 은 예외 클래스명 또는 우리가 만든 코드 상수(`NEW_SOURCE_REQUIRED`·`NOT_READY`·`GENERATION_FAILED` 등)뿐입니다. server 문구가 흘러드는 자리는 없습니다 |
| DI | 됨 | container 가 observer 를 만들고 bound method 를 주입하며, `monotonic` 은 live_dispatch 와 같은 모양입니다 (`lanes.py:254`, `service.py:98`) |

**지적**

- [P3][local] 보고 객체가 가변이라 「실패인데 error_type 없음」이 표현 가능한 상태입니다 — `src/heymoa/application/dto/project_analysis/report.py:12-19`, `project_execution.py:87-91,110-112`
  **무엇:** `ProjectStageReport` 를 `_measure` 가 yield 하고 본문이 `outcome`·`error_type`·`run_id` 를 뒤에서 채웁니다. `writing-code.md` 기준선 1 「불변식은 만들 때 검사한다」와 5 「가변 데이터 묶음을 인자로 넘기지 않는다」의 경계에 있습니다.
  **어떻게:** 지금 코드는 failure 를 세우는 두 자리가 모두 `error_type` 을 같이 세워서 재현 경로가 없습니다. 다만 다음 stage 추가 시 `report.outcome = "failure"` 한 줄만 쓰면 `observability.md` 가 전례로 든 `error_type=none` 집계가 그대로 다시 납니다. 타입이 그것을 막지 않습니다.
  **왜:** 기존 모양인 `DispatchTimings.measure` 는 `None` 을 yield 하고 시간만 기록합니다 (`live_dispatch/reports.py:105-113`). 여기서는 outcome 판정까지 yield 된 객체에 실었습니다.

```mermaid
flowchart LR
    M["_measure<br/>report 생성·시간 측정"] -- "yield report (가변)" --> B["with 본문<br/>outcome·error_type·run_id 를 덮어씀"]
    B -- "예외 없이 종료" --> F["finally<br/>observer 로 전달"]
    M -. "예외 경로만<br/>outcome+error_type 세트로 세움" .-> F
    style B fill:#fff3cd,stroke:#d39e00
```

  후속 후보: `__post_init__` 에서 `outcome == "failure"` 이면 `error_type` 필수를 검사하거나, 본문이 판정을 넘길 때 `replace()` 로 새 값을 만들도록 바꾸는 방법이 있습니다.

- [P3][speculative] `CancelledError` 도 `Exception` 도 아닌 종료는 `success` 로 집계됩니다 — `project_execution.py:126-139`
  **무엇:** 기본 outcome 이 `"success"` 이고 `except` 두 개를 지나친 `BaseException` (`KeyboardInterrupt`·`SystemExit`·trio 계열 취소) 은 `finally` 에서 success 로 보고됩니다. `observability.md` 위반 신호 「취소가 success 나 failure 로 집계된다」에 해당합니다.
  **어떻게:** uvicorn 은 SIGINT 를 태스크 취소로 바꾸므로 asyncio 백엔드에서는 재현 경로를 짚지 못했습니다. 추정입니다.
  **왜:** 같은 층의 `live_dispatch/service.py:197` 는 `anyio.get_cancelled_exc_class()` 로 잡고, 이 파일은 `asyncio.CancelledError` 를 직접 잡습니다. 레포 안에 두 관례가 공존하는 자리이고 `infrastructure/agent/analysis/project.py:70` 도 후자입니다. 둘 중 하나로 맞추는 것은 이 변경 범위 밖으로 두어도 됩니다.

- [P3][local] 소요 시간 계산이 검사되지 않습니다 — `tests/integration/test_project_execution.py:202`
  **무엇:** `elapsed_ms >= 0` 은 `max(0, …)` 때문에 항상 참입니다. `*1000` 이 `/1000` 으로 바뀌어도 테스트가 통과합니다.
  **어떻게:** plan 이 「시간 함수도 교체 가능하게 둔다」고 적었고 `monotonic` 주입이 생겼는데 (`:46`), 그것을 쓰는 테스트가 없습니다. 가짜 시계로 정확한 값 하나를 단언하면 됩니다.
  **왜:** observer 단위 테스트는 `12.5` 통과만 보고, 측정 자체는 어느 테스트도 보지 않습니다.

- [P3][local] 한 테스트에 단언이 여덟입니다 — `tests/integration/test_project_execution.py:198-205`
  **무엇:** `writing-code.md` 「테스트 하나에 단언 하나」에 어긋납니다. 같은 파일의 기존 테스트는 튜플 비교 한 줄로 접었습니다 (`:152-157`, `:182`).
  **어떻게:** 첫 단언이 깨지면 나머지 일곱의 결과가 보이지 않습니다.
  **왜:** generation 실패 분류, callback 성공, run_id 일치, 횟수, 본문 부재가 한 함수에 들어 있습니다. 둘로 나누거나 튜플 비교로 접으면 됩니다.

- [P3][local] 같은 사실을 use case 와 observer 가 두 번 기록합니다 — `project_execution.py:79,86,106`, `observability/project_analysis.py:25-33`
  **무엇:** `전달 완료`·`실행 시작`·`중단 종결` info 로그가 use case 에 남아 있고, observer 가 같은 시점을 stage 로 다시 찍습니다. 기준선 5 「관측은 어댑터가 그린다」와 「같은 사실을 두 문서에 적지 않는다」의 연장입니다.
  **어떻게:** 실행 한 번에 info 열 줄이 나오고 셋은 바로 앞줄과 같은 내용입니다.
  **왜:** 관측을 observer 로 옮기면서 옛 로그를 지우지 않았습니다.

- [P3][local] `report.py` 에 `__all__` 이 없습니다 — `src/heymoa/application/dto/project_analysis/report.py:1`
  **무엇:** 같은 폴더의 dto 모듈 여섯이 모두 `__all__` 을 두고 있고, `ProjectStage`·`ProjectStageReport` 둘 다 바깥에서 가져갑니다 (`writing-code.md` 「공개면」).

- P1·P2 없음


## 실행 한도 1회차 — `2239e56` (기준 `4c891e9`)

Codex 작성, Claude CLI 읽기 전용 증분 점검. exit 0/is_error=false.
production diff SHA256 `952a559ffcd65d6b1e32155a2263342618df414ac631c82ccd4e74ca5ab06783`.
발견 P1 0/P2 2. `8ef046f`, `6093ccd`에서 둘을 수정했고 재판정 대기다. 전체 PR 리뷰는 아니다.

- P2 별도 limiter 기본 조립: 한도 인자를 필수로 변경하고 실제·테스트 조립 모두 공유 인스턴스를 전달한다.
- P2 저장소 아래 정책: `application/services/limited_single_flight.py`로 옮긴다.
- P3 포화 원인 추적: 실행 key 로그 추가. P3 자동 재요청 전제: APP-460/462 미완료임을 plan에 명시.
- P3 정책 설명: 최소 2의 이유와 조정 근거, 기존 전사 분석 제외를 명시한다.
- P3 pool 최소 검사의 전역 이동: 이번 builder가 요구하는 연결 수이며 기존 lane 전체 설정 변경은 하지 않는다.
- P3 analysis 어휘: 기존 analysis는 포괄 기능명으로도 사용한다. 새 지표는 회의·프로젝트 합산이라는 설명을 유지하고 이름 변경은 유보한다.
- P3 전체 경로 예산: 이번 수정이 모든 live/chat 연결 수를 보장하지 않는 한계를 유지한다. 합산 잠금 10개 뒤 남는 5개 연결에서 짧은 상태 조회가 순환하므로 모든 동시 상태 조회 개수를 더한 계산만으로 교착을 단정하지 않는다.

검증: tester 관련 9개 동일 PG 두 번 통과, root 관련 41개 통과. 이동 후 단위 7개 통과. 타입 11파일·의존 8계약 통과.
자리 반환/관측 격리/포화 집계/한도 제거를 메모리에서 변경하면 각각 테스트가 실패했다.
요약 교환은 `d9b04e2`의 원문 fixture이며 server `40179e85`, docs `675b2f1`과 대조했다. 모델 품질·제품 전체 통합은 검증 범위가 아니다.

<details><summary>Claude 리뷰 원문</summary>

## 리뷰 대상

기준 `4c891e9`, 미커밋 production diff(plan.md · runtime.py · container/__init__.py · lanes.py · analysis_capacity.py · limited_lock.py · heymoa.yml). 규칙은 `di` · `concurrency` · `observability` · `persistence` · `writing-code` 로 좁혔습니다. 이전 P3 반영(중복 info 로그 삭제, `report.py` `__all__`, elapsed 125ms 단언)은 HEAD 에서 확인했습니다.

## 문제 흐름

```mermaid
sequenceDiagram
    participant A as 조립 (`_assemble`)
    participant T as 테스트 조립 (`tests/doubles/assembly.py`)
    participant M as 회의 실행
    participant P as 프로젝트 실행
    participant L as LimitedSingleFlight
    A->>L: build_analysis_running() 한 번
    A->>M: running=공유
    A->>P: running=공유
    Note over A,P: 운영: 회의+프로젝트 합산 5자리
    T->>M: running 생략 → build_analysis_running() 새로
    T->>P: running 생략 → build_analysis_running() 새로
    rect rgb(255,230,230)
    Note over T,P: 테스트 조립: 자리 5+5, 프로젝트가 꽉 차도 회의가 통과<br/>plan.md:144 "같은 인스턴스를 받는다"와 다름
    end
    P->>L: claim() 포화 → False
    P-->>P: _load 뒤 ACCEPTED 로 조용히 return
    Note over P: 로그 없음, run_id 없는 counter 하나<br/>server 재POST 호출자는 server src/main 에 없음(미확인)
```

## 지적

- [P2][local] `running` 을 생략하면 회의·프로젝트가 각자 예산을 새로 만듭니다 — `src/heymoa/infrastructure/container/lanes.py:223,228,247,252`
  **무엇:** `build_meeting_analysis` · `build_project_analysis` 의 `running: SingleFlight | None = None` 기본값이 호출마다 `build_analysis_running` 을 새로 불러 별도 `CapacityLimiter` 를 만듭니다. "합산 잠금 수 제한"이 조립 한 곳(`_assemble`)의 호출 방식에만 걸려 있습니다.
  **어떻게:** `tests/doubles/assembly.py:206-211` 이 둘 다 `running` 없이 부릅니다. 이 조립으로 프로젝트 분석 5건이 자리를 다 쥔 상태에서 회의 분석 POST 를 보내면 회의는 자기 limiter(별도 5자리)에서 자리를 얻어 실행됩니다. 이번 변경이 막으려던 "두 lane 합산 초과"가 테스트 앱(pair 포함)에서는 재현되지 않고, `plan.md:144` 의 "회의·프로젝트 분석은 container에서 같은 인스턴스를 받는다"가 코드와 다른 말이 됩니다.
  **왜:** `di.md` "조립은 container 한 곳에서만 · 생성자 주입이 기본", `writing-code.md` "의존은 주입받습니다. 자기 안에서 만들지 않습니다", "같은 규칙이 두 벌이면 하나가 틀린 것입니다". 공유가 계약이면 인자를 필수로 하고, 테스트 5곳(`test_project_wiring.py:34`, `test_project_routes.py:34`, `test_meeting_wiring.py:38`, `test_meeting_routes.py:191`, `doubles/assembly.py:206-211`)이 `build_analysis_running(engine, policies.database)` 을 넘기는 쪽이 맞습니다. 되풀이된 결함 "문서와 구현 불일치"에도 해당합니다.

- [P2][local] 예산 정책이 `infrastructure/persistence/` 에 있습니다 — `src/heymoa/infrastructure/persistence/limited_lock.py:14-40`
  **무엇:** `LimitedSingleFlight` 는 port(`SingleFlight`)를 감싸 실행 자리 예산을 적용하는 순수 정책이고 DB · SQLAlchemy 를 전혀 만지지 않습니다. 그런데 파일이 `persistence/` 에 있어 이름이 내용을 말하지 않습니다.
  **어떻게:** 같은 도구(`anyio.CapacityLimiter`)로 같은 일을 하는 기존 자리는 `application/services/live_dispatch/service.py:118` 입니다. 다음 사람이 "분석 동시 실행 상한"을 찾을 때 `persistence/` 를 열 이유가 없고, 반대로 `limited_lock.py` 를 열면 저장소가 없어 다시 찾게 됩니다. 단위 테스트도 `tests/unit/infrastructure/test_limited_lock.py` 로 `persistence/` 테스트 폴더 밖에 떨어져 있습니다.
  **왜:** `writing-code.md` "새 코드를 어디에 둘지" 흐름도에서 프레임워크와 바깥 주체를 지워도 참인 "예산 · port 호출"은 `application`, 기준선 3 "정책은 application 의 함수다", 이름 규칙 "파일과 폴더는 역할 명사 … 열기 전에 무엇이 들었는지 알 수 있어야". `application` 은 이미 `anyio` 를 씁니다(import-linter 계약이 막지 않습니다). "커넥션 예산은 인프라 사정"이라 반박하신다면 최소한 `persistence/` 가 아닌 폴더 이름이어야 합니다.

- [P3][local] 포화로 돌아간 요청이 로그에 남지 않습니다 — `limited_lock.py:31-34`, `project_execution.py:70-71`, `meeting_execution.py:67-68`
  **무엇:** `False` 경로는 `available=false` counter 하나만 올리고 `request_id` · `run_id` 를 어디에도 남기지 않습니다. 라우트 로그(`project_analyses.py:66-71`)는 정상 접수와 같은 `status=ACCEPTED` 입니다.
  **어떻게:** "요청 X 가 callback 이 안 온다"를 조사할 때 집계 counter 로는 X 가 포화 때문인지 알 수 없습니다. 이전에는 `False` 가 "같은 run 을 다른 프로세스가 쥐고 있다"뿐이었는데, 이제 "아무도 안 돌린다"도 같은 값입니다. `SingleFlight.claim` docstring("못 잡으면 기다리지 않고 False")도 둘째 뜻을 말하지 않습니다.
  **왜:** `observability.md` "정책 상수가 걸린 판정 — 상한이 실제로 어떻게 작동하는지", 되풀이된 결함 "실패 은폐". 포화 판정 자리에서 키(run_id)를 담은 로그 한 줄이면 됩니다.

- [P3][speculative] "server 의 동일 POST 재요청이 실행을 다시 시도한다"는 미확인입니다 — `plan.md:147-148`
  **무엇:** 이 변경의 "새 worker 없음" 설계는 서버가 ACCEPTED 로 멈춘 실행을 같은 POST 로 다시 깨운다는 전제 위에 있습니다.
  **어떻게:** `heymoa-server` 워킹 트리 `src/main` 에는 `/project-analyses` · `/meeting-analyses` 호출자가 없고, 워치독(`AnalysisWatchdogScheduler.kt`, `RetryStaleAnalysisJobsService.kt`)은 전사 `analyses` 잡만 다룹니다. 워킹 트리가 다른 브랜치일 수 있어 단정하지 않습니다(CLAUDE.md 규칙 2). 서버 쪽 file:line 을 plan 에 적어 주시면 닫힙니다.

- [P3][local] 같은 `DatabasePolicy` 를 두고 live 는 경고로 자르고 분석은 기동을 거절합니다 — `lanes.py:265-266`, `lanes.py:194-213`
  **무엇:** `capacity < 2` 검사는 `analysis_pool_share` 와 무관한 풀 자체의 불변식인데 builder 안에서 `ValueError` 로 던집니다.
  **어떻게:** `pool_size=1, max_overflow=0` 은 `_live_concurrency` 에서 "풀 설정의 문제는 커넥션 대기로 드러난다"며 통과하지만, 바로 아래 builder 에서 기동이 끝납니다. 어느 쪽이 정책인지 코드가 두 말을 합니다.
  **왜:** `writing-code.md` 기준선 1 "불변식은 만들 때 검사한다". `DatabasePolicy` 의 validator 로 올리면 한 곳에서 한 번 판정됩니다. `analysis_pool_share` 의 `ge=2` 도 왜 2 인지(1 이면 잠금이 풀 전부를 먹어 재현한 timeout 이 그대로 남는다) docstring 에 없습니다.

- [P3][local] `analysis` 라는 이름이 이 레포에서 다른 lane 을 가리킵니다 — `analysis_capacity.py:10`, `runtime.py:29`, `lanes.py:264`
  **무엇:** 지표 `heymoa.analysis.capacity`, 정책 `analysis_pool_share`, 빌더 `build_analysis_running` 이 "analysis" 를 쓰는데, 코드에서 `analysis` 는 전사 분석 lane(`build_analysis`, `Container.analyze`, `ANALYSIS_SPACE`)입니다. 그 lane 은 이 limiter 밖(`lanes.py:189` 는 그대로 `PgSingleFlight`)입니다.
  **어떻게:** 대시보드에서 `heymoa.analysis.capacity` 를 보고 전사 분석 포화로 읽게 됩니다.
  **왜:** `observability.md` "이름은 용어집 어휘로 … 메트릭 이름의 은유는 대시보드에서 십 년 삽니다", `writing-code.md` "한 관심사의 접두사는 하나".

- [P3][speculative] 기본값 3 은 재현한 불변식(잠금 + 상태 조회 연결)을 운영 크기에서 지키지 못합니다 — `heymoa.yml:29`
  **무엇:** capacity 15 에서 분석 5자리 × (잠금 1 + 상태 조회 1) = 10, live 5회의 × 2 = 10. 합이 풀을 넘습니다.
  **어떻게:** 실측 없이 계산만 한 값이라 speculative 입니다. 전체 예산은 범위 밖이라 밝히셨으니 기록만 남깁니다. 다만 새 정책 값의 docstring 이 "왜 바꿀 일이 있는지"(`writing-code.md` 상수와 정책 표)를 말하지 않아, 이 계산을 다음 사람이 다시 해야 합니다.

- [P3][local] `heymoa.yml` 의 `analysis_pool_share` 에 설명이 없습니다 — `heymoa.yml:27-29`
  바로 위 `live_pool_share` 는 주석이 있고, `database:` 머리말은 "실시간 lane 이 … 유도됩니다"만 말합니다. 한 줄이면 됩니다.

## 확인한 것(문제 없음)

- `claim` 의 자리 반납: 정상 · 예외 · 취소 · inner 진입/종료 오류 전부 `finally` 로 반납되고, `acquire_nowait` 는 취소점이 없습니다(`concurrency.md` "lock 은 줄을 선 뒤에 잡습니다"에 맞습니다).
- 관측 실패 격리: `_report` 가 `Exception` 만 삼키고 debug 로 남깁니다. 기존 `ProjectExecution._measure` 와 같은 모양입니다.
- 관측 모양: 콜백 주입 → observer 로 기존 첫째 모양입니다.
- 레이어: infrastructure → application port 방향만 있습니다.

</details>


## 실행 한도 2회차 — `6afe536`

Claude CLI 읽기 전용, 범위 `4c891e9..6afe536`의 실행 한도·관련 테스트·요약 교환. exit 0/is_error=false.
이전 P2 두 건의 반영을 확인하고 합의했다. 잔여 P1 0/P2 0. 전체 APP-461 PR 리뷰는 아직 아니다.

P3 네 건은 후속 후보로 남긴다: 포화 except 안 yield의 예외 context, pool 최소 기동 실패 테스트, 기록용 receipt 용도 설명, 동일 task 중첩 claim.
현재 호출자는 중첩 claim을 하지 않는다. receipt는 서버 교환 근거로 보존하며 request/callback 이외 파일은 현재 회귀 테스트에서 직접 사용하지 않는다.
이번 합의 이후 별도 `3f2f7d5` 지식 조회 관측은 새 검토 대상이다.

<details><summary>Claude 재리뷰 원문</summary>

## 판정

이전 P2 둘은 HEAD `6afe536` 에서 닫혔고, 새 P1·P2 는 없습니다. 아래 P3 넷은 전부 한 줄짜리이고 합의를 막지 않습니다. 검사 실행 결과(41 passed, mypy, import-linter)는 제가 돌리지 않았으므로 작성자 보고를 그대로 인용합니다.

## 이전 지적 처리 확인

| 이전 지적 | HEAD 에서 확인한 것 | 판정 |
|---|---|---|
| P2 `running` 기본값이 예산을 새로 만듦 | `lanes.py:223,247` 에서 `running: SingleFlight` 필수. `container/__init__.py:249` 와 `tests/doubles/assembly.py:201` 이 한 번 만들어 둘에 넘김. 호출자 4곳(`test_project_wiring.py:41`·`test_project_routes.py:41`·`test_meeting_wiring.py:45`·`test_meeting_routes.py:198`)과 신규 `test_project_summary_exchange.py:55` 전부 명시 전달. `test_analysis_capacity.py:79-100` 이 프로젝트 실행 중 회의가 같은 예산에서 `ACCEPTED` 로 돌아오는 것을 PG 로 검증 | 닫힘 |
| P2 정책이 `persistence/` 에 있음 | `application/services/limited_single_flight.py` 로 이동, 옛 소스·테스트 삭제(`__pycache__` 잔재만 남고 `.gitignore:2` 가 무시). import 는 `anyio` 와 port 뿐이고 `pyproject.toml:211-221` 금지 목록에 `anyio` 없음 | 닫힘 |
| P3 포화 로그 없음 | `limited_single_flight.py:32` 가 `key`(`project-analysis:{run_id}`) 를 info 로 남김 | 닫힘 |
| P3 server 재POST 전제 미확인 | `plan.md:147` 이 APP-460/462 미완료를 명시. server 쪽 코드는 여전히 미확인이나 전제가 문서에 드러났으므로 충분 | 닫힘 |
| P3 `capacity < 2` 위치, `analysis` 어휘, 기본값 3, yml 주석 | `review.md:87-90` 의 보류 근거를 읽었습니다. builder 요구조건이라는 설명과 "기존 전사 분석 제외" 주석(`heymoa.yml:29`)·docstring(`runtime.py:30-32`)으로 범위가 확정됨 | 보류 수용 |

## 지적

- **[P3][local] 포화 경로의 `yield` 가 `except` 블록 안에 있습니다** — `limited_single_flight.py:31-35`
  **무엇:** `yield False` 가 `except anyio.WouldBlock:` 핸들러 안에서 실행됩니다. 본문(`_load`)이 `ProjectRunConflictError` 나 풀 `TimeoutError` 를 올리면 그 예외의 `__context__` 가 `WouldBlock` 이 되어, 로그에 "During handling of anyio.WouldBlock, another exception occurred" 가 붙습니다. 자리 부족과 무관한 실패가 자리 부족의 결과처럼 읽힙니다.
  **재현(읽기로 판단, 실행하지 않음):** 자리 1개를 다른 task 가 쥔 상태에서 `async with running.claim("x"): raise RuntimeError()` 를 잡아 `error.__context__` 를 보면 `WouldBlock` 입니다.
  **왜:** `writing-code.md` 냄새 표 "불투명", `observability.md` "장애 재현을 로그 대신 추측으로 한다" 위반 신호의 전 단계입니다. `except` 에서는 플래그만 세우고 `yield` 를 블록 밖으로 빼면 됩니다. 위험도 낮음.

- **[P3][local] `capacity < 2` 거절에 테스트가 없습니다** — `lanes.py:265-266`
  **무엇:** `tests/` 전체에서 `build_analysis_running` 을 `pool_size=1` 로 부르는 곳이 없습니다. 이 `raise` 를 지워도 보고된 41개가 그대로 통과합니다.
  **왜:** `testing.md` "새 검사·단언은 실제로 실패하는지 한 번 확인합니다", `dividing-the-work.md` "tester 는 실패 경로를 검증합니다". `POOL.model_copy(update={"pool_size": 1, "max_overflow": 0})` 로 `pytest.raises(ValueError)` 한 줄이면 됩니다. 위험도 낮음.

- **[P3][local] fixture 4개 중 3개를 어느 테스트도 읽지 않습니다** — `tests/fixtures/project_analysis/summary_exchange/{receipt,terminal-receipt,server-receipt}.json`
  **무엇:** `test_project_summary_exchange.py:28,30` 은 `request.json`·`callback.json` 만 읽습니다. 202 본문과 200 본문은 `runId`·`resultVersion` 세 필드만 비교하고(`:76-80`) `receipt.json`·`terminal-receipt.json` 의 나머지 필드(`status`·`outcome`·`inputVersion` 등)는 대조하지 않습니다. `server-receipt.json` 은 server 측 기록이라 우리 테스트가 쓸 자리가 없습니다.
  **왜:** `writing-code.md` 냄새 표 "불필요한 복잡함: 지금 필요 없는 것이 들어 있습니다". 다만 `testing.md` "완료 기준에 pair 또는 실서버 왕복 하나를 둡니다" 의 증거로 남기는 것이면 README 에 "기록용, 테스트 미사용" 한 줄이면 됩니다. 두 receipt 는 기존 튜플 단언에 `responses[0].json()`·`responses[1].json()` 전체 비교를 넣으면 죽은 파일이 검사로 바뀝니다. 위험도 낮음.

- **[P3][speculative] 같은 task 가 `claim` 을 겹쳐 부르면 `False` 가 아니라 `RuntimeError` 입니다** — `limited_single_flight.py:30`
  **무엇:** anyio `CapacityLimiter.acquire_on_behalf_of_nowait` 는 같은 borrower(현재 task)가 이미 토큰을 쥐고 있으면 `WouldBlock` 대신 `RuntimeError` 를 올립니다(`.venv/.../anyio/_backends/_asyncio.py:2107-2111`). `SingleFlight.claim` docstring "못 잡으면 기다리지 않고 `False`" 와 다르게 굽니다.
  **어떻게:** 지금 호출자는 겹치지 않습니다. 라우트의 `accept` 는 claim 을 닫은 뒤 `BackgroundTasks` 로 `execute` 를 예약하고(`project_analyses.py:54,75`), `execute`·`accept` 각각 한 번만 claim 합니다. 도달 경로가 없어 speculative 입니다.
  **왜:** `writing-code.md` SOLID L "port 구현이 port 가 약속한 것과 다르게 굴면 안 됩니다". 조치 없이 클래스 docstring 에 "같은 task 안에서 겹쳐 잡지 않습니다" 한 줄이면 다음 사람이 함정을 피합니다.

## 확인한 것(문제 없음)

- 자리 반납: 정상·예외·취소·inner 진입/종료 오류 전부 `finally` 로 반납되고, `acquire_nowait` 는 취소점이 없습니다. `concurrency.md` "lock 은 줄을 선 뒤에 잡습니다" 에 맞습니다.
- 관측 모양: 콜백 주입 → observer, `Exception` 만 삼켜 debug. 기존 첫째 모양이고 `test_analysis_capacity.py`(unit)가 available 2/1 집계를 실제 `MeterProvider` 로 봅니다.
- 통합 테스트 산수: `pool_size=2, share=3` → `max(1, 0) = 1` 자리. 포화 중 `execute` 가 `ACCEPTED`, `accept` 가 `RUNNING`, 해제 뒤 같은 요청이 실행되고 반복 호출이 같은 결과·callback 3회. 기대값이 코드 경로와 맞습니다.
- 요약 교환 테스트: 두 번째 POST 가 200 이고 callback 바이트가 첫째와 같으며 모델 호출 1회. 라우트 `project_analyses.py:72-75` 의 "종결된 요청도 보관 callback 을 다시 보냅니다" 와 일치합니다. server `40179e85` 와의 원문 일치는 다른 리포라 미확인입니다.
- 레이어·이름: `LimitedSingleFlight` 는 한정어 + port 이름, 파일은 역할 명사. import 방향은 infrastructure → application 뿐입니다.

## 합의

- P1·P2 없음

</details>

## 지식 조회 관측 검토 — `cdb3c2c`

Claude CLI 읽기 전용, 범위 `6afe536..cdb3c2c`. 첫 응답의 결과 줄 형식만 재출력했으며 코드 재검토로 세지 않는다. 두 실행 exit 0/is_error=false, 잔여 P1 0/P2 0, 합의. 전체 PR 리뷰는 아직 아니다.

<details><summary>Claude 판정 원문</summary>

지식 조회 관측 증분(6afe536..cdb3c2cb) 최종 검토 결과입니다. HEAD cdb3c2cb, 코드 변경 없음, 새 탐색 없이 직전 회차 판정을 형식만 맞춰 다시 냅니다. 읽기 전용으로 diff·port·HTTP 어댑터·임베딩 선례·도구 소비자·규칙 5종(di·observability·testing·concurrency·contracts)을 대조한 결과입니다.

## 계획 마지막 절 ↔ src 연결 대조

| plan.md 「지식 조회 관측」 문장 | 실제 자리 | 판정 |
|---|---|---|
| `infrastructure/observability/project_knowledge.py`에 wrapper→observer | 신규 파일, `MeasuredProjectKnowledge` + `KnowledgeReadObserver` | 일치 |
| container가 port를 감싼다 | `lanes.py:159-162` `build_chat` | 일치. 소비자는 `tools/project_knowledge.py:40,74,94` 셋뿐이라 감싸는 자리 하나로 전부 덮임 |
| 성공/실패/취소 + 실패 코드 + 시간 | `_measured` outcome 3종, `KnowledgeReadError.code` → `error_type`, `elapsed_ms` | 일치. observability.md의 라벨 3종·`error_type` 필수와 같음 |
| HTTP 성공 후 번역까지 성공해야 success | `HttpProjectKnowledge`가 `_require_version`·`to_value` 검증을 inner 안에서 함. wrapper는 inner 반환 뒤에만 `success` | 일치. 테스트 `version→CONFLICT`, `invalid→INVALID_RESPONSE`가 이 경계를 찍음 |
| 관측 실패는 반환값·원래 오류를 안 바꾼다 | `finally` 안의 `try/except Exception` | 일치. `Recorder(broken=True)` 파라미터가 검증 |
| 본문·자격 증명·ID를 지표에 안 싣는다 | attributes = operation/outcome/error_type 셋 | 일치. 로그도 recorder 실패 시 `error_type`만 |
| 실제 HTTP 대역으로 분류·취소 검증 | `httpx.MockTransport` 위에 실제 `HttpProjectKnowledge` | 일치. `CancelledError` 동일 객체 재전파 확인 |

concurrency.md「취소는 삼키지 않습니다」는 `except CancelledError: ...; raise`로 준수합니다. di.md는 생성자 타입이 port(`ProjectKnowledge`), 시간 주입(`monotonic`), 조립은 container만으로 준수합니다.

## 발견

**P3 · local** — `build_chat`이 실제로 `MeasuredProjectKnowledge`로 감싸는지 확인하는 테스트가 없습니다. `tests/unit/infrastructure/test_container.py`에 knowledge 관련 단언이 0건이고, `MeasuredProjectKnowledge`는 자기 단위 테스트에서만 생성됩니다. 누군가 `lanes.py:159`를 되돌리면 검사 넷이 전부 통과한 채 지표만 사라집니다. testing.md「새 검사·단언은 실제로 실패하는지 확인」의 정신에서, wrapper 단위 테스트의 mutation은 wrapper 내부만 지키고 조립은 안 지킵니다. 정적 확인이며 재현은 없습니다.

| 자리 | 지키는 테스트 | 상태 |
|---|---|---|
| `MeasuredProjectKnowledge` 내부 (성공·실패·취소·recorder 고장) | 단위 테스트 11개 | 덮임 |
| `MeasuredProjectKnowledge` → `HttpProjectKnowledge` 위임 | 단위 테스트 | 덮임 |
| `build_chat`이 wrapper로 감싸는 조립 | container 테스트 | **단언 없음** |

**P3 · local** — `KnowledgeReadRecorder`가 `__all__`에 있으나 모듈 밖에서 import하는 곳이 0건입니다. writing-code.md「공개면」규칙("가져가는 곳이 0이면 공개면에서 뺀다")에 걸립니다. 다만 임베딩의 `UseRecorder`도 같은 상태라 선례가 있고, 차단 사유는 아닙니다.

**P3 · local** — "기존 패턴 재사용"이라 했지만 세부 모양이 갈립니다. `UseRecorder.record`는 keyword-only·`elapsed_ms: int(round)`, `KnowledgeReadRecorder.record`는 positional·`float(max(0, …))`. 히스토그램 단위는 둘 다 ms라 대시보드 영향은 없습니다. 다음에 셋째 wrapper가 생기면 어느 쪽이 정본인지 정해야 합니다.

**P3 · speculative** — `self._inner.read_items(...)` 코루틴을 먼저 만든 뒤 `_measured`에 넘기므로, `self._monotonic()`이 예외를 내면 코루틴이 await되지 않은 채 버려집니다. `perf_counter`가 던질 일은 사실상 없고 임베딩과 같은 모양이라 추정만 남깁니다.

## 합의 상태

| 항목 | 상태 |
|---|---|
| 실행 한도(`LimitedSingleFlight`) | 이전 회차에서 합의 완료. 이번 범위 아님, 재론하지 않음 |
| 지식 조회 관측 wrapper·조립·테스트 | 이번 회차 대조 완료. 차단 사항 없음 |
| 위 P3 4건 | 후속 손질 후보로 남김. 이 PR의 차단 조건이 아님 |

## 범위 밖·미검증 명시

- 비교 준비 미완료 fixture(`comparison_exchange/request.json`)는 README가 밝히듯 성공 비교·승인 통합 fixture가 아닙니다. 통합 테스트가 확인하는 것은 `NOT_READY` 종결·멱등 callback·모델 0회뿐이며, **원문 데이터가 서버 현재 계약에 참인지는 이 검토에서 검증하지 않았습니다.**
- `HttpProjectKnowledge` 자체의 분류 표(`_failure_code`)는 이번 diff가 건드리지 않아 대조하지 않았습니다.
- 지표가 실제 collector까지 도달하는지는 실행하지 않았습니다. 정적 대조와 단위 테스트 결과에 근거한 판정입니다.

- P1·P2 없음

</details>

## 전체 PR 검토 1회차 — `a65642da`

PR #152의 base `65dad9a0` 대비 전체 범위. Codex 작성, Claude CLI 읽기 전용, exit 0/is_error=false. 잔여 P1 0/P2 0, 합의. 제품 코드의 마지막 변경은 `0e44f2d`다. `REQUIRE_CONTRACT_TESTS=1 uv run pytest -q tests/unit/presentation/test_contract.py`도 8개 통과해 skip이 아님을 확인했다.

P3 처리: 요약 불가의 저장 위치는 server `40179e85`의 `ProjectConceptSummary.kt:75-78,96-110`에서 `UNAVAILABLE` 및 `generation.unavailableReason`으로 확인했다. lastSuccess에는 넣지 않아 조회 계약과 일치한다. 나머지 6건은 후속 후보로 남긴다. 벤치마크의 과거 baseline SHA가 로컬에 없으면 재현할 수 없으며 squash 이후에도 해당 객체가 필요하다. 기본값·공개면 정리와 non-JSON 오류 분류는 이번에 추가 구조로 확대하지 않는다.

<details><summary>Claude 전체 리뷰 원문</summary>

리뷰를 마쳤습니다. 이전 회차 합의(중첩 claim·clock 예외·가변 보고 객체·container 조립 미검증 등)는 재론하지 않고, 이번에 처음 보는 전체 범위의 파일 간 상호작용만 새로 봤습니다.

## 검토 범위와 확인한 것

rules `writing-code`·`di`·`observability`·`security`·`contracts`·`persistence`·`concurrency`·`testing`·`ai-slop`의 위반 신호로 대조했습니다. 문제 없이 확인한 상호작용은 다음과 같습니다.

| 상호작용 | 확인한 자리 | 판정 |
|---|---|---|
| 모델 번호 ↔ 참조 복원 | `rendering/meeting.py:56-62`가 `included`만 번호 매김, `project_references.py:_reviews`도 `included`만 | 일치 |
| 승인항목·근거 번호 | `rendering/project.py:22-23` ↔ `resolve_approved`·`resolve_project_evidence` 모두 `current_*` 기준 | 일치 |
| 준비 검사 예외 | `MeetingReadinessCheck.find_failure`가 DB 오류를 `PROGRESS_READ_FAILED`로 접음 → `ProjectGeneration`이 try 밖에서 불러도 예외가 새지 않음 | 문제 없음 |
| 보관 → callback 번역 | `project_archive.py`의 `asdict` 키와 `project_result_archive.py`의 변환 키, `_ProjectRelationBody` 필드 집합이 정확히 일치. `exclude_unset`으로 미변경 생략·명시 null 구분 | 일치 |
| 자격 증명 | 스냅숏에 token 없음, callback 헤더 교체, 지식 조회는 `turn.workspace_id/requested_by`만 사용, 선택 프로젝트 밖 거절 | 준수 |
| 레이어 | 새 import 전부 안쪽 방향. `rendering/relations.py`(infra→domain), `agent/analysis`→`rendering`(계약에 제한 없음) | 준수 |
| 취소·격리 | 세 `_measure`/`_measured`/`LimitedSingleFlight` 모두 `CancelledError` 재전파, observer는 `Exception`만 삼킴 | 준수 |
| 트랜잭션 밖 외부 호출 | 모델·callback은 `PgProjectRuns` 세션 밖 | 준수 |

**미확인:** `../docs` `origin/main`을 이 세션에서 읽지 못했습니다(읽기 도구만 있고 fetch 불가, 워킹 트리에는 해당 계약 파일이 없음). callback·지식 조회 스키마의 계약 일치는 `tests/unit/presentation/test_contract.py`가 실제로 실행됐는지(APP-277의 skip이 아니었는지)로 판단해야 합니다. 보고된 2,991 통과에 그 테스트가 skip 없이 포함됐는지 한 줄 확인을 부탁드립니다.

## 지적

- [P3][speculative] AI가 낸 "요약 불가" 성공 결과를 AI 자신의 조회 어댑터가 읽지 못할 수 있습니다 — `src/heymoa/infrastructure/server/schemas/knowledge_summary.py:54-57`, `src/heymoa/application/dto/knowledge_summary.py:28-37`
  **무엇:** `_SummaryBody.unavailable_reason: None`은 null만 받고, `KnowledgeSummaryResult`에는 그 필드 자체가 없습니다. 반면 우리 callback은 `statements=[]`·`unavailableReason="…"`을 `outcome=SUCCEEDED`로 보냅니다(`tests/integration/test_project_wiring.py:46-50`, `application/dto/project_analysis/summary.py:55-67`).
  **어떻게:** server가 그 SUCCEEDED callback을 마지막 성공(`result.summary`)으로 저장해 `unavailableReason` 문자열을 그대로 돌려주면, `read_summary`는 `INVALID_RESPONSE`로 실패하고 도구는 "조회 실패"를 냅니다. server가 대신 `status=UNAVAILABLE`·`generation.unavailableReason`으로 옮기고 `result`를 비운다면 문제가 없습니다. 어느 쪽인지는 server 계약을 못 읽어 단정하지 않습니다.
  **왜:** 같은 개념(요약 불가)이 보내는 쪽과 읽는 쪽에서 다른 자리에 있습니다. server 쪽 저장 규칙 file:line 하나를 review.md에 적어 주시면 닫힙니다.

```mermaid
sequenceDiagram
    participant G as AI 생성
    participant S as server 저장
    participant R as AI 조회 어댑터 `read_summary`
    G->>S: SUCCEEDED, statements=[], unavailableReason="근거 없음"
    Note over S: 어디에 두나? result.summary 인가 generation 인가 (미확인)
    S-->>R: result.summary.unavailableReason="근거 없음"
    rect rgb(255,230,230)
    Note over R: `_SummaryBody.unavailable_reason: None` → INVALID_RESPONSE
    end
```

- [P3][local] 재현 명령의 기준 커밋이 squash 뒤 사라집니다 — `scripts/benchmark_project_prompts.py:181`, `docs/issues/APP-461-project-analysis/prompt-review.md:3,119-125`
  **무엇:** 기본 `--baseline 5ef01fa1…`은 이 APP 브랜치 위의 커밋이고, `plan.md:7`이 APP→PRO를 squash로 정했습니다. 병합 뒤 그 SHA는 reflog 밖에서 도달 불가라 문서의 "재현" 절이 실행되지 않습니다.
  **어떻게:** PRO 브랜치에서 문서대로 실행하면 `git show 5ef01fa1…:…`가 실패합니다. `_baseline`의 import 문자열 치환(`:44-46`)도 기준 커밋의 원문에 묶여 있습니다.
  **왜:** 되풀이된 결함 "문서와 구현 불일치". 기본값을 없애고 문서에 "PRO 병합 전 SHA, 이후 재현 불가"를 한 줄 적거나, 스크립트를 `/tmp` 산출물처럼 레포 밖에 두는 것이 최소 조치입니다.

- [P3][local] 목적↔회의 입력 불변식이 presentation과 application에 두 벌입니다 — `src/heymoa/presentation/schemas/project_analysis.py:39-40`, `src/heymoa/application/dto/project_analysis/job.py:32-34`
  **무엇:** 같은 조건을 `CreateProjectAnalysisRequest._require_request`와 `ProjectAnalysisRequest.__post_init__`이 각각 검사합니다. 라우트가 `to_request`의 `ValueError`를 이미 같은 400으로 옮기므로(`project_analyses.py:44-50`) 바깥 검사는 결과를 바꾸지 않습니다.
  **왜:** `writing-code.md` 기준선 4 "안쪽이 보는 것을 어댑터가 다시 보지 않는다", "같은 규칙이 두 벌이면 하나가 틀린 것". 회의 쪽 `CreateMeetingAnalysisRequest`에는 이런 중복이 없습니다.

- [P3][local] `ToolDeps.knowledge`의 `None` 기본값이 조립 누락을 첫 도구 빌드까지 미룹니다 — `src/heymoa/infrastructure/tools/catalog.py:35`, `src/heymoa/infrastructure/tools/project_knowledge.py:111-114`
  **무엇:** 운영 container와 테스트 조립 둘 다 값을 넘기고, 넘기지 않은 조립은 `_knowledge()`의 `ValueError`로 끝납니다. 즉 기본값의 유일한 효과는 misassembly를 기동 검사가 아니라 `build_tools` 시점으로 옮기는 것입니다.
  **왜:** `di.md` "생성자 주입이 기본", `ai-slop.md` "'나중을 위한' 파라미터". 필수 필드로 두면 `ToolDeps(...)` 호출부 셋만 바뀝니다.

- [P3][local] 페이지 크기 기본값이 세 곳에 박혀 있습니다 — `src/heymoa/application/dto/project_knowledge.py:11,17`, `src/heymoa/infrastructure/tools/project_knowledge.py:33,60-62`
  **무엇:** `KnowledgePage.limit=50` 과 도구 시그니처의 `limit=50`·`relation_limit=50`·`evidence_limit=50`, 상한 `_MAX_PAGE_SIZE=100`. 도구 값을 바꾸면 DTO 기본값과 어긋납니다.
  **왜:** `ai-slop.md` "박힌 상수를 셉니다 … 퍼진 자리를 세어 정본을 하나로". 도구 기본값을 `KnowledgePage().limit`로 읽으면 정본이 하나입니다.

- [P3][local] 새 모듈 여덟에 `__all__`이 없습니다 — `application/dto/project_knowledge.py`, `application/dto/knowledge_summary.py`, `application/interfaces/project_knowledge.py`, `infrastructure/server/project_knowledge.py`, `infrastructure/server/schemas/project_knowledge.py`, `infrastructure/server/schemas/knowledge_summary.py`, `infrastructure/rendering/project_knowledge.py`, `infrastructure/tools/project_knowledge.py`, `infrastructure/observability/project_analysis.py`
  **무엇:** 같은 PR의 다른 신규 모듈과 이전 회차에서 고친 `report.py`는 공개면을 명시합니다. 이 아홉만 없습니다.
  **왜:** `writing-code.md` 「공개면」. `_ApprovedItemBody`류는 이미 `_`로 구분돼 있어 한 줄씩이면 됩니다.

- [P3][speculative] JSON이 아닌 5xx 본문은 `UNAVAILABLE`이 아니라 `INVALID_RESPONSE`가 됩니다 — `src/heymoa/infrastructure/server/project_knowledge.py:175-176,143-146`
  **무엇:** `_failure_code`가 `response.json()`을 먼저 부르므로 503에 텍스트 본문이 오면 `JSONDecodeError`(ValueError)가 `_get`에서 `INVALID_RESPONSE`로 접힙니다.
  **어떻게:** compose 안에는 프록시가 없어 Spring이 항상 JSON 봉투를 내면 도달하지 않습니다. 추정입니다.
  **왜:** `contracts.md` 갈래 표에서 transport 실패와 계약 위반의 라벨이 갈립니다. 도구 결과 문자열에만 영향이라 후속 후보로 남깁니다.

## 합의

이전 회차의 P3 보류 항목은 그대로 유지합니다. 위 P3 일곱은 병합을 막지 않으며, 첫 항목은 server 쪽 저장 규칙 한 줄로 닫히면 그것으로 충분합니다.

- P1·P2 없음

</details>

## DB 환경설정 이동 증분 1 — e1c1e79

Codex 작성, Claude CLI 검토. 범위 e8974b8..e1c1e79이며 전체 PR 병합 검토가 아니다. CLI exit 0/is_error=false. P1 0/P2 2를 수용했다: 현행 architecture·YAML 헤더·RuntimeSettings 설명을 환경설정 경계에 맞추고, 테스트 POOL의 import 시점 .env 읽기를 차단한다. 임시 디렉터리의 DB_POOL_SIZE=1/MAX_OVERFLOW=0으로 import를 재현해 capacity 1→수정 후 15를 확인했다. 실제 환경변수는 기존 테스트 계약대로 허용한다.

P3 처리: .env.example 이동 경위는 현재 설정 설명으로 바꾸고 이동 안내는 architecture에 둔다. 로그 분리·factory 인자 축소/이름 정리는 후속 후보로 남긴다. 현재 로그는 생성한 설정의 허용 필드만 기록하며 factory 호출은 동일 설정으로 연결했다. 낡은 YAML extra의 강제 거절은 새 기동 제약이므로 추가하지 않고 이동 안내를 제공한다. P2 수정 후 재검토가 남았다.

## DB 환경설정 이동 증분 2 — b8cfa49

Claude CLI exit 0/is_error=false. 이전 P2 둘의 수정에 합의했다. 새 P2 1건은 배선 테스트가 비공개 `_assemble`을 가져오는 공개면 불일치로, 함수명을 `assemble`로 바꾸고 공개면에 명시한다. `_running` 조회는 모델 실행 없이 공유 잠금 배선을 확인하는 의도를 테스트 옆에 기록한다. 제품 동작 변경은 없다. .env.example의 정책 설명도 DB 환경설정과 혼동하지 않게 보완한다.

P3 중 환경변수 사용은 사용자 승인 검증 대상(환경변수→실제 풀/조립)이므로 유지한다. 소켓 검증은 현재 TCP 테스트 환경 대상이며 unix socket 검증을 주장하지 않는다. 기존 테스트의 assertion/fixture 표현 통일은 후속 후보로 남긴다. architecture의 설정 이동 안내는 배포자가 필요한 정보라 유지한다. 신규 PG 7개를 포함한 관련 36개와 관련 단위 56개가 수정 후 통과했다. 공개면 수정의 재검토가 남았다.

## DB 환경설정 이동 증분 3 — 848f51d

Claude CLI exit 0/is_error=false. 범위 b8cfa49..848f51d에서 공개면 수정과 직접 회귀를 확인하고 합의했다. 잔여 P1 0/P2 0. 기존 P3 후속 후보는 유지한다. 이번 세 회차는 DB 환경설정 변경의 증분 검토이며 전체 PR 병합 검토를 대신하지 않는다. 마지막 수정 뒤 관련 PG/조립 12개, 변경 파일 mypy/Ruff가 통과했다.

## 지식 조회 HTTP 장애 분류 — 4e07e66

Codex 작성, Claude CLI exit 0/is_error=false. 범위 0cd3420..4e07e66의 증분 검토이며 잔여 P1 0/P2 0으로 합의했다. 기존 P3 비JSON 5xx의 INVALID_RESPONSE 오분류를 재현·수정했다. 관련 HTTP/observer/도구 60개를 독립 tester가 두 번, root가 한 번 통과했고 이전 분기 복원 시 새 observer 12개·도구 3개가 실패했다. mypy713/Ruff와 변경파일 format을 통과했다.

P3로 남은 5xx error.code 드리프트 감지 미제공은 의도한 선택으로 유지한다. 서버/프록시 장애 본문 형식과 무관하게 UNAVAILABLE로 분류하며, 404/409의 계약 코드 대조와 200 성공 본문 검증은 유지한다. 자동 재요청은 추가하지 않았다. 실제 서버 장애·전체 승인 통합은 이번 검사 범위가 아니다. APP-462는 이전 revision 관계의 current=false 보존과 명시 승인 관계 생성을 구현 중이며 승인 후 비교 export는 아직 대기한다.


## 승인항목 revision 교환 — 402023cd

Codex 작성, Claude 증분 검토 ba543ed9..402023cd. 최초 실행은 사용자 인터럽트로 종료 코드 수집이 끊겼고, 동일 SHA 재확인은 exit 0/is_error=false와 잔여 P1 0/P2 0을 확인했다. 전체 PR 병합 검토는 아니다. 관련 실제 AI HTTP·PG 4개, 변경 파일 mypy/Ruff/format 통과. 독립 tester는 낡은 relation/update revision 두 경우를 추가하고 revision 대조 제거 시 두 테스트 실패를 확인했다.

P3 단언 중복은 경계별 독립 단언으로 유지한다. 임시 export 경로는 최초 출처 기록으로 서버 checkpoint와 함께 보존하고, 재전달 순서의 인덱스 표기는 비차단 후속으로 남긴다. 이는 주 에이전트의 판정이며 사용자 직접 리뷰로 간주하지 않는다.

서버 저장 원문 899cf2da와 수신 cf26b8a6을 대조했다. 요청 전후 SHA, callback SHA 및 server-receipt의 보관 요청/callback 바이트·중복204를 root가 직접 확인했다. 승인 판 2→3/항목 revision 1→2와 옛 관계 제외, AI 실행별 보관 결과·실패 재전달을 검증했다. 서버 수신 fixture의 승인 표는 0건이며 전체 승인 API·승인 CAS 통합·실모델 품질 검증과 구분한다.

## 액션 아이템 문맥 HTTP 어댑터 — 커밋 전 점검 (53ab8d0e 로 반영)

작성 Codex(이전 세션), 점검 Claude CLI. `/tmp/app461-action-http-review.json` exit 0/is_error=false.
P1 0/P2 2/P3 8. 전체 PR 검토가 아니다.

수용(53ab8d0e·8c068adc): 서버가 등재한 404 `MEETING_REVIEW_NOT_FOUND` 를 NOT_FOUND 로 옮긴다.
`history` 를 서버 DTO 선언(`List<Item>?`)대로 받는다. 요청 한도 상한(20·100·100000)을
`ActionContextQuery` 에서 검사한다(계약 checkpoint f81648e 로 값이 확정돼 반영). fixture 출처를
서버 3ff3d063·docs f81648e 로 바꿨다. binding 실패 분기·meetingTime 경로는 tester 가 420cc277 로 덮었다.

P3 후속 후보: 봉투 분류 로직이 `project_knowledge` 와 두 벌, `_Revision` 별칭의 sequence 재사용,
담당·기한 원문이 항목이 아니라 문맥 상위에 있음, `infrastructure/server` 직속 12파일, 단언 둘인 테스트 5개.

## 전체 범위 최종 회차 — 65dad9a0..c35b5437 (docs 8ef92fe3 포함)

작성 Claude(오늘)·Codex(이전), 리뷰 Codex CLI `codex review`. 범위는 PR #152 base
`pro-34/meeting-results-project-links`(65dad9a0) 대비 전체다. 첫 실행은 exit 0 이었으나
규정된 결과 줄이 없어 형식 실패로 보고 같은 범위로 한 번 재시도했다. 재시도 exit 0,
"새로 재현 경로를 제시할 결함은 찾지 못했다", `- P1·P2 없음`. 이전 증분 회차의 합의 사항은
재론하지 않았고 검사는 주 세션이 통과시킨 것을 그대로 썼다(PR 본문). 잔여 P1 0/P2 0.
P3 후속 후보는 위 회차들의 목록 그대로 남긴다. 원문은 `/tmp/claude-1000/app461-full-review-r{1,2}.out`.
