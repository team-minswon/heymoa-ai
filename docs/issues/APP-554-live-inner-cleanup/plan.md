# 실시간 lane 안쪽 정리 — 구현 순서

- 이슈: [APP-554](https://linear.app/minswon/issue/APP-554)
- spec: docs `docs/app-554/live-inner-cleanup:projects/PRO-45-실시간-맥락-역할-경계-정리/spec/APP-554/spec.md` @ `fd53d1d`
- 프로젝트 브랜치: `pro-45/실시간-맥락-역할-경계-정리` ← `dev`
- APP 브랜치: `feat/app-554/live-inner-cleanup` ← `pro-45/실시간-맥락-역할-경계-정리`
- 병합: APP → `pro-45/…` 는 squash(PR #, codex 리뷰 관문 통과 뒤), PRO → `dev` 는 rebase(프로젝트의 나머지 이슈 540·539 가 끝난 뒤 최종 분석·통합 테스트를 거쳐)
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. wire 는 `infrastructure/server/schemas/` 와 `apply_request.build_apply_request` 가 그대로이고 인용은 지금도 `segmentId`·`role` 로 나간다. 서버가 REFERENCES 를 `toSequence` 이하 어디든 받는 것은 heymoa-server `pro-45` 의 `ApplyTranscriptAnalysisRunHandler` 인용 범위 분기에서 확인했다. docs 미러(`origin/main @ 3446d87`)의 `citations` 상한과 우리 `MAX_CITATIONS` 가 같다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 은 숫자를 옮겨 적지 않고 심볼을 가리킨다. 골든 22건은 `cases.yml` 을 열어 셌다 — 앞 맥락이 자리 채움("이전 합성 발화")이 아닌 케이스는 넷(`omitted_subject`·`added_condition`·`explicit_reaffirmation`·`rationale_without_durable_object`)이고 그중 변경이 있는 것은 셋이다. 앞 맥락 줄 상한은 `infrastructure/policies/live.yml` 의 `max_context_segments` 가 이미 정한다(`_window_utterances` 가 `before_sequence` 에서 담는 최대 개수가 그것이다) |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 옛 심볼(`ClassificationSnapshot`·`CandidateHead`·`SnapshotSegment`)을 쓰는 src 16 파일과 tests·scripts 38 파일을 grep 으로 셌다(아래 표). 마이그레이션은 없다 — 시도 원장의 `snapshot_key`·`payload_hash` 칸은 안 쓰되 남긴다(nullable 이라 안 써도 INSERT 가 막히지 않는다, `persistence/live/rows.py`). 테스트 더블은 `tests/doubles/live_context.py`·`ports.py`·`live_progress/validation.py` |
| 되돌리기 | 복구 비용은 얼마인가 | 코드 revert 로 끝난다. 원장 칸·계약이 안 바뀌고, 프롬프트 판은 SHA 라 되돌리면 캐시 키가 돌아온다. 그 사이 원장에 들어간 REFERENCES 인용은 서버가 정상으로 받은 값이라 지울 것이 아니다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 넷 다 났다. ① adjudicated set 의 주석 계약(`tests/evaluation/live_context/_case_contract/`)에 앞 맥락 줄이 없다 → references 정확도는 이번에 못 재고 비율만 남긴다. ② 앞 맥락이 근거인 골든 케이스는 셋이고 references 를 검증할 케이스 둘을 더한다(4단계). ③ `said` 배관은 APP-540 이 받는 것으로 두고 "안 하는 것" 에 적는다 — 사용자 결정은 착수 댓글에서 확인한다. ④ 앞 맥락 줄 상한은 새 상수 없이 `max_context_segments` 를 쓴다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `application/dto/live_context.py` | `SnapshotSegment`·`CandidateHead`·`ClassificationSnapshot`·`ClassificationResult` | `ClassificationResult` 만 남기고 `application/dto/live/result.py` 로 옮긴다. 파일은 사라진다 |
| `application/dto/live/snapshot.py` | (신규) | `LiveSnapshot` — 회의 상태(`note_id`·`meeting_ended`·`max_sequence`·`boundary_sequence`·배치 범위)와 `window: tuple[Utterance]`·`batch: tuple[Utterance]`·`proposals: tuple[Proposal]`. 우리 말만. 불변식(배치 범위가 스냅샷 범위 안, sequence 연속·오름차순, 회의 끝났으면 경계 있음)은 `__post_init__` 이 든다 |
| `application/dto/live/utterance.py` | `Utterance(segment_id, sequence, text, speaker)` | `started_at_ms` 를 더한다. 배치 기록이 시각을 쓴다(`execution.py` 의 `start_ms`) |
| `application/dto/snapshot_validation.py` | 옛 모양의 불변식(`snapshot_key` 형식, ordinal 연속 등) | 삭제. 남는 불변식은 `LiveSnapshot` 으로 |
| `application/services/live_dispatch/validation.py` | `validate_snapshot(pending, snapshot, expected)` | 필드 이름만 새 DTO 로. 판정은 그대로 |
| `application/interfaces/live/runs.py` | `load_snapshot → ClassificationSnapshot`, `recover_run(expected_payload_hash)` | `load_snapshot → LiveSnapshot`, `recover_run(note_id, *, run_key)` |
| `application/interfaces/live/classifier.py`·`payloads.py` | `ClassificationSnapshot` 을 받음 | `LiveSnapshot` |
| `application/interfaces/transcript_units.py` | `BatchUnit.segments: tuple[SnapshotSegment]` | `tuple[Utterance]` |
| `application/dto/live/dispatch.py` | `PreparedApply(payload, payload_hash)`, `PreparedAttempt.snapshot_key·payload_hash` | `PreparedApply(payload)`. `PreparedAttempt` 는 두 필드를 지우고 `require_*` 판정에서 뺀다 |
| `application/services/live_dispatch/attempt.py`·`execution.py` | `snapshot.snapshot_key`·`prepared.payload_hash` 를 원장 행으로 | 두 값을 안 쓴다. `execution.py` 는 `snapshot.batch` 를 `Utterance` 로 기록 |
| `infrastructure/persistence/live/transitions.py`·`reconciliation/attempts.py` | 원장 행 ↔ attempt 변환에 `snapshot_key`·`payload_hash` | 읽지도 쓰지도 않는다. 칸은 남긴다(`deploy/README.md` 되돌린 앱과의 호환) |
| `infrastructure/server/live_mapping.py` | `to_snapshot` 이 자리 채움 값으로 `ClassificationSnapshot` 을 만듦 | `to_snapshot → LiveSnapshot`. `to_utterance`·`to_proposal` 만 쓴다. `_to_candidate_head` 삭제 |
| `infrastructure/server/live_client.py` | `recover_run(expected_payload_hash)` | 인자 삭제 |
| `infrastructure/server/apply_request.py` | `write` 가 sha256 을 계산해 `PreparedApply` 에 넣음 | 해시 계산 삭제. `snapshot.from_sequence·to_sequence` 는 새 DTO 의 배치 범위에서 |
| `infrastructure/agent/live/inputs/context.py` | `build_model_input(snapshot, …)` 이 `SnapshotSegment` 를 `Utterance` 로, `snapshot_proposals` 가 `CandidateHead` 를 `Proposal` 로 | 변환이 사라진다. `LiveSnapshot.window/batch/proposals` 를 그대로 `ModelInput` 에 넣고, 앞 맥락 예산(`max_window_tokens`)만 여기서 자른다 |
| `infrastructure/agent/live/state.py`·`classifier.py` | `LiveContextState.snapshot: ClassificationSnapshot` | `LiveSnapshot` |
| `application/dto/live/model_input.py` | `utterance_at(line)` 이 배치만 | `window_at(line)` 을 더한다. 앞 맥락 번호 공간 |
| `infrastructure/agent/live/inputs/render.py` | `WINDOW` 를 번호 없는 문자열 목록으로 | `WINDOW` 도 `[{"line": n, "text"}]`. 키 이름은 프롬프트가 부르므로 그대로 |
| `infrastructure/agent/live/model_io/output.py` | `Create`·`Update` 에 `evidence` 만. `_schema(max_batch_lines, max_slots, max_items)` | `references: list[Reference]`(앞 맥락 번호만)를 둘에 더한다. 스키마 인자에 앞 맥락 줄 상한(`max_context_segments`)이 하나 는다. `references` 의 `maxItems` 는 `MAX_CITATIONS` 를 문법에 넣는다 |
| `application/dto/live/proposal_output.py` | `ProposalOutput.citations: tuple[CitedLine]` | `references: tuple[int, ...]` 를 더한다 |
| `infrastructure/agent/live/resolve.py` | `_from_create`·`_from_update` 가 `evidence` 만 옮김 | `references` 도 옮긴다 |
| `application/services/live/interpretation.py` | `cite_lines(model_input, lines)` | `cite_references(model_input, numbers)` 를 더한다. 앞 맥락 번호 → `Citation(utterance, REFERENCES)`. 없는 번호는 `UNKNOWN_LINE` |
| `application/services/live/derive_changes.py` | `_with_supports` 로 CORRECT 의 SUPPORTS 를 지어냄. `_check_citations` 가 1..3 검사 | `_with_supports` 삭제. 인용 = evidence + references, 합계가 `MAX_CITATIONS` 를 넘으면 references 를 뒤에서부터 자르고 잘린 수를 `Derivation.trimmed_references` 에 남긴다 |
| `domain/value_objects/change.py` | `_CITATION_ROLES`·`MAX_CITATIONS` | 바뀌지 않는다. 표가 APP-547 spec 과 같은지 테스트로 고정 |
| `infrastructure/observability/live_dispatch.py` | dispatch 결과 로그 | `trimmed_references` 를 로그 키로 |
| `infrastructure/policies/prompts.yml` `live/context` | 앞 맥락은 번호 없음, 근거는 배치만 | spec "프롬프트 개선" 의 다섯 자리만 |
| `tests/fixtures/live_context/cases.yml` | 옛 스냅샷 모양(`snapshotKey`·`candidates[].ordinal`·`lineMap`) | 새 모양(`window`·`batch`·`proposals`). 1단계에서 기대값 동일, 4단계에서 셋의 기대값에 REFERENCES 추가와 케이스 둘 신설 |
| `tests/fixtures/live_context/payload_hash_v1.yml` | 해시 회귀 fixture | 삭제 |
| `tests/evaluation/live_context/_case_contract/{snapshot,models,validation}.py`·`_quality/conversion.py`·`public_smoke.py` | 옛 모양으로 케이스를 세움 | 새 DTO 로. `validation.py` 의 `LineSource` 는 references 판정에 그대로 쓴다 |
| `tests/doubles/live_context.py`·`ports.py`·`live_progress/validation.py` | 옛 모양의 대역과 fixture 검사 | 새 DTO. `payload`·`snapshot_key`·`payload_hash` 셋을 보던 `require_payload` 는 `payload` 만 본다 |
| `tests/replay/{cli,ledger,session}.py`·`scripts/verify_live_context.py` | 옛 모양으로 스냅샷을 조립 | 새 DTO |
| `tests/evaluation/live_context/quality.py` | 지원 단위 회수율·위반 수 | references 비율(변경당 개수 분포, 있는 변경의 비율)과 잘린 수를 더한다 |
| `docs/design/live-lane.md` | "아직 어긋난 자리" 에 `ClassificationSnapshot` 잔존 | 그 절을 지우고 앞 맥락 인용 흐름을 표에 더한다 |

배치 판정 둘. `LiveSnapshot` 은 경계를 넘는 우리 말이라 `application/dto/live/` 다(하네스 `writing-code.md` 기준선 1). 인용 합계를 자르는 규칙은 "정책" 이라 `derive_changes`(application) 이고, `REFERENCES` 가 배치 밖에만 붙는 것은 문법(infrastructure `output.py`)이 막는다.

## 순서

```mermaid
flowchart LR
    S1["1. 스냅샷 DTO 교체<br/>골든 동등"] --> S2["2. 해시·키 제거"]
    S1 --> S3["3. 인용 규칙 정리"]
    S2 --> S4["4. 앞 맥락 번호 공간<br/>골든 의도 변경"]
    S3 --> S4
    S4 --> S5["5. 프롬프트 다섯 자리"]
    S5 --> S6["6. eval 지표와 기준선"]
    S6 --> S7["7. 문서·아티팩트"]
```

### 1. 스냅샷 DTO 교체 — `LiveSnapshot`·`Utterance`·`Proposal` 로

- 바꾸는 것: 위 표의 DTO·port·매핑·검증·dispatch·graph state·테스트 더블·eval 로더·replay·스크립트·`cases.yml` 입력 절. 옛 세 심볼과 `live_context.py`·`snapshot_validation.py` 가 사라진다. `ClassificationResult` 는 `dto/live/result.py` 로.
- 검증: `uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -m "not eval and not integration and not e2e" -q` 그리고 `grep -rnE "ClassificationSnapshot|CandidateHead|SnapshotSegment|snapshot_key|ordinal|last_evidence_sequence|ai_semantic_revision_count" src tests scripts --include=*.py --include=*.yml` 이 0 건. 골든 22 건의 기대값(`expected` 절)은 이 커밋에서 한 줄도 바뀌지 않는다 — `git diff` 로 `cases.yml` 의 변경이 입력 절에만 있음을 본다.
- 되돌리기: 이 커밋만 revert 하면 원상복구. 데이터 없음.

가장 큰 커밋이다. 이름 바꾸기가 대부분이라 한 커밋이 맞고, 쪼개면 중간 상태가 mypy 를 못 넘는다.

### 2. 해시·스냅샷 키 제거

- 바꾸는 것: `PreparedApply`·`PreparedAttempt`·`LiveRuns.recover_run`·`HttpLiveClient.recover_run`·`JsonApplyRequestWriter.write`·`attempt.as_prepared`·`transitions.py`·`reconciliation/attempts.py`·`OutcomeWriter` 의 해시 인자. `payload_hash_v1.yml` 삭제. 원장 칸은 남기되 **0008 의 CHECK 는 풀어야 한다** — `ck_live_attempt_payload_trio`·`ck_live_attempt_payload_by_status` 가 payload 가 있으면 `snapshot_key`·`payload_hash` 도 있어야 한다고 묶어 두어서, 안 풀면 새 앱의 PREPARED INSERT 가 막힌다. 마이그레이션 0012 가 payload 만 보는 검사로 바꾼다.
- 검증: `uv run pytest -m "not eval" -q tests/unit/infrastructure/server tests/unit/application/live/dispatch tests/integration/live_context_reconciliation tests/integration/test_live_context_persistence.py`(통합은 `TEST_POSTGRES_PORT` 로 빈 포트). `grep -rn "payload_hash\|expected_payload_hash" src` 는 `persistence/live/rows.py` 의 칸 정의 한 곳만 남는다.
- 되돌리기: revert. 원장에 `NULL` 로 남은 칸은 되돌린 앱이 읽어도 값이 없을 뿐이고, 그 앱도 회수 때 해시를 대조하지 않는다(APP-545 에서 이미 대조를 지웠다).

### 3. 인용 규칙 정리 — CORRECT 파생 제거, 표 고정, 하한 유지

- 바꾸는 것: `derive_changes._with_supports` 삭제. `tests/unit/domain/test_change.py`(신규 또는 기존)에 `_CITATION_ROLES` 가 APP-547 spec "AI 가 지키는 것" 표와 같은지 한 테스트. `test_derive_changes.py` 에 "REFUTES 만 낸 CORRECT 는 `INVALID_EVIDENCE_ROLE`" 과 "REFUTES+SUPPORTS 를 같은 줄에 낸 CORRECT 는 그대로 실린다".
- 검증: `uv run pytest -m "not eval" -q tests/unit/application/live tests/unit/domain tests/unit/infrastructure/agent/live/test_golden.py`. 골든 중 CORRECT 케이스(`omitted_subject`·`numeric_correction`)의 모델 출력이 REFUTES+SUPPORTS 를 이미 내는지 이 단계에서 확인한다 — 파생이 메우던 케이스면 출력을 고치고 그 사실을 케이스 설명에 적는다.
- 되돌리기: revert.

### 4. 앞 맥락 번호 공간 — 문법·렌더·해석·파생

- 바꾸는 것: `ModelInput.window_at`, `render.py` 의 `WINDOW` 번호, `output.py` 의 `Reference`·`references`·스키마 인자, `proposal_output.py`·`resolve.py` 의 통과, `interpretation.cite_references`, `derive_changes` 의 합계 자르기와 `Derivation.trimmed_references`, `live_dispatch` 관측 키. `cases.yml`: `omitted_subject`·`added_condition`·`explicit_reaffirmation` 의 모델 출력에 `references` 를 넣고 기대 인용에 `REFERENCES` 를 더한다. 케이스 둘 신설 — `window_reference_is_references_only`(앞 맥락 번호는 REFERENCES 로 실리고 evidence 는 배치만), `references_trimmed_over_cap`(evidence 3 + references 1 → references 가 잘리고 명제는 남는다). `test_resolve.py`·`test_derive_changes.py` 에 같은 판정. `INVALID_LINE_SOURCE` 가 골든·단위 전체에서 0 인 것을 한 테스트가 단언.
- 검증: `uv run pytest -m "not eval" -q tests/unit/infrastructure/agent/live tests/unit/application/live tests/unit/infrastructure/server/test_apply_request.py`. 스키마가 cycle 마다 같은지는 `build_output_schema` 를 정책 상수로 두 번 불러 같은 객체가 나오는 기존 테스트가 지킨다.
- 되돌리기: revert. 프롬프트는 아직 안 바뀌어 모델 행동은 그대로다.

### 5. 프롬프트 다섯 자리

- 바꾸는 것: `prompts.yml` `live/context` 의 spec "프롬프트 개선" 다섯 자리. 다른 문장은 건드리지 않는다. `references.line` 의 `description` 한 줄.
- 검증: `uv run pytest -m "not eval" -q tests/unit/infrastructure/agent/live tests/unit/infrastructure/config`(프롬프트 로더·버전). 골든은 모델을 안 부르므로 안 움직인다. 실제 모델 확인은 6단계.
- 되돌리기: revert. 프롬프트 판(SHA)이 돌아오면 캐시 키도 돌아온다.

### 6. eval 지표와 기준선

- 바꾸는 것: `tests/evaluation/live_context/quality.py` 에 references 비율·잘린 수. public smoke 를 5단계 전 프롬프트(4단계 커밋)와 5단계 프롬프트로 각각 한 번 돌려 두 숫자를 `docs/issues/APP-554-live-inner-cleanup/docs/eval.md` 에 나란히 남긴다. 기존 게이트(지원 단위 회수율·위반 수)가 나빠지지 않아야 한다.
- 검증: `LLM_API_KEY=… uv run pytest -o addopts=--strict-markers tests/evaluation/live_context -q -s`. **과금된다.** 돌리기 전에 사용자 확인.
- 되돌리기: 코드는 지표 추가뿐이라 revert. 기준선 문서는 남긴다.

### 7. 문서·아티팩트

- 바꾸는 것: `docs/design/live-lane.md` 갱신, `docs/issues/APP-554-live-inner-cleanup/{review.md,artifact.html}`(landing-a-pr).
- 검증: `docs/README.md` 색인에 새 문서가 걸리면 한 줄.
- 되돌리기: 문서.

## 마지막 관문

7단계 뒤 한 번 통째로: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`. `pytest` 는 `addopts` 로 eval 을 빼므로 과금되지 않는다. 그다음 pair — `heymoa-app:local` 을 heymoa-server `pro-45` 의 APP-547 병합 이후 커밋으로 빌드하고 `uv run pytest -m "pair and not eval" tests/e2e/pair/test_live_lane.py`. pair 의 fake 모델 출력이 `references` 를 내게 fixture 를 하나 늘려 앞 맥락 인용이 서버에 받아들여지는 것을 본다. PR 을 쓰는 레포라 codex 리뷰가 그 뒤 관문이고, 변경이 여러 파일·구조라 부른다.

## 안 하는 것

- 근거 원문 `said` 채우기와 렌더. 배관이 없다(`retrieval.retrieve_proposals` 가 빈 튜플, `render_model_input` 이 안 보냄). APP-540 이 선별 자리를 만지므로 그쪽에 붙이는 것을 기본으로 두고, 착수 댓글에서 확인한다.
- 앞 맥락 발화에 REFERENCES 외 role. 서버 이슈가 필요하며 6단계 숫자 뒤.
- 프롬프트 축소와 durable 판정 주석. spec "검토한 다른 안".
- 시도 원장 칸 삭제. 다음 배포, APP-522 자리.
- `max_window_tokens` 값 변경. 6단계 숫자 뒤.

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
- 이 파일은 작업 레포의 docs/issues/APP-nnn-<slug>/plan.md 에 저장한다.
- 보조 문서는 같은 이슈 폴더의 docs/ 아래에만 저장한다.
-->
