# 확정 전사 pull부터 원자적 watermark 전진까지

- 이슈: [APP-466](https://linear.app/minswon/issue/APP-466)
- spec: docs `docs/app-466/live-dispatch:projects/PRO-33-회의-중-맥락-연결/spec/APP-466/spec.md` @ `76dd4a1` — [docs#15](https://github.com/team-minswon/docs/pull/15) 리뷰 중
- 프로젝트 브랜치: `pro-33/회의-중-맥락-연결` ← `dev`
- APP 브랜치: `feat/app-466/live-dispatch` ← `feat/app-452/context-classifier` 임시 stack
- 병합: APP-452를 PRO에 squash한 뒤 APP-466을 최신 PRO로 rebase하고 APP → PRO는 `squash`, PRO → `dev`는 `rebase`
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | APP-452 HEAD `5bd8d8e`의 `ContextClassifier`, `ClassificationSnapshot/Result`, `TiktokenCodec(o200k_base)`를 재사용한다. APP-451은 server worktree에 controller·DTO·query interface만 있고 service·DAO·생성 계약은 미완료이며 APP-453 코드는 없다. AI HTTP client는 reviewed proposal에 맞춰 strict하게 만들되 APP-451/453 생성 계약 commit을 pin하기 전 `LIVE_CONTEXT_ENABLED=false`로 둔다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 회의 종료 분석 왕복 p50 5.7초(n=44)는 실시간 lane이 아닌 상한 어림이고 최장 발화·속도는 n=1이다. 150 tokens·15초·polling 1초·`max_failures=3`은 시작값이며 실시간 분포를 재기 전에는 목표값으로 해석하지 않는다. 각 execution cycle의 8초 deadline은 APP-452 handoff 계약이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 신규 worker라 기존 호출자는 없다. 기존 classifier와 tokenizer를 소비하고 `PgSingleFlight`를 재사용한다. APP-466 `0007`은 AI progress·attempt 두 표만 만들며 progress의 operational lane 상태와 payload 전 retry ledger도 여기서 소유한다. APP-451 server PR은 `meeting_ended_at`·raw discovery/segments service·DAO·생성 계약을, APP-453 server PR은 `liveContextBoundarySequence`·EndMeeting 원자 capture·candidate/revision/run/operation/evidence/context-anchor/resolution/outbox migration·snapshot/apply/recovery·생성 계약을 소유한다 |
| 되돌리기 | 복구 비용은 얼마인가 | worker를 끄면 server 정본에는 새 쓰기가 없다. 운영 활성화 후 rollback은 `LIVE_CONTEXT_ENABLED=false`와 이전 application version으로 하고 AI ledger는 보존한다. Progress·attempt를 지우면 같은 범위에 새 runKey가 나와 server 멱등으로 중복을 막을 수 없다. `0006` downgrade는 production activation 전 또는 server ledger와 명시적으로 reconcile한 경우만 한다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 왕복·발화 속도·polling·retry 상한은 lane을 켠 뒤 관측할 튜닝 질문이다. 시작값과 activation gate는 확정되어 구현을 막지 않는다. server 저장은 별도 PR로 분리한다는 사용자 결정과 세 pane의 최종 합의를 반영했다 |

## 무엇을 건드리나

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `migrations/versions/0007_live_context_dispatch.py` | (신규) | `live_context_progress`, `live_context_attempts`와 제약·index |
| `src/heymoa/domain/value_objects/live_dispatch.py` | (신규) | apply·attempt·lane·batch gate 상태 enum |
| `src/heymoa/application/dto/live_dispatch.py` | (신규) | discovery, committed segment, page, progress, prepared attempt, apply 결과 DTO |
| `src/heymoa/application/interfaces/live/source.py` | (신규) | APP-451 discovery·segments pull port |
| `src/heymoa/application/interfaces/live/runs.py` | (신규) | APP-453 snapshot·PUT·recovery GET port |
| `src/heymoa/application/interfaces/live/payloads.py` | (신규) | APP-452 결과를 durable canonical bytes로 만드는 `ApplyPayloadCodec` port |
| `src/heymoa/application/interfaces/live/progress.py` | (신규) | local pending note 열거, progress·attempt 조회, 원자 terminal·timeout reconciliation port |
| `src/heymoa/application/dto/live_transitions.py` | (신규) | timeout 전에 결정하는 discriminated `DurableTransition` union |
| `src/heymoa/application/policies/live_batching.py` | (신규) | token/time/boundary prefix 선택 순수 정책 |
| `src/heymoa/application/services/live_dispatch/` | (신규) | discovery·local pending 합집합, recovery-first note state machine, retry, timeout reconciliation, watermark 조율 |
| `src/heymoa/infrastructure/server/live_context.py` | (신규) | 상태·봉투·TSID를 엄격히 검증하는 APP-451/453 HTTP client |
| `src/heymoa/infrastructure/server/live_context_payload.py` | (신규) | APP-452 결과 wire mapping, NFC·RFC 8785·SHA-256 canonical bytes |
| `src/heymoa/infrastructure/persistence/live_context/` | (신규) | SQLAlchemy row, local pending query, progress·attempt·timeout intent 원자 저장 adapter |
| `src/heymoa/infrastructure/persistence/locks.py` | advisory unlock을 취소된 scope에서 기다림 | bounded shield release와 실패 connection 폐기 |
| `src/heymoa/infrastructure/workers/live_dispatch.py` | (신규) | tick 반복, 장애 backoff, cancellation 전파 |
| `src/heymoa/infrastructure/config/settings.py` | runtime 설정 | activation, token/time threshold, polling 설정 추가. `max_failures=3`은 durable 전이와 함께 코드에 고정 |
| `src/heymoa/infrastructure/container.py` | classifier까지만 조립 | 같은 classifier·tokenizer를 worker와 공유하고 task 수명 관리 |
| `src/heymoa/infrastructure/agent/live/classifier.py` | factory 내부에서 tokenizer 생성 | `TokenCodec`을 주입받아 worker와 동일 instance 공유 |
| `src/heymoa/infrastructure/server/live_contract.py` | (신규) | build의 생성 계약 artifact hash pin과 배포된 server revision preflight |
| `deploy/compose.yml` | live context activation 설정 없음 | server 선배포 전 `LIVE_CONTEXT_ENABLED=false` 명시 |
| `pyproject.toml`, `uv.lock` | RFC 8785 직접 의존성 없음 | `rfc8785` direct dependency 고정 |
| `tests/doubles/live_context.py` | (신규) | source·runs·payloads·progress 네 port와 classifier의 공용 fake |
| `tests/unit/application/live/` | classifier 계약 테스트 | batching·payload·dispatch·worker 회귀 추가 |
| `tests/unit/infrastructure/server/` | 기존 server client 테스트 | MockTransport wire·status·exact bytes 회귀 추가 |
| `tests/fixtures/contracts/live-context-server-openapi.json` | (신규) | APP-451/453가 발행한 생성 계약 pin fixture |
| `tests/unit/infrastructure/server/test_live_contract.py` | (신규) | fixture·client parity와 enabled SHA 기동 gate |
| `tests/integration/` | migration·lock 선례 | progress/attempt 원자성·crash recovery·container 수명 검증 추가 |

`src/heymoa/application/interfaces/live/classifier.py`, `application/dto/live_context.py`,
`infrastructure/agent/live/`의 graph·node, `infrastructure/llm/tokenizer.py`는 수정 대상이 아니라 재사용 대상이다.
APP-466이 raw segment와 candidate를 조합해 snapshot을 복제하지 않는다.

## 순서

### 1. Pull·run·progress 계약과 batch prefix 정책

- 바꾸는 것: live dispatch enum·DTO·source/runs/payloads/progress 네 port·`FakeApplyPayloadCodec`을 포함한 공용 fake를 추가하고, `o200k_base`로 segment별 token을 합산하는 순수 batching policy를 TDD로 구현한다. Progress port는 `pending_note_ids()`와 `reconcile_timeout(DurableTransition)`을 포함하고, transition은 boundary·retry·prepared·lane block·unknown·terminal의 discriminated union으로 두어 optional field 조합을 막는다. `LaneStatus`는 batch 선택의 진실이 아니라 operational stop metadata다
- 증명할 것: sequence 연속성, 150-token 최초 prefix, 단일 oversize segment, `finalizedAt` 15초 gate, active tail 대기, 종료 backlog 반복 분할, threshold 미달 final tail, boundary 0, boundary 초과 거부
- 검증: `uv run pytest tests/unit/application/live/test_live_batching.py -q && uv run mypy`
- 되돌리기: 부르는 곳과 저장이 없어 이 커밋만 revert하면 원상복구된다

### 2. Progress lane·payload 전 retry·원자 terminal commit

- 바꾸는 것: `0007` migration과 `PgLiveProgressRepository`를 구현한다. Progress의 batch 선택 상태는 watermark·immutable boundary뿐이며 별도 `LaneStatus ACTIVE | BLOCKED_AUTH | BLOCKED_CONTRACT | STOPPED_NOT_FOUND`와 failure가 operational stop을 가진다. Attempt는 payload 전 `RETRYABLE_FAILURE`에서만 snapshotKey·canonical bytes/hash가 nullable이고, 같은 row를 `PREPARED`로 승격하면 셋이 모두 필수다. `pending_note_ids()`는 ACTIVE이면서 unresolved attempt가 있거나 boundary가 없거나 watermark가 boundary에 못 미친 note를 열거한다. `reconcile_timeout()`은 note 잠금 안에서 attempt intent는 runKey row, boundary/lane intent는 progress note row를 잠그고 timeout 전 exact intent만 한 transaction으로 replay/no-op/reject한다. `BoundaryTransition`은 row 없음/null→B/same B를 insert/update/no-op하고 다른 B·watermark>B를 거부하며 lane metadata와 attempt를 보존한다
- 증명할 것: watermark 단조 증가와 boundary 불변, lane block/resume이 watermark·boundary를 보존하고 blocked lane의 재시작 상태가 durable함, ACTIVE local pending의 정확한 선택과 완료·blocked 제외, note당 unresolved attempt 하나, snapshotKey·bytes·hash 셋은 함께 null/non-null이고 `RETRYABLE_FAILURE`는 null, `PREPARED | UNKNOWN | PROCESSED`는 non-null, pre/post-payload가 모두 가능한 `ABANDONED | STALE`은 두 모양을 허용하는 CHECK, retry(null)→abandoned(null)·stale(null), payload 전 failure count 누적과 같은 row PREPARED 승격, exact BYTEA round-trip, `PROCESSED | ABANDONED` terminal과 watermark 전진의 단일 transaction, stale/unknown의 watermark 유지, apply block이 PREPARED row를 보존함, terminal 불변과 rollback 뒤 둘 다 미반영. Retry count ack loss, PREPARED insert/promotion ack loss, lane block, UNKNOWN, 각 terminal replay는 DB의 같은/더 앞선 상태를 no-op하고 identity·payload·count·failure·terminal이 다르면 거부한다
- 검증: `uv run pytest tests/integration/test_live_context_persistence.py tests/integration/test_migrations.py -q`
- 되돌리기: production activation 전에는 코드를 revert하고 Alembic을 `0006`으로 downgrade할 수 있다. 활성화 후에는 worker만 끄고 ledger를 보존하며, server ledger reconcile 없이 downgrade하지 않는다

### 3. Canonical apply payload와 교차 언어 golden

- 바꾸는 것: application에 `ApplyPayloadCodec` port와 `PreparedApply` DTO를 두고 infrastructure에서 주입한다. `rfc8785`를 고정하고 APP-452 결과 DTO의 실제 유형에서 operation discriminator를 만들며, service가 전달한 runKey·UTC millisecond timestamp·NFC·key collision·number 검증 뒤 final UTF-8 bytes와 SHA-256을 만든다
- 증명할 것: 여섯 operation과 중첩 RESOLVE/drop/provenance round-trip, raw operation 자기보고 무시, decomposed Unicode·key collision·NaN/Infinity·sub-millisecond 반례 거부, APP-452의 Python/Kotlin golden hash, 저장 bytes와 PUT bytes 동일
- 검증: `uv run pytest tests/unit/infrastructure/server/test_live_context_payload.py -q && uv run ruff check src/heymoa/infrastructure/server/live_context_payload.py tests/unit/infrastructure/server/test_live_context_payload.py`
- 되돌리기: 아직 network와 연결하지 않아 dependency와 codec commit만 revert할 수 있다

### 4. 상태를 보존하는 strict server HTTP client

- 바꾸는 것: APP-451 discovery/segments와 APP-453 snapshot/apply/recovery를 typed port로 구현한다. 공통 internal-token client를 쓰되 status·schema 실패를 하나의 예외로 뭉개지 않는다
- 증명할 것: 400/`REJECTED_INVALID`/apply 404 → contract block, 401 → auth block, snapshot 404 `NOTE_NOT_FOUND` → stopped, snapshot 409 `CONTEXT_CLASSIFICATION_SNAPSHOT_STALE` → requery, recovery GET 404 `CONTEXT_CLASSIFICATION_RUN_NOT_FOUND` → same PUT다. Recovery 200의 payloadHash는 durable expected hash와 같아야 하며 mismatch는 attempt를 보존한 lane contract block이다. Generic `NOT_FOUND`, 알 수 없는 code, status/code 불일치, malformed envelope는 contract block이다. Discovery·segments·snapshot read-only 요청의 5xx/connect/read timeout·error는 retryable이다. PREPARED 뒤 PUT connect 실패는 상태를 PREPARED로 유지해 다음 cycle GET-first로 확인하고, read timeout/error·모호한 write error·5xx는 UNKNOWN이다. Post-PREPARED 실패는 `max_failures`를 소비하지 않는다. Recovery GET 일시 실패는 PREPARED/UNKNOWN을 그대로 유지한다. canonical TSID·봉투·boundary mismatch는 contract block이다
- 검증: `uv run pytest tests/unit/infrastructure/server/test_live_context.py -q`
- 되돌리기: worker가 아직 조립되지 않아 HTTP adapter commit만 revert할 수 있다

### 5. Recovery-first dispatch state machine

- 바꾸는 것: `LiveDispatchService.tick()`과 note 처리 use case를 구현한다. Enabled tick은 global discovery를 최대 한 번 호출하고 `pending_note_ids()`와 순서 보존 합집합을 dedupe해 note당 `PgSingleFlight`를 한 번만 잡는다. Global discovery의 retryable 실패는 관측 후 empty set으로 보고 local pending을 계속하며, auth·contract·schema 실패는 lane mutation·note-scoped 호출 없이 tick을 fail-closed한다. 잠금 안에서 lane status와 unresolved attempt를 먼저 보고 `PREPARED | UNKNOWN`은 note-scoped segments·snapshot·model·apply보다 recovery GET을 먼저 한다. Discovery에 없는 local note는 기존 note-scoped segments를 watermark부터 직접 조회한다. Service가 snapshot 직전 `new_tsid`로 runKey를 메모리에서 정확히 한 번 발급한다
- 조회·경계 증명: Disabled면 discovery를 포함한 모든 호출 0회다. Enabled tick의 discovery는 note 귀속이 아니며, inactive·완료 note는 잠금 재확인 뒤 그 note의 segments·snapshot·apply·recovery 호출 0회다. Discovery/local 중복 note는 한 번만 처리한다. Discovery는 자체 정합성만 검증하고, persisted boundary가 없을 때 discovery active→segments/snapshot ended·max 증가를 정상 수용한다. Segments는 note·`after+1`·양의 연속 sequence·ended boundary를, snapshot은 note·range·minimum max·ended boundary를 검증한다. Page/snapshot에서 처음 본 boundary는 classifier 전에 저장하고 persisted boundary B 뒤의 discovery·page·snapshot active/null/다른 boundary/max 변화·B 초과는 block한다. Ended인데 watermark<B이고 empty page면 block한다
- 실행 증명: 첫 snapshot 성공은 PREPARED를 바로 insert하고 첫 payload 전 retryable failure에서만 RETRYABLE_FAILURE를 insert한다. 그 상태는 같은 runKey·range·누적 count로 snapshot·classifier를 다시 실행하고 성공하면 같은 row를 PREPARED로 승격한다. 첫 durable write 전 crash는 새 runKey/classifier를 허용한다. 첫째·둘째 payload 전 retryable failure는 durable 유지하고 세 번째 총 failure에서만 ABANDONED와 watermark를 원자 전진하며 네 번째 호출은 없다. 첫 snapshot 409는 attempt 0개, 기존 retry row의 409는 STALE이다. `PREPARED | UNKNOWN`은 classifier 0회로 GET부터 수행하고 recovery 200 hash를 대조하며, GET 404만 같은 runKey·hash·bytes를 PUT한다. Success/partial만 processed, output reject는 abandoned, stale은 terminal 후 새 runKey다. Pre-snapshot block은 dummy attempt 없이 lane만 막고, apply/recovery hash mismatch block은 PREPARED/UNKNOWN attempt를 보존해 resume 뒤 GET-first다. Note 하나의 일반 예외는 격리하고 다음 note를 계속하며 cancellation은 잡지 않는다
- timeout 증명: Segments page에서 처음 본 boundary save는 별도 fresh 8초 boundary-persistence cycle, 성공 뒤 snapshot부터는 별도 fresh 8초 execution cycle로 분리한다. 첫 cycle이 예산 대부분을 써도 snapshot은 새 8초를 받는다. Snapshot에서 처음 본 boundary save는 execution cycle 안이다. 각 cancellable await 전에 boundary/retry/prepared/unknown/terminal/lane의 exact timeout intent를 지정한다. Snapshot·model·codec과 apply/PUT 같은 external await용 예측 intent만 failure=`CYCLE_TIMEOUT`이다. Boundary·Retry·Prepared·Terminal·Lane·Unknown repository await는 정상 경로에서 이미 정한 exact result/failure/count를 그대로 replay하고 timeout 때문에 바꾸지 않는다. Recovery GET timeout만 mutation 0회다. Own deadline 발동 시만 최대 1초 shielded DB-only reconciliation으로 해당 intent를 replay하고 cycle을 끝낸다. 최초 pre-payload timeout은 count 1, 세 번째는 ABANDONED/no fourth call이다. Boundary/PREPARED ack timeout 뒤 classifier/apply를 진행하지 않고, PROCESSED ack timeout은 UNKNOWN으로 후퇴하지 않는다. Reconciliation 1초 초과·실패는 성공으로 숨기거나 외부 호출을 추가하지 않으며, bounded shield 뒤 checkpoint에서 pending external cancellation을 재전파한다. Inner `TimeoutError`는 own deadline으로 오인하지 않는다
- 잠금 증명: `PgSingleFlight`와 `PgTurnLock`은 공용 bounded shield release helper로 advisory unlock `True`를 확인한다. Acquisition await가 cancellation·timeout·예외로 미확정되거나 release가 timeout·`False`·예외이면 poisoned physical connection을 pool에 반환하지 않도록 invalidate를 확인하고 필요하면 detach·close한다. 정상 `pg_try_advisory_lock=False`는 poison이 아니다. Cleanup은 총 유한 상한을 갖고 body의 원 cancellation을 덮지 않는다. 독립 PostgreSQL engine 두 개로 acquisition/release cancellation 직후 다른 session의 같은 key 재취득, fallback 뒤 새 backend PID, ghost lock 부재를 검증한다
- 검증: `uv run pytest tests/unit/application/live/dispatch tests/integration/test_live_context_persistence.py tests/integration/locks -q && uv run mypy`
- 되돌리기: worker 조립 전이라 service commit만 revert할 수 있다

### 6. Worker 수명·설정·관측·평가와 container 조립

- 바꾸는 것: `LIVE_CONTEXT_ENABLED=false` 기본값, token/time threshold와 polling 설정, 반복 worker를 추가한다. `max_failures=3`은 현재 persistence가 2→3 terminal만 허용하므로 runtime override로 열지 않는다. Service는 typed `DispatchTickReport`와 단계별 monotonic millisecond를 반환하고 worker는 note/run/range/status/error type 로그와 gate/outcome·단계 지연 저-cardinality metric을 분리해 남긴다. Classifier는 모델 호출에만 붙는 callback으로 시간·usage·provider request ID를 수집하고 observer가 log/metric을 남긴다. 공개 smoke 평가는 결정론적 matcher를 필수 gate로 유지하면서 고정 structured-output judge의 faithfulness·completeness·no-overreach·evidence-alignment를 보조 점수로 기록한다. Classifier factory가 `TokenCodec`을 주입받게 바꾸어 Container가 APP-452 classifier와 worker에 하나의 `TiktokenCodec` instance를 넘긴다. Task 7 전에는 enabled startup을 fail-closed sentinel로 거부하고 production compose에 false를 명시한다
- 증명할 것: factory 기존 호출자는 optional tokenizer fallback으로 호환되고, 주입한 codec version이 graph 결과 `tokenizer_version`에 쓰인다. Disabled면 live server/model/DB 호출과 worker task 0회다. Service가 note 하나의 실패를 typed report로 격리한 뒤 worker 반복이 계속되고, empty success와 failure를 구분한다. Lock miss 무호출, cancellation 전파, task leak 없음, token/time/boundary gate·attempt outcome·존재하는 단계의 지연만 transcript/model/payload text나 exception message 없이 관측한다. 모델 callback은 graph 전체 실행을 막거나 다른 node span을 만들지 않고 usage가 없거나 malformed여도 분류 결과를 깨지 않는다. Metric에는 note/run/hash/range/provider request ID를 싣지 않고 모델 호출과 judge 호출의 시간·token을 합산하지 않는다. Judge 통과는 matcher 실패를 덮지 않으며 calibration 전에는 보조 점수만 기록한다. Shutdown은 worker cancel/await → prompt audit cancel/await → observability flush → HTTP → checkpoint pool → DB engine 순서이며 startup 중간 실패·worker 조기 종료에도 같은 수명 규칙을 지킨다
- 검증: `uv run pytest tests/unit/application/live/dispatch tests/unit/infrastructure/observability tests/unit/infrastructure/config/test_settings.py tests/unit/infrastructure/test_live_dispatch_worker.py tests/unit/infrastructure/test_container.py tests/unit/infrastructure/agent/live/test_classifier.py tests/unit/evaluation/test_live_context_judge.py tests/integration/test_live_context_dispatch.py -q`. 과금되는 `-m eval` smoke는 명시적 승인과 API key가 있을 때만 별도로 실행한다
- 되돌리기: activation 기본값이 false라 조립 commit을 revert하면 기존 서비스 수명으로 돌아간다

### 7. 생성 계약 pin과 전체 회귀

- 바꾸는 것: APP-451/453 server PR의 생성 OpenAPI commit이 나오면 pin commit에서 artifact를 재생성해 fixture bytes/hash와 대조하고 `SUPPORTED_SERVER_CONTRACT_SHA`로 build에 pin한다. APP-453 server PR은 internal-token read-only contract revision 표면에 배포 artifact hash를 내고 AI는 enabled 기동 전 직접 preflight한다. `deploy/compose.yml`은 선배포 확인 전 `LIVE_CONTEXT_ENABLED=false`를 명시한다. 실제 server 정본 저장 코드는 이 레포에서 수정하지 않는다
- 증명할 것: pin한 server commit 재생성 artifact↔fixture parity CI, 배포된 server revision 미응답·mismatch·server 선배포 전 production activation 거부, MockTransport 계약 test, PostgreSQL restart/UNKNOWN recovery, PREPARED 저장 직후·PUT commit 직후 crash recovery, durable PREPARED/UNKNOWN 구간 중복 classifier 0건, abandoned 범위 추적 가능, private transcript를 log/metric에 싣지 않음
- 검증: `uv run pytest tests/unit/infrastructure/server/test_live_contract.py -q && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
- 되돌리기: 생성 계약이 어긋나면 worker를 disabled로 유지하고 AI adapter만 수정한다. server 정본에는 APP-466이 직접 쓰지 않는다

## 마지막 관문

7단계에서 `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 통째로 실행한다.

`pytest`에 `-m`을 직접 주지 않는다. 기본 `addopts`의 `not eval`이 풀리면 과금되는 평가가 함께 실행된다.
APP branch를 합치기 전 APP-452가 PRO branch에 먼저 squash됐는지 확인하고 APP-466을 최신 PRO로 rebase한다.

## 안 하는 것

- APP-452의 의미 분류·schema·resolve·prompt를 다시 구현하지 않는다
- APP-451 server의 `meeting_ended_at`·raw service·DAO·생성 계약과 APP-453 server의 `liveContextBoundarySequence`·EndMeeting 원자 capture·candidate/revision/run/operation/evidence/context-anchor/resolution/outbox migration·snapshot/apply/recovery·생성 계약을 이 레포에 넣지 않는다
- Raw segment로 candidate heads나 immutable snapshot을 AI에서 재구성하지 않는다
- Push 알림, broker, transcript buffer, 시간 기반 종료 회수 조건을 추가하지 않는다
- 실시간 실측 전 threshold를 자동 조정하지 않는다
- 생성 server 계약 commit을 pin하기 전 `LIVE_CONTEXT_ENABLED`를 켜지 않는다

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
-->
