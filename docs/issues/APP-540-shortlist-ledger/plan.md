# 주기마다 모델에게 보여 준 명제 목록 기록 — 구현 순서

- 이슈: [APP-540](https://linear.app/minswon/issue/APP-540)
- spec: docs `docs/app-540/shortlist-ledger:projects/PRO-45-실시간-맥락-역할-경계-정리/spec/APP-540/spec.md` @ `2a0ab52`
- 프로젝트 브랜치: `pro-45/실시간-맥락-역할-경계-정리` ← `dev`
- APP 브랜치: `feat/app-540/shortlist-ledger` ← `pro-45/실시간-맥락-역할-경계-정리`
- 병합: APP → PRO 는 squash (PR, base 가 PRO 이므로 squash 버튼). PRO → dev 는 rebase. 검사 넷과 pair 실시간 lane 을 통과한 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 계약 변경이 없다. `contracts/README.md` owner 표에서 `openapi3-server.yml` 은 server 소유·빌드 생성물이고 apply 요청은 APP-543 뒤 `fromSequence`·`toSequence`·`deltas`·`drops` 넷뿐이다(`server/apply_request.py`). 이 이슈는 그 어댑터를 건드리지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 이 숫자를 하나만 대고 그것을 짐작이라 밝혔다(주기당 수 KB). 이 plan 도 실측 없이 시작하고 6단계에서 pair 실행 뒤 `pg_column_size` 로 잰 값을 PR 본문에 남긴다. 나머지 상한은 코드 심볼(`ClassificationPolicy.max_shortlist_items`·`max_deltas`, `LiveContextPolicy.max_context_segments`)을 가리켰고 그 심볼들이 pro-45 에 있다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `PreparedAttempt` 를 만드는 자리는 `live_dispatch/attempt.py::PendingAttempt.as_prepared` 하나, 컬럼에 쓰는 자리는 `persistence/live/statements.py::attempt_values` 와 `repository.py::_promote` 둘. 테스트 더블 `tests/doubles/live_progress/repository.py` 는 `PreparedAttempt` 를 통째로 들고 있어 필드 추가만 따라온다. 파서 `Dropped` 의 `lane`·`index` 를 읽는 곳은 `agent/live/resolve.py::_read_outputs` 하나이고 그것도 `raw` 만 쓴다. `Dropped(` 를 만드는 자리는 `derive_changes.py` 네 곳과 `resolve.py` 한 곳. 마이그레이션은 `0012` 다음 `0013`, `tests/integration/test_migrations.py` 가 파일명 정렬로 최신을 찾는다 |
| 되돌리기 | 복구 비용은 얼마인가 | 컬럼 추가만이다. 앱을 되돌리면 옛 앱은 그 컬럼을 모르고 INSERT 가 통과한다(`rows.py` 의 ORM 이 컬럼을 나열하므로 옛 앱의 문장에 새 컬럼이 없다). downgrade 는 컬럼을 지우며 관측값만 잃는다. 원장 상태·payload 는 어느 단계에서도 바뀌지 않는다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 넷 중 셋은 spec 이 plan 에 넘긴 것이고 여기서 정한다(아래 "열린 질문의 답"). 보존을 여는 부피 숫자는 6단계의 실측 뒤에 적고, 그때 spec 과 다르면 이슈 댓글 ③ 으로 남긴다. `ClassificationResult.analysis` 는 spec 기본안대로 넣지 않는다 |

### 열린 질문의 답

**`record` 문서의 키 이름.** 컬럼은 자유형 `metadata` 가 아니라 모양이 고정된 문서라 `record` 라 부르고, 모양과 버전은 `application/dto/live/cycle_record.py` 의 `CycleRecord`(pydantic, `schema_version`)가 정한다. 키를 더하거나 뜻을 바꾸면 버전을 올린다. 계약 어휘(`ordinal`·`snapshotKey`·`candidateId`·`segmentId`)를 쓰지 않는다. 최상위 키와 항목은 아래와 같고, 슬롯·줄 번호는 따로 적지 않는다 — 배열 순서가 번호다(`ModelInput` 과 같은 규칙).

| 키 | 값 |
|---|---|
| `schema_version` | 문서 모양의 버전. 지금 `1` |
| `window` | 앞 맥락 줄 순서대로 세그먼트 id 문자열 배열 |
| `batch` | 배치 줄 순서대로 세그먼트 id 문자열 배열 |
| `proposals` | 슬롯 순서대로 `{id, revision, channel, said}`. `channel` 은 `SelectionChannel.value`, `said` 는 세그먼트 id 배열(지금은 빈 배열) |
| `unindexed` | `ModelInput.unindexed` |
| `over_budget` | 토큰 예산으로 밀린 명제 수 (2단계가 만든다) |
| `changes` | 출력 순서대로 `{output_ordinal, operation, target_slot, kind}`. `target_slot` 은 CREATE 면 `null`, `kind` 는 기존 명제를 바꾸면 `null` |
| `drops` | `{output_ordinal, reason, target_slot}` |
| `produced_by` | `{model, prompt, shortlist}` — 이 주기를 만든 것의 버전. 문서 모양의 버전과 다르다 |
| `error` | 조립이 실패했을 때만(`CycleRecordFailure`). `schema_version` 과 예외 클래스 이름뿐이다 |

**지목 비율의 정의.** 분모는 회의 전체 주기의 `proposals` 길이 합, 분자는 `changes` 중 `target_slot` 이 있는 항목의 (주기, 슬롯) 고유 수. 스크립트는 비율과 함께 분자·분모를 그대로 찍어 정의를 바꿀 때 다시 돌리지 않아도 되게 한다.

**되돌리는 조건의 숫자.** 6단계 실측 뒤 PR 본문에 적는다. spec 은 그 값의 N 배를 조건으로 두라 했고, N 은 finalize 때 spec 을 고치며 정한다.

**`analysis`.** 넣지 않는다.

### 질의 목록 (persistence.md 규칙)

| 질의 | 누가 | 조건 | 빈도 | 예산 | 볼륨 |
|---|---|---|---|---|---|
| 시도 행 INSERT 에 `record` 한 컬럼 추가 | `save_prepared`·`promote_prepared` | 기존 문장 그대로 | 주기마다 1회 | 기존 `prepared_persist_ms` 안. 컬럼 하나 늘어난 것이 그 시간을 눈에 띄게 늘리면 안 된다 | 주기당 수 KB (짐작, 6단계에서 실측) |
| note 의 시도 나열 | 스크립트 | `WHERE note_id = ? ORDER BY run_key` | 사람이 돌릴 때 | 없음 (ad hoc) | 회의 하나의 주기 수. 인덱스는 만들지 않는다 — `note_id` 는 미해결 부분 인덱스에만 있고 ad hoc 질의는 seq scan 으로 충분하다. 6단계에서 EXPLAIN 을 한 번 찍어 그 판단을 PR 에 남긴다 |
| 새 명제 조인 | 스크립트 | `transcript_units WHERE run_key IN (…)` | 사람이 돌릴 때 | 없음 | 위와 같다. `run_key` 에 인덱스가 없다(`0010`). 만들지 않는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `migrations/versions/0013_live_attempt_record.py` | (신규) | `live_context_attempts.record` jsonb, NULL 허용. downgrade 는 컬럼 drop |
| `src/heymoa/infrastructure/persistence/live/records.py` | 시도 행 ORM | jsonb 컬럼 `record` 추가 |
| `src/heymoa/infrastructure/persistence/live/statements.py` | `attempt_values` 가 컬럼 값을 만든다 | `PreparedAttempt.record` 를 함께 싣는다 |
| `src/heymoa/infrastructure/persistence/live/repository.py` | `_promote` 가 재시도 행을 PREPARED 로 올린다 | `record` 도 같이 올린다. `to_attempt` 는 읽지 않는다(회수는 모델 입력이 필요 없다) |
| `src/heymoa/application/dto/live/dispatch.py` | `PreparedAttempt` | `record: dict[str, JsonValue] | None = None` 필드(`CycleRecord` 를 JSON 으로 덤프한 것). 기본값이 있어 기존 생성자 호출은 그대로 |
| `src/heymoa/application/services/live_dispatch/attempt.py` | `PendingAttempt.as_prepared(payload)` | `record` 인자를 받아 넘긴다 |
| `src/heymoa/application/dto/live/model_input.py` | `ModelInput` | `over_budget: int = 0` 필드 |
| `src/heymoa/application/services/live/retrieval.py` | `_select_within_budget` 이 예산 초과를 `continue` 로 건너뛴다 | 건너뛴 수를 세어 `ModelInput.over_budget` 에 싣는다. 선별 결과는 같다 |
| `src/heymoa/application/dto/live/change.py` | application `Dropped(output_ordinal, reason, raw)` | `target_slot: int | None = None` 필드 |
| `src/heymoa/application/services/live/derive_changes.py` | `Dropped(` 네 곳이 `item.ordinal, reason, item.raw` | `item.value.existing` 을 `target_slot` 으로 넘긴다 |
| `src/heymoa/infrastructure/agent/live/model_io/output.py` | 파서 `Dropped(lane, index, raw, target, answers)` | `lane`·`index` 삭제. docstring 의 「updates drop 은 후보에 표시」 근거를 이 기록으로 바꿔 적는다 |
| `src/heymoa/infrastructure/agent/live/resolve.py` | `_read_outputs` 가 파서 `Dropped` 를 `raw` 만 남겨 application `Dropped` 로 바꾼다 | `item.target` 을 `target_slot` 으로 넘긴다 |
| `src/heymoa/application/dto/live/cycle_record.py` | (신규) | `CycleRecord`·`CycleRecordFailure` 와 그 부분들(pydantic). 위 키 표의 정본 |
| `src/heymoa/application/services/live/cycle_record.py` | (신규) | `ClassificationResult` → `CycleRecord` 순수 함수 하나와, 예외 → `CycleRecordFailure` 하나 |
| `src/heymoa/application/services/live_dispatch/execution.py` | `_run_cycle` 이 classify → `_write_request` → `_save_prepared` 순 | classify 와 `_write_request` 사이에서 기록을 조립한다. **`_write_request` 의 try 밖이다** — 그 except 는 lane 을 `BLOCKED_CONTRACT` 로 막는다. 실패 유형은 `_CycleOutcome` 에 실린다 |
| `src/heymoa/application/services/live_dispatch/reports.py` | `DispatchNoteReport`·`_CycleOutcome` 에 `unit_record_failure` 가 있다 | 같은 모양으로 `cycle_record_failure`·`cycle_record_error_type`(조립 실패 유형) 하나 |
| `src/heymoa/infrastructure/observability/live_dispatch.py` | dispatch 로그 한 줄 | `cycle_record_error_type` 필드 하나 |
| `scripts/live_cycles.py` | (신규) | note id 를 받아 주기별 JSONL 과 지목 비율을 찍는다. `DATABASE_URL` 로 우리 DB 에 붙는다. `verify_live_context.py` 와 같은 자리, 같은 실행 방식 |
| `tests/integration/test_live_context_persistence.py` | 원장 INSERT·승격·CHECK 테스트 | `record` 가 INSERT·승격에 실리는 것, NULL 로도 INSERT 되는 것 |
| `tests/unit/application/live/test_retrieval.py` | 선별 테스트 | `over_budget` 카운트 |
| `tests/unit/application/live/test_derive_changes.py` · `tests/unit/infrastructure/agent/live/test_output.py` · `test_resolve.py` | drop 테스트 | `target_slot` 이 살아 남는 것, 파서 `Dropped` 의 새 모양 |
| `tests/unit/application/live/test_cycle_record.py` | (신규) | 키 표 그대로의 JSON, 버전이 `1`, 쓴 것을 같은 스키마로 되읽음, 본문 문자열 없음, 조립 실패 시 버전과 `error` 만 |
| `tests/unit/application/live/dispatch/test_live_dispatch.py` · `test_reporting.py` · `tests/unit/infrastructure/observability/test_live_dispatch.py` | 실행·보고·로그 테스트 | 기록이 `PreparedAttempt` 에 실리는 것, 조립 실패가 주기를 막지 않고 보고에 남는 것 |
| `tests/unit/infrastructure/agent/live/test_golden.py` · `tests/fixtures/live_context/cases.yml` | 골든 24건 | **바뀌지 않아야 한다.** 바이트 동등이 회귀 판정이다 |
| `docs/design/erd.md` | 마이그레이션 표가 `0009` 까지 | `0013` 한 줄, `live_context_attempts` 에 컬럼 |
| `docs/design/live-lane.md` | 시도 원장 절 | 기록이 어느 단계에서 실리는지 한 줄 |

배치 판정. 기록 조립은 "요청 하나가 오면 무슨 순서로 일이 벌어지는가"가 아니라 판정 결과를 다른 모양으로 옮기는 변환이지만, 입력이 application DTO(`ClassificationResult`)이고 출력이 application 의 `JsonValue` 라 infrastructure 를 모른다. `derive_changes`·`interpretation` 과 같은 `services/live/` 에 둔다. jsonb 로 쓰는 것은 어댑터(`statements.py`)의 일이다.

## 순서

### 1. 원장에 `record` 컬럼과 그것을 싣는 자리

- 바꾸는 것: `0013` 마이그레이션, `rows.py`, `statements.py::attempt_values`, `repository.py::_promote`, `dto/live/dispatch.py::PreparedAttempt.record`(기본 `None`), `attempt.py::as_prepared` 의 인자. 아직 아무도 값을 채우지 않아 NULL 로 들어간다
- 검증: `TEST_POSTGRES_PORT=… uv run pytest tests/integration/test_live_context_persistence.py tests/integration/test_migrations.py -m "integration and not eval"` — `record` 를 준 INSERT 와 승격이 그대로 읽히는 것, 안 준 INSERT 가 NULL 인 것
- 되돌리기: 이 커밋만 revert 하면 원상복구. 마이그레이션은 컬럼 추가라 downgrade 도 데이터 손실이 관측값에 그친다

### 2. 예산으로 밀린 명제 수

- 바꾸는 것: `model_input.py::ModelInput.over_budget`, `retrieval.py::_select_within_budget` 이 건너뛴 수를 세어 돌려주고 `retrieve_proposals` 가 `replace` 에 싣는다. 선별 결과·순서는 바뀌지 않는다
- 검증: `uv run pytest tests/unit/application/live/test_retrieval.py tests/unit/infrastructure/agent/live/test_golden.py -m "not eval"` — 예산을 넘는 명제가 있는 케이스에서 수가 맞고, 골든이 그대로다
- 되돌리기: 이 커밋만 revert

### 3. 탈락 항목의 대상 슬롯

- 바꾸는 것: application `Dropped.target_slot`(기본 `None`), `derive_changes.py` 네 곳이 `item.value.existing` 을 넘김, 파서 `Dropped` 에서 `lane`·`index` 삭제, `resolve.py::_read_outputs` 가 `item.target` 을 넘김. 파서 `Dropped` 의 docstring 을 이 기록의 말로 고친다
- 검증: `uv run pytest tests/unit/application/live/test_derive_changes.py tests/unit/infrastructure/agent/live/test_output.py tests/unit/infrastructure/agent/live/test_resolve.py -m "not eval"` — 대상이 있는 update 가 버려지면 슬롯이 남고, `lane`·`index` 를 참조하는 코드가 없다(`grep -rn "\.lane\b\|\.index\b" src/heymoa/infrastructure/agent/live` 0건)
- 되돌리기: 이 커밋만 revert

### 4. 기록 조립 함수

- 바꾸는 것: `dto/live/cycle_record.py` 신규(문서 스키마)와 `services/live/cycle_record.py` 신규. `ClassificationResult` 를 받아 `CycleRecord` 를 만드는 함수와, 예외를 받아 `CycleRecordFailure` 를 만드는 함수. `target_slot` 은 `Change.target.id` 를 `ModelInput.proposals` 에서 찾아 1 부터 매긴다. 본문·내용 문자열은 어디에도 넣지 않는다
- 검증: `uv run pytest tests/unit/application/live/test_cycle_record.py -m "not eval"` — 키 집합이 표와 같다, 버전이 `1` 이다, 쓴 것을 같은 스키마로 되읽는다, 값 어디에도 본문 문자열이 없다, 실패 기록은 버전과 `error` 뿐이다
- 되돌리기: 이 커밋만 revert. 아직 부르는 곳이 없다

### 5. 주기에 연결하고 실패를 보고에 싣기

- 바꾸는 것: `execution.py::_run_cycle` 이 classify 뒤·`_write_request` 앞에서 4단계 함수를 자기 try 로 감싸 부르고, 결과를 `as_prepared` 에 넘긴다. 실패하면 `error` JSON 을 싣고 유형을 `_CycleOutcome.record_failure` 에 남긴다. `reports.py::DispatchNoteReport.record_error_type`, `observability/live_dispatch.py` 로그 필드. 테스트 더블은 `PreparedAttempt` 를 통째로 들어 따라온다
- 검증: `uv run pytest tests/unit/application/live/dispatch tests/unit/infrastructure/observability/test_live_dispatch.py -m "not eval"` — 정상 주기의 `PreparedAttempt.record` 가 채워진다, 조립 함수가 예외를 내는 주기도 `PREPARED` 로 INSERT 되고 보고에 유형이 남는다, `_write_request` 의 lane 차단이 발동하지 않는다
- 되돌리기: 이 커밋만 revert 하면 4단계 함수가 다시 고아가 되고 원장은 NULL 로 돌아간다

### 6. 읽는 스크립트와 실측

- 바꾸는 것: `scripts/live_cycles.py` 신규. `--note <TSID>` 로 시도 행을 `run_key` 순으로 읽어 주기마다 `{run_key, from_sequence, to_sequence, status, failure, record, created_proposals}`. `record` 는 `CycleRecord.model_validate` 로 되읽어 버전을 확인한다 한 줄, 마지막에 `{targeted, shown, ratio}` 한 줄. `created_proposals` 는 `transcript_units.run_key` 조인. `docs/design/erd.md`·`live-lane.md` 갱신
- 검증: `uv run pytest -m "pair and not eval" tests/e2e/pair/test_live_lane.py` 로 한 회의를 돌린 뒤 `DATABASE_URL=… uv run python scripts/live_cycles.py --note <id>` 가 주기를 찍고 비율을 낸다. 같은 DB 에서 `SELECT avg(pg_column_size(record)), max(pg_column_size(record)) FROM live_context_attempts WHERE record IS NOT NULL` 과 나열 질의의 `EXPLAIN` 을 PR 본문에 적는다. `heymoa-app:local` 이미지가 없으면 pair 는 큰 소리로 실패한다 — 그때는 이 단계를 통과로 적지 않는다
- 되돌리기: 스크립트와 문서만이라 이 커밋만 revert

## 마지막 관문

6단계까지 끝난 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번 통째로 돈다. `addopts` 가 `not eval` 을 붙이므로 `-m` 없이 돈다. PR 은 `pro-45/실시간-맥락-역할-경계-정리` 로 올리고, 병합 전에 pair 실시간 lane 4건이 초록인 것을 PR 본문에 남긴다.

## 안 하는 것

- 근거 원문 `said` 를 채우고 렌더하는 배관. `proposals[].said` 자리만 빈 배열로 둔다. 별도 이슈(미발행, spec "범위 밖")
- `ClassificationResult.analysis` 기록. spec 열린 질문의 기본안대로 넣지 않는다
- 축별 rank·점수. `retrieve_proposals` 안에서 버려지는 값이고 선별 회수율 개선 후속이 필요할 때 더한다
- 시도 원장의 `snapshot_key`·`payload_hash` 삭제. 다음 배포의 후속 마이그레이션(APP-522 자리)
- 나열 질의용 인덱스. ad hoc 질의에 EXPLAIN 없이 만드는 인덱스는 추측이다. 6단계의 EXPLAIN 이 seq scan 으로 부족하다고 나오면 그때 별도 커밋
- 보존·정리 장치. 실측 뒤 spec 의 되돌리는 조건으로만 남긴다
- HTTP 조회 면과 화면

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
- 보조 문서는 같은 이슈 폴더의 docs/ 아래에만 저장한다.
-->
