# DB 접근 계층 재구성 — 구현 순서

- 이슈: [APP-862](https://linear.app/minswon/issue/APP-862)
- spec: docs `docs/app-862/db-access-layer:projects/_미분류/APP-862/spec.md` @ `1bec399`
- 프로젝트 브랜치: 없음
- APP 브랜치: `refactor/app-862/db-access-layer` ← `dev`
- 병합: APP → `dev` 는 PR 을 열고 squash. 검사 넷 · 짝 검사 · 피어 리뷰를 통과한 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. HTTP 라우트(`presentation/api/v1/agent_chats.py` 둘 · `health.py`)와 SQS · Valkey 형식을 건드리지 않는다. 턴 직렬화의 근거인 server 409 는 docs `contracts/agent-chat-flow.md` 41행에서 확인했다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | `006d8472` 에서 다시 셌다. 세션 여는 자리 71곳 · 13파일은 spec 과 같다. `text()` 는 이 grep(`= text(` · `text("` · `text(f"`)으로 48 이다 — spec 의 46 과 패턴 차이일 뿐 결정에 영향이 없다. 시제품 결과(적합성 · 상호 재개 · 동시 쓰기 · 같은 thread 경쟁 · 취소 · 읽기 전용)는 로컬 Postgres 17 에서 돌린 것이다. 뜨거운 경로 지연은 **아직 재지 않았다** — 1단계가 잰다 |
| 경계 | 영향받는 호출자 · 마이그레이션 · 테스트 더블을 모두 확인했나 | 조립 5파일(`container/__init__.py` · `adapters.py` · `analysis_lanes.py` · `lanes.py` · `live_lanes.py`), 채팅 저장기 소비 5파일(`agent/chatbot/builder.py` · `runner.py` · `branches/explore.py` · `branches/plan.py` · `explorers/loop.py` — 셋은 `checkpointer=False` 라 바뀌지 않음), 운영 스크립트 2(`scripts/live_cycles.py` · `live_reprocess.py`), 벤치마크 1(`benchmarks/chat/runtime/indexed_search.py`), 테스트 44파일(통합 31 · 단위 9 · 평가 2 · 대역 1 · 재생 1), `migrations/env.py`(checkpoint 표를 autogenerate 에서 빼는 목록), 작업 정의 `deploy/ecs/task-definition.json` 의 `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS`. 관계 원장은 `relation_events` 의 기본 키가 이미 `(note_id, seq)` 라(0024) advisory lock 을 지우는 데 마이그레이션이 필요 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 마이그레이션은 더하기만 한다(`leases` 표 · checkpoint 표 채택). 저장기는 공식 저장기와 같은 데이터를 읽고 쓴다(시제품 양방향 확인). 옛 임대 칸은 남긴다. 앱만 되돌리면 되고 데이터 복구가 없다. 못 되돌리는 칸 삭제는 다음 배포다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | OTel SQLAlchemy 지표 — 운영이 끈다(작업 정의)고 확인해 spec 에서 닫았다. 취소 뒤 몫 반환 · 직렬화 재시도 · `lock_timeout` 은 2단계 시험이 답한다. 옛 앱 호환 칸 삭제 시점은 이번 배포 범위가 아니라 막지 않는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/interfaces/storage.py` | (신규) | `StorageError` · `StorageUnavailableError` · `StorageTimeoutError` · `StorageConflictError` |
| `src/heymoa/application/policies/runtime.py` · `infrastructure/config/settings.py` | `DatabasePolicy` 전체, `DB_POOL_TIMEOUT_SECONDS` · `DB_CHECKPOINT_*` 환경변수 | 9단계에서 삭제. DB 설정은 `DATABASE_URL`(+ 개발용 `DB_ECHO`)뿐 |
| `src/heymoa/infrastructure/persistence/database/` | (신규 폴더) | `engine.py`(동기 엔진) · `transaction.py`(`@transactional` · `TxSettings` · `current_session` · 합류 전파 · 지연 연결 · 취소 · 번역) · `columns.py`(`Base` · `TsidColumn`) · `errors.py`(SQLSTATE → 우리 오류 표) · `locks.py`(용도별 advisory) · `metrics.py` · `compensation.py`(`let_go` 를 공통으로) |
| `src/heymoa/infrastructure/persistence/engine.py` | async 엔진 · `Base` · `connect_options` · `database_now` | 9단계에서 삭제 (그 전엔 공존) |
| `src/heymoa/infrastructure/persistence/checkpoints.py` | psycopg 풀 · 공식 저장기 · `setup()` | `checkpoints/saver.py` · `checkpoints/rows.py` 로 대체 후 삭제 |
| `src/heymoa/infrastructure/persistence/meeting_analysis.py` · `project_analysis.py` · `meeting_archive.py` · `project_archive.py` | 두 벌 | `runs/` 폴더: `repository.py`(`PgRuns`) · `meeting.py` · `project.py` · `archive.py` · `leases.py` · `rows.py` |
| `src/heymoa/infrastructure/persistence/live/repository.py` · `statements.py` · `rows.py` | port 넷을 한 클래스(480줄) | `progress.py` · `index_progress.py` · `arrivals.py` · `rows.py`(`Live*Record`) |
| `src/heymoa/infrastructure/persistence/live/relation_event_dao.py` | advisory lock → 개수 → 쓰기 | 기본 키 충돌 → `RelationLedgerConflictError` |
| `src/heymoa/infrastructure/persistence/search/*.py` | `text()` 대부분 | 전부 ORM 식. 측정에서 확실히 느린 것만 `search/queries.py` 원문 |
| `src/heymoa/infrastructure/persistence/deleted_note_dao.py` | f-string SQL 9곳 | 모델 목록 순회 |
| `src/heymoa/infrastructure/observability/database_pool.py` | 손 지표 | 삭제 (경계 지표가 대신) |
| `src/heymoa/application/services/live_dispatch/reports.py` | 예외 이름 문자열 `"OperationalError"` | `StorageError` 계열 이름 |
| `src/heymoa/infrastructure/workers/deleted_note_sweep.py` | SQLAlchemy 예외 직접 import | `StorageUnavailableError` |
| `src/heymoa/infrastructure/container/*.py` | `create_session_factory(engine)` 를 넘김 | 엔진을 한 번 만들어 경계에 등록, 리포지토리는 세션을 안 받음 |
| `migrations/versions/0026_db_access_layer.py` | (신규) | checkpoint 표 채택(있으면 그대로). **이 이슈의 마이그레이션은 이것 하나** |
| `migrations/env.py` | checkpoint 표를 autogenerate 에서 뺌 | 레코드가 생겼으므로 목록 정리 |
| `pyproject.toml` | `greenlet` · OTel psycopg/sqlalchemy 계측 · `rfc8785` | 앞 셋 삭제, `rfc8785` 는 벤치마크 묶음, `advanced-alchemy` · (시험용) `langgraph-checkpoint-conformance` 추가 |
| `deploy/ecs/task-definition.json` | `OTEL_PYTHON_DISABLED_INSTRUMENTATIONS=psycopg,sqlalchemy` | 계측이 없으므로 그 줄 삭제 |
| `src/heymoa/infrastructure/policies/heymoa.yml` | `database:` 두 풀 몫 | 풀 셋 (`purposes:` 는 구현 뒤 삭제 — 엔진이 사용처를 알면 의존이 거꾸로 섭니다) |

**배치를 여기서 정한 것**
- ~~`Purpose` 관측 태그~~ 구현 뒤 삭제했다. 엔진에 사용처를 알리는 것은 의존이 거꾸로 선 것이라는 사용자 판단
- 우리 저장 오류는 port 가 약속하므로 application(`interfaces/storage.py`)에 둔다. SQLSTATE 번역 표는 infrastructure(`database/errors.py`)
- 레코드는 지금 `search/rows/` 관례대로 영역마다 `rows`

## 순서

### 1. 전환 전 기준선

- 바꾸는 것: 코드 없음. `docs/issues/APP-862-db-access-layer/docs/baseline.md` 에 뜨거운 경로 쿼리(실시간 측정 둘 · 채팅 trigram · 벡터 · 명제 의미/표면 · 프로젝트 측정)의 실행 계획과 지연(같은 시험 데이터, 반복 횟수 · 분포 기록)
- 검증: 문서에 쿼리마다 계획 · p50 · p95 가 있다
- 되돌리기: 문서만

### 2. 트랜잭션 경계와 동기 엔진 (기존 async 엔진과 공존)

- 바꾸는 것: `database/` 전체, `interfaces/storage.py`, `observability/database.py`, 경계 시험. 정책 · 설정은 건드리지 않는다
- 시험: 읽기 전용 위반 막힘 · 격리 수준 · 직렬화 실패 재시도 · **취소 뒤 DB 에 남은 쿼리 0 · 풀 대여 0** · 중첩 경계 합류 · 첫 쿼리 전 연결을 안 쥠 · SQLSTATE 계열마다 번역
- 검증: `uv run pytest tests/unit/infrastructure/persistence/database tests/integration/persistence/database -n 0` (통합은 직렬)
- 되돌리기: 이 커밋만 revert — 아직 아무도 경계를 안 쓴다

### 3. checkpoint 저장기

- 바꾸는 것: `checkpoints/saver.py` · `rows.py`, 마이그레이션 0026 에 checkpoint 표 채택, 조립을 새 저장기로, `checkpoints.py` · `setup_checkpoints` · psycopg 풀 삭제. 직렬화는 경계 밖(준비 → 경계 → 해석)
- 시험: conformance 기본 다섯 · 공식 ↔ 자체 상호 재개 · 같은 checkpoint 동시 `aput_writes` · 다른 thread 동시 실행 · 직렬화 무거운 상태에서 점유 시간
- 검증: `uv run pytest tests/integration/test_checkpoint_saver.py tests/integration/test_tool_approval.py tests/integration/test_chat_turn_runs.py -n 0`
- 되돌리기: revert 하면 공식 저장기로 돌아가고 데이터는 그대로 읽힌다

### 4. 칸 타입과 레코드 이름 (5~7단계에 흡수)

리포지토리를 경계로 옮길 때 그 레코드를 어차피 손대므로, 칸 타입(`TsidColumn` · `text_enum`)과 이름은 각 단계에서 함께 바꾼다. 따로 하면 같은 코드를 두 번 고친다.


- 바꾸는 것: `TsidColumn` · `Enum(native_enum=False)` · `Vector` 칸으로 기존 레코드 정리, `LiveContext*Record` → `Live*Record`. 스키마 변화 없음(마이그레이션 autogenerate 가 빈 차이를 내는지로 확인)
- 검증: `uv run alembic check` 와 영향 통합 시험
- 되돌리기: revert

### 5. 실행 저장소 하나와 임대 헬퍼

- 바꾸는 것: `runs/` 폴더, 임대는 칸 그대로 두고 조건부 UPDATE 헬퍼 하나로(새 표 없음)
- 검증: `uv run pytest tests/integration/test_meeting_analysis_runs.py tests/integration/test_project_analysis_runs.py tests/unit/application -n 0` 와 임대 경쟁 시험
- 되돌리기: revert. 데이터 위치가 그대로라 되돌림 위험이 없다

### 6. 실시간 영속 계층

- 바꾸는 것: `live/` 를 port 별로 쪼갬, 관계 임대를 5단계 헬퍼로, 관계 원장의 advisory lock 삭제(기본 키 충돌로)
- 검증: `uv run pytest tests/integration/test_live_context_persistence.py tests/integration/test_live_context_dispatch.py tests/integration/test_live_pull_waiting.py tests/integration/test_relation_ledger.py tests/integration/test_relation_flow_ledger.py -n 0`
- 되돌리기: revert

### 7. 검색 계층

- 바꾸는 것: `search/` 전부 ORM 식(trigram · CTE · 윈도 · `unnest` 포함). 기준선과 같은 데이터로 재서 확실히 느려진 쿼리만 `queries.py` 원문으로 두고 근거를 `baseline.md` 에. 실행 계획 고정 시험
- 검증: `uv run pytest tests/integration/test_search_lanes.py tests/integration/test_trigram_search.py tests/integration/test_context_index.py tests/integration/test_project_knowledge_index.py tests/integration/test_transcript_units.py -n 0` 와 계획 시험
- 되돌리기: revert

### 8. 삭제 정리와 오류 소비자

- 바꾸는 것: `deleted_notes.py`, `reports.py` 의 이름 문자열, `deleted_note_sweep.py` 의 SQLAlchemy import
- 검증: `uv run pytest tests/integration/test_deleted_notes.py tests/unit -k "sweep or report"` 와 grep(`persistence/` 밖 `sqlalchemy.exc` · `psycopg.errors` 0건)
- 되돌리기: revert

### 9. 옛 길 걷기

- 바꾸는 것: async 엔진 · `engine.py` · `create_session_factory` · `database_pool.py` 삭제, `DatabasePolicy` 전체와 DB 환경변수 삭제, `heymoa.yml`, 의존성(`greenlet` · OTel 두 계측 · `rfc8785` 이동), 작업 정의 줄, 스크립트 · 벤치마크 · 시험 대역을 동기 엔진으로
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter` 와 grep(`async_sessionmaker` · `AsyncConnectionPool` · `session_factory` 0건)
- 되돌리기: revert

### 9b. 어노테이션 기반 주입 (2026-10-03 사용자 결정: A — 작은 등록기 직접)

- 바꾸는 것: `infrastructure/injection.py` 하나(`Inject` 표식 · `@component` · `Registry`). 저장소(`Pg*`)의 생성자가 `Annotated[Database, Inject]` 로 싱글턴 `Database` 를 받고, 조립 함수는 `registry.get(Pg…)` 로 꺼낸다. 조립 함수가 `database` 를 실어 나르던 인자가 사라진다. DI 라이브러리는 안 들인다 — `writing-code` 의 "DI 라이브러리 안 씀" 은 유지하고 등록기를 쓴다는 문장만 보탠다(하네스 PR)
- 검증: 검사 넷, 시험 대역은 `registry.singleton(Database, 대역)` 으로 바꿔 끼움
- 되돌리기: revert. **되돌리는 조건:** 등록기가 수명(요청 · 범위) 관리까지 맡아야 하면 그때 라이브러리로 올린다

### 10. 기준선 다시 재기

- 바꾸는 것: `baseline.md` 에 전환 뒤 값을 같은 방식으로. p95 가 나빠진 쿼리는 `queries.py` 원문 SQL 로 되돌리고 그 사실을 적는다
- 검증: 쿼리마다 전후 값이 나란히 있다

## 마지막 관문

10단계 뒤 한 번: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`, 이어서 `uv run pytest -m "pair and not eval"`(`heymoa-app:local` 이미지 필요, 없으면 실패로 본다). 그다음 tester → 피어 리뷰 → PR.

## 알고 받는 위험

- **쿼리 상한(statement timeout)을 두지 않는다.** 옛 코드는 checkpoint 풀에만 10초를 걸었다(APP-766 설계 안전장치, 사고로 증명된 것 아님). 일반 풀에는 원래 없었다. 이제 풀이 하나라 멈춘 checkpoint 쿼리도 같은 풀을 잡지만, 취소된 호출은 경계가 `cancel_safe` 로 쿼리를 끊는다. **되돌리는 조건:** 운영에서 `heymoa.db.hold` p99 가 수십 초를 넘거나 풀 대기(`StorageUnavailableError` 풀 시간 초과)가 한 번이라도 생기면 `connect_args` 에 `statement_timeout` 하나를 건다.

## 안 하는 것

- 되돌린 옛 앱 호환 칸 삭제 — 다음 배포에서 별도 이슈로
- 채팅 턴 Valkey 잠금 제거 · 관계 임대를 cycle 에 합치기 · 바깥 API 오류 데코레이터 · durability 변경 · checkpoint 보존 기간 — spec 의 범위 밖
- writing-code 의 데코레이터 이름 관례 — 하네스 PR
