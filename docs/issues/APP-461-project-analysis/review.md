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
