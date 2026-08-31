# apply 거절을 시도 종료로 내리고, 거절될 payload를 투영에서 막는 순서

- 이슈: [APP-506](https://linear.app/minswon/issue/APP-506)
- spec: docs `docs/app-506/rejected-invalid-lane:projects/PRO-33-회의-중-맥락-연결/spec/APP-506/spec.md` @ `fa0b259`
  — **spec PR [#33](https://github.com/team-minswon/docs/pull/33) 미머지.** 구현 완료 시점에 머지하고 브랜치를 지운다
- 프로젝트 브랜치: `proj-33` ← `dev` (레지스트리 패턴은 `pro-33/회의-중-맥락-연결`이지만 실존 브랜치가 `proj-33`이다)
- APP 브랜치: `fix/app-506/rejected-invalid-lane` ← `proj-33`
- 병합: APP → `proj-33`은 squash, `proj-33` → `dev`는 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. wire payload·`ApplyResponse` 모양 무변경. 복원하는 role 규칙은 server `ContextApplyValidator.kt`(validateDelta·validateEvidence·validateCreateLike)를 직접 읽고 1:1로 옮긴 것 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 통합 스택 DB에서 직접 확인 — `live_context_progress` lane 2건 `BLOCKED_CONTRACT/CONTEXT_APPLY_INVALID`, 거절 run `0REKRVE79QXVM`의 payload 원문(REFUTES 단독 CORRECT), server `context_classification_runs`의 422 원문 |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | `apply_result` 호출자는 `outcomes.apply` 하나. wire 모델 소비자는 `resolve.py`의 `_MODEL_DELTA` 하나이고 `_parse`에 `INVALID_EVIDENCE_ROLE` 매핑 분기가 이미 있다(현재 죽은 코드 — 이번에 되살아난다). 투영 소비자는 `resolve()` 하나. 기존 테스트는 `tests/unit/application/live/dispatch/`·`tests/unit/infrastructure/agent/live/test_wire.py`·`test_project.py` |
| 되돌리기 | 복구 비용은 얼마인가 | 커밋 셋이 각각 독립 revert 가능. ABANDONED의 watermark 전진만 못 되돌리며 spec이 수용을 기록했다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 열린 질문 없음. SUPPORTS 파생의 라벨 오염 위험 수용은 사용자가 확인했다 |

## 무엇을 건드리나

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/services/live_dispatch/outcomes.py` | `apply_result` 처리표에 `REJECTED_INVALID` 없음 → 표 밖 값이라 `BLOCKED_CONTRACT` | `REJECTED_INVALID → (ABANDONED, to_sequence)` 추가. 거절 사유가 transition 실패 사유로 실려 관측 로그에 남는다 |
| `src/heymoa/infrastructure/agent/live/reading/validation.py` · `transformation.py` | 연산별 role 검증 없음(의도적 제거) | 연산 → (허용 role, 필수 role) 표 하나와 `validate_roles` 함수 하나를 두고, 다른 drop 사유들이 이미 지나는 `resolve_delta` 경로에서 연산별로 부른다. 위반은 `INVALID_EVIDENCE_ROLE` drop이다 |
| `src/heymoa/infrastructure/agent/live/reading/resolve.py` | `_parse`가 validation 메시지 문자열로 `INVALID_EVIDENCE_ROLE`을 매핑(죽은 코드) | 검증이 wire 모델이 아니라 resolve 경로로 가므로 그 분기를 지운다 |
| `src/heymoa/infrastructure/agent/live/contract/project.py` | REFUTES 유무로 CORRECT/AMEND 파생, evidence는 그대로 옮김 | CORRECT 파생 시 SUPPORTS가 없으면 첫 REFUTES와 같은 줄에 SUPPORTS를 추가. evidence가 이미 3건이면 추가하지 않는다(wire 검증이 drop) |
| `tests/unit/application/live/dispatch/` · `tests/unit/infrastructure/agent/live/test_wire.py` · `test_project.py` | 위 경로의 기존 테스트 | 단계별 실패 경로 테스트 추가 |

## 순서

### 1. `REJECTED_INVALID`를 거절된 시도로 종료

- 바꾸는 것: `outcomes.py`의 `apply_result` 처리표 한 줄과 거절 사유 전달. 422 뒤 lane이 살아 다음 배치로 넘어가고, 로그에 `CONTEXT_APPLY_INVALID`가 남는다
- 검증: `uv run pytest tests/unit/application/live/dispatch`
- 되돌리기: 이 커밋만 revert하면 원상복구된다

### 2. 연산별 evidence role 불변식 복원

- 바꾸는 것: `validation.py`의 표와 `validate_roles`, `transformation.py`의 호출, `resolve.py`의 죽은 매핑 제거. 값은 server `ContextApplyValidator`와 1:1 — CREATE·REAFFIRM·RESOLVE 결과는 허용·필수 {SUPPORTS}, CORRECT는 허용·필수 {SUPPORTS, REFUTES}, RETRACT는 허용·필수 {RETRACTS}, AMEND는 허용 {SUPPORTS, CONDITIONS}에 필수 없음. `REFERENCES`는 모델이 낼 수 없어 표에 없다
- wire 모델은 안 건드린다. 스키마 모양이 아니라 항목 유효성이라 다른 drop 사유들과 같은 자리에 둔다
- 검증: `uv run pytest tests/unit/infrastructure/agent/live/test_resolve.py` — 위반 항목이 `INVALID_EVIDENCE_ROLE` drop으로 나가고 나머지 delta는 남는지까지
- 되돌리기: 이 커밋만 revert하면 원상복구된다. 1이 있으므로 revert해도 lane은 안 죽는다(422가 ABANDONED로 끝난다)

### 3. CORRECT의 SUPPORTS 파생

- 바꾸는 것: `project.py`의 `_update` 경로. REPLACE+REFUTES에 SUPPORTS가 없으면 같은 줄 SUPPORTS를 파생해, 2에서 drop되던 정정이 살아난다
- 검증: `uv run pytest tests/unit/infrastructure/agent/live/test_project.py tests/unit/infrastructure/agent/live/test_resolve.py`
- 되돌리기: 이 커밋만 revert하면 해당 정정이 다시 drop으로 돌아간다. 데이터 파손 없음

각 단계가 독립적으로 검증 가능하고, 순서는 손실 축소 순이다 — 1이 lane을 살리고, 2가 payload를 살리고, 3이 항목을 살린다.

## 마지막 관문

PR을 올리기 전에 검증 전문을 한 번 통째로 돌린다.

`uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

`heymoa-app:local` 이미지가 있으면 `uv run pytest -m "pair and not eval"`로 server 검증과의 1:1 대조까지 확인한다. 이미지가 없으면 그 사실을 PR에 적는다.

## 안 하는 것

- server 거절 상세 관측성 — APP-507
- shortlist 3축 전환 — APP-514
- server `ContextApplyValidator` 규칙 변경 — server 소유
- 막힌 lane 2건의 자동 복구 — `resume_lane` 수동 경로가 있고, 끝난 테스트 회의다

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
-->
