# 분석 큐 호출 시한·재시도와 인수·busy·연장 실패 지표 — 구현 순서

- 이슈: [APP-872](https://linear.app/minswon/issue/APP-872)
- spec: docs `docs/app-872/queue-call-timeouts-metrics:projects/_미분류/APP-872/spec.md` @ `eb9ac1e`
- 프로젝트 브랜치: 없음 (이슈에 프로젝트가 없다. APP-871 과 같이 `dev` 로 간다)
- APP 브랜치: `feat/app-872/queue-call-timeouts-metrics` ← `fix/app-871/shutdown-owner-callback-resend`(APP-871 이 먼저 `dev` 에 squash 되면 `git rebase --onto origin/dev b8557a61` 로 올린다)
- 병합: APP-871 이 `dev` 에 들어간 뒤 APP → `dev` PR squash. `MOA_VERIFY` 전문 통과 뒤 감독이 순서를 정한다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. `openapi3-ai.yml` 의 두 경로와 큐 메시지 봉투(`OutboxMessage`)는 손대지 않는다. 바뀌는 것은 ai 안의 호출 설정·지표·로그 필드뿐이다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | botocore 기본값(연결·읽기 60초, 재시도 5회)은 `.venv/lib/python3.12/site-packages/botocore/endpoint.py` · `data/_retry.json` 에서 c2 가 읽은 값이고 이 plan 은 그 값에 의존하지 않는다. 운영 연장 실패·인수 빈도는 미측정(그래서 지표를 만든다). 시한 값은 정책 파일이 정본이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `build_async_sqs_client` 호출자는 `analysis_lanes.py` 둘. `AnalysisQueueConsumer` 생성은 `analysis_lanes.py` 둘 + `tests/unit/infrastructure/test_analysis_queue_consumer.py` 의 `running()`·직접 생성 3곳 + `test_container.py` `_consumer`. `VISIBILITY_SECONDS`·`EXTEND_EVERY_SECONDS` 를 바깥에서 import 하는 곳은 없다(grep). 두 실행 서비스 생성은 `analysis_lanes.py` + 단위·통합 시험 각 2~4곳 — 새 인자는 기본값 None 이라 안 고쳐도 된다. 마이그레이션 없음. manifest 사본 `infra/policies/pair.yml` 에도 절을 더해야 `test_짝_검사용_manifest` 가 붉지 않는다 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드만 바뀐다. 이전 이미지로 돌리면 끝. 지표 계열은 Grafana 에 남을 뿐이다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 열린 질문 없음. 「`unclaim` 지표는 APP-871 것을 재사용」·「busy 가시성 맞춤 안 함」은 감독 지시 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/policies/runtime.py` | 운영 값 정책 모음 | `AnalysisQueuePolicy` 추가(가시성·연장 주기·연결·읽기 시한·재시도·호출 상한·알림 횟수, validator 둘) |
| `src/heymoa/infrastructure/policies/heymoa.yml` · `infra/policies/pair.yml` | manifest 와 짝 검사 사본 | `analysis_queue` 절 |
| `src/heymoa/infrastructure/policies/loading.py` | `Manifest` · `Policies` | `analysis_queue` 필드 |
| `src/heymoa/infrastructure/container/adapters.py` | `build_async_sqs_client()` 설정 없음 | 정책을 받아 `AioConfig` 로 연결·읽기 시한·재시도를 건다 |
| `src/heymoa/infrastructure/workers/queue_consumer.py` | 모듈 상수 가시성·주기, 연장 실패는 WARNING 만 | 정책 주입, 연장 호출 `fail_after`, 연속 실패·ERROR, `extend_failure` 지표, 생성 때 큐 라벨 0 선등록, `read_timeout > WAIT_SECONDS` 검사 |
| `src/heymoa/infrastructure/observability/queue_consumer.py` | 메시지·시간·수신 실패·처리기 실패 | `extend_failure` 카운터, `register_queue(queue)` |
| `src/heymoa/infrastructure/observability/analysis_runs.py` | (신규) | `AnalysisRunObserver(analysis)` — `heymoa.analysis_run.event` 와 0 선등록 |
| `src/heymoa/infrastructure/observability/meeting_analysis.py` · `project_analysis.py` | APP-871 의 release 카운터·stage | 생성자에서 release 계열 0 선등록 |
| `src/heymoa/application/services/meeting_analysis/meeting_execution_service.py` | `_take_over` · `_execute` · `resend_archived` · `_run` 로그 | `report_event` 콜백(인수·busy·재전송), 시작·종결 로그 `request_id` |
| `src/heymoa/application/services/project_analysis/project_execution_service.py` | 같은 모양 | 같은 변경 + 종결 INFO 한 줄 |
| `src/heymoa/infrastructure/container/analysis_lanes.py` | 소비자·서비스 조립 | 정책을 클라이언트 팩토리·소비자에, `AnalysisRunObserver` 를 서비스에 넘김 |
| `tests/unit/application/policies/test_analysis_queue_policy.py` (신규) · `tests/unit/infrastructure/policies/test_manifest.py` · `test_analysis_queue_consumer.py` · `test_container.py` · `tests/unit/application/meeting_analysis/test_execution_ownership.py` · `tests/unit/application/project_analysis/` · `tests/integration/test_meeting_queued_execution.py` · `test_project_execution.py` | 기존 시험 | 정책 거절, 시한·연속 실패·ERROR, 클라이언트 설정, 0 선등록, 사건 카운터, `request_id` 로그 |

배치: 큐 라벨 0 선등록은 관측 클래스(`QueueConsumerObserver.register_queue`)가 갖고 소비자 생성자가 부른다 — 라벨 상수가 한 곳에 있어야 실제 사건의 라벨과 어긋나지 않는다. 실행 서비스 사건은 `AnalysisRunObserver` 한 클래스·한 파일.

## 순서

### 1. 큐 호출 정책 절

- 바꾸는 것: `runtime.py` `AnalysisQueuePolicy`(validator: `call_timeout < extend_every`, `extend_every × alert < visibility`), `heymoa.yml`·`pair.yml` 절, `loading.py` `Manifest`·`Policies`. 시험: 두 validator 거절, manifest 절 누락 거절(`test_manifest` parametrize 에 `analysis_queue` 추가)
- 검증: `uv run pytest tests/unit/application/policies tests/unit/infrastructure/policies -m "not eval"` · `uv run mypy`
- 되돌리기: 이 커밋만 revert

### 2. SQS 클라이언트 시한·재시도

- 바꾸는 것: `adapters.py` `build_async_sqs_client(policy)` 가 `AioConfig` 를 넘김, `analysis_lanes.py` 가 `partial` 로 정책을 묶음. 시험: `test_container.py` 에서 설정 번역(연결·읽기·재시도)이 정책 값과 같다
- 검증: `uv run pytest tests/unit/infrastructure/test_container.py -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 3. 연장 호출 상한·연속 실패·큐 지표 선등록

- 바꾸는 것: `queue_consumer.py` 정책 주입(모듈 상수 제거), `_keep_invisible` 에 `fail_after`·연속 실패·ERROR·`report_extend_failure`, 생성자에서 `register_queue` 와 `read_timeout > WAIT_SECONDS` 검사. `observability/queue_consumer.py` 카운터·`register_queue`. 시험: 매달림 → 시한 안 실패 + 카운터 1 + 처리 계속, 연속 N 회 ERROR 한 번·성공 뒤 리셋, 생성만으로 `kept/busy`·`extend_failure` 0, 기존 30초·120초 시험은 정책 값으로
- 검증: `uv run pytest tests/unit/infrastructure/test_analysis_queue_consumer.py tests/unit/infrastructure/test_container.py -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 4. 실행 사건 지표

- 바꾸는 것: `observability/analysis_runs.py` 신설, 두 실행 서비스에 `report_event`(`_take_over` 인수 둘·busy, `_execute` TERMINAL 재배달, `resend_archived`), `meeting_analysis.py`·`project_analysis.py` 생성자 release 0 선등록, `analysis_lanes.py` 배선. 시험: 관측 클래스 생성만으로 0 계열, 각 사건이 1 — 회의 `MemoryRuns` 단위, 프로젝트 통합(`report_stage` 처럼 콜백 수집)
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/application/project_analysis tests/unit/infrastructure/observability tests/integration/test_project_execution.py -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 5. 분석 시작·종결 로그 `request_id`

- 바꾸는 것: 두 `_run` 시작 로그와 `_log_regions` 에 `request_id=`, 프로젝트 결과 보관 뒤 「프로젝트 분석 종결」 INFO. 시험: 통합 시험의 로그 단언에 `request_id=` 추가
- 검증: `uv run pytest tests/integration/test_meeting_queued_execution.py tests/integration/test_project_execution.py -m "not eval"`
- 되돌리기: 이 커밋만 revert

## 마지막 관문

5 까지 끝난 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로 한 번 돌린다. PR 은 APP-871 이 `dev` 에 들어간 뒤 감독이 연다.

## 안 하는 것

- busy 가시성 맞춤 — spec 「범위 밖」
- 임대 갱신 — APP-873 (이 브랜치 위에 쌓는다)
- `heymoa-ai` 큐 소비자(`SqsConsumer`)의 시한 — 연장이 없는 다른 소비자
- 알람 규칙·대시보드
