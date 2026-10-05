# 승인된 외부 쓰기의 취소 보호와 실행 여부 불명 표기 — 구현 순서

- 이슈: [APP-878](https://linear.app/minswon/issue/APP-878)
- spec: docs `docs/app-878/approved-write-cancel-shield:projects/_미분류/APP-878/spec.md` @ `8cd35a9`
- 프로젝트 브랜치: 없음(미분류 이슈)
- APP 브랜치: `fix/app-878/approved-write-cancel-shield` ← `dev`
- 병합: APP → `dev` squash(PR). 이번 작업은 PR 을 열기까지이고 병합·종료·배포는 사람이 한다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | `contracts/agent-chat-flow.md` 의 취소 경계 행과 `asyncapi-server-ai.yml` 은 「도구 실행 중간에는 안 끊긴다」고 적었고 코드는 반대다. 이 설계는 쓰기에 한해 그 문장에 가깝게 코드를 맞춘다. 프레임·취소 키·종료 코드는 안 바뀐다. 문서 수정은 하지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 취소가 도구 안에 들어가는 것은 로컬 시험으로 재현했다(`done` 없이 `start` 만 남음). 보호 시간 값은 측정이 아니라 종료 예산의 여유(`stopTimeout 120` − drain 95 − settle 5 − 닫기 10 = 10초) 안에서 정한 것이고 spec 열린 질문에 남아 있다. `pair.yml` 의 `tools.http_timeout_seconds`(15)가 보호 시간보다 길다는 것도 확인했다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `execute_isolated` 호출자는 provider·직결·탐색 셋이고 보호는 provider 쓰기 한 곳에만 건다(직결·탐색 도구에는 쓰기가 없음을 `catalog.is_write` 로 확인). `fold_history` 호출자는 `orchestrator/model.py` 하나다. `TurnRunService` 는 `main.py` 와 시험 더블(`tests/doubles`)에서 만든다. 새 인자는 기본값이 있어 더블을 안 고친다. Linear `replay_key` 호출자는 `tools/linear/issues.py` 하나다. 마이그레이션·checkpoint 형식 변경은 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드만 바뀌고 저장 형식이 안 바뀐다. 단계별 커밋 revert 로 원상복구된다. 키 변경(단계 4)은 한 줄 revert |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 질문 둘(보호 시간 실측, 결과 커밋 지연)은 이 이슈에서 답하지 않기로 spec 에 적혀 있다. 사용자에게 물을 수 없는 실행이라 보수적 값으로 정하고 결정 이유를 spec 에 남겼다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/policies/runtime.py` | `ChatDrainPolicy` 등 런타임 정책 | `WRITE_PROTECT_SECONDS` 상수 추가(코드가 소유, `__all__` 포함) |
| `src/heymoa/infrastructure/agent/chatbot/providers/nodes/tools.py` | 승인된 쓰기를 `execute_isolated` 로 바로 `await` | 쓰기만 태스크로 띄워 `shield` 하고, 바깥 취소 때 `WRITE_PROTECT_SECONDS` 까지 기다린 뒤 취소를 올린다. 보호 대기·초과를 로그로 남긴다 |
| `src/heymoa/application/services/chat/turn_run_service.py` | `_cut_late` 가 컷 뒤 `drain_settle_seconds` 만 기다림 | 컷 뒤 대기를 `drain_settle_seconds + write_protect_seconds` 로 늘린다. 새 생성자 인자 `write_protect_seconds`(기본 `WRITE_PROTECT_SECONDS`)로 시험이 짧은 값을 넣는다 |
| `src/heymoa/infrastructure/agent/chatbot/context/history.py` | 빈 답 전부 `ABORTED` | 빈 답이 `handoff_*` 호출이면 `UNKNOWN_RESULT` 를 채운다. 이름 판정은 `branches/handoff/tool.py` 의 `is_handoff` 를 쓴다(이 파일이 이름 규약의 임자). import 방향은 lint-imports 로 확인한다 |
| `src/heymoa/infrastructure/tools/linear/issues.py` | `replay_key=str(runtime.tool_call_id)` | 채팅 id 와 생성 인자 해시로 만든 키(작은 함수 하나) |
| `tests/unit/infrastructure/agent/chatbot/test_approval_gate.py` | 실행 노드 시험 | 취소 보호 시험 추가(느린 쓰기 도구 대역) |
| `tests/unit/infrastructure/agent/chatbot/test_history.py` | 빈 답 채우기 시험 | 핸드오프 호출의 불명 문구 시험 |
| `tests/unit/infrastructure/tools/linear/test_issues.py` | Linear 도구 시험 | 키가 호출 id 와 무관하고 채팅·내용에 따라 달라지는 시험 |
| `tests/unit/application/chatbot/test_turn_runs.py` | 드레인 시험 | 컷 뒤 대기가 settle + 보호 시간인 시험 |
| `tests/unit/infrastructure/policies/test_manifest.py` | 종료 예산 합 시험 | 합에 `WRITE_PROTECT_SECONDS` 를 더한다 |

배치가 애매했던 곳: `UNKNOWN_RESULT` 문구는 `ABORTED` 와 같은 `history.py` 에 둔다(채움이 한 함수에 있어서). 보호 상수는 `TurnRunService`(application)와 도구 노드(infrastructure)가 함께 읽어야 하므로 application 정책 모듈에 둔다. infrastructure 가 application 을 import 하는 것은 허용된 방향이다.

## 순서

### 1. 종료 예산에 쓰기 보호 시간 반영

- 바꾸는 것: `runtime.py` 의 `WRITE_PROTECT_SECONDS`, `TurnRunService` 의 `write_protect_seconds` 와 `_cut_late` 대기, `test_manifest` 의 합 식
- 검증: `uv run pytest tests/unit/application/chatbot/test_turn_runs.py tests/unit/infrastructure/policies/test_manifest.py`, `uv run mypy`
- 되돌리기: 이 커밋만 revert. 보호 노드가 아직 없어 동작 변화는 컷 뒤 대기가 길어지는 것뿐이다

### 2. 승인된 쓰기의 취소 보호

- 바꾸는 것: `nodes/tools.py` 의 쓰기 실행, `test_approval_gate.py` 의 시험(보호 시간 안에 끝나는 쓰기는 완료, 초과하면 취소가 올라옴, 읽기는 즉시 취소, 취소가 결국 올라옴)
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_approval_gate.py tests/unit/infrastructure/agent/chatbot/test_tool_stage.py`, `uv run mypy`
- 되돌리기: 이 커밋만 revert 하면 보호가 사라지고 이전 동작이다

### 3. 이력의 실행 여부 불명 표기

- 바꾸는 것: `history.py` 의 `UNKNOWN_RESULT` 와 `_missing_answers` 분기, `test_history.py`
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_history.py`, `uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 이 커밋만 revert. 모델 입력 문구만 바뀐다

### 4. Linear 생성 멱등 키를 내용 기준으로 변경

- 바꾸는 것: `tools/linear/issues.py` 의 `replay_key`, `test_issues.py`
- 검증: `uv run pytest tests/unit/infrastructure/tools/linear tests/unit/infrastructure/tools/test_write_guard.py`
- 되돌리기: 이 커밋만 revert(키가 다시 `tool_call_id`)

## 마지막 관문

`uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 네 단계가 끝난 뒤 한 번 통째로 돌린다. 이 레포의 CLAUDE.md 는 `ruff format --check` 도 검사에 넣으므로 같이 돌린다. 짝 검사(`pair`)는 이미지가 필요해 이 이슈의 수정이 계약 vocabulary 를 안 건드리므로 돌리지 않고, 그 사실을 PR 에 적는다.

## 안 하는 것

- 취소를 삼키고 결과를 커밋하거나 재취소하는 방식(spec 에서 버림).
- 화면 표시와 server 쪽 변경, 계약 문서 수정.
- GitHub 쓰기 멱등(provider 에 키가 없음).
- ai→server 하트비트·락 펜싱(APP-882), 중지 지표(APP-880), 분석 큐·종료 정리(APP-871·872·873).
