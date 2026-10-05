# 채팅 중지 생성 중단 시간과 실행 중 턴 수 관측 구현 순서

- 이슈: [APP-880](https://linear.app/minswon/issue/APP-880)
- spec: docs `docs/app-880/chat-stop-metrics:projects/_미분류/spec/APP-880/spec.md` @ `07c8c09`
- 프로젝트 브랜치: 없음 (프로젝트 미분류)
- APP 브랜치: `feat/app-880/chat-stop-metrics` ← `dev`
- 병합: APP → `dev` 는 PR 후 squash (`MOA_ISSUE_MERGE=squash`). 이 에이전트는 PR 까지만 열고 병합하지 않는다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 확인했고 어긋나지 않는다. wire 스키마·취소 키·`TurnStream` 은 안 바꾸고 지표 이름만 새로 만든다. 새 이름 `heymoa.chat.turn.*` 는 기존 `heymoa.*` 관측자(`loop_lag.py`, `live_dispatch.py`)와 겹치지 않는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 은 수치를 쓰지 않는다. 버킷은 값을 안 정하고 OTel 기본을 쓴다는 결정이고, 값이 쌓인 뒤 재검토가 열린 질문이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `TurnRunService` 의 생성처는 `main.py` 와 `tests/doubles/{assembly,app}.py`, `test_turn_runs.py`·`test_dependencies.py`·`test_routes.py` 다. `observer` 는 선택 인자라 기존 호출은 안 깨진다. `_relay`·`_relay_within_limit` 는 클래스 안에서만 불린다 |
| 되돌리기 | 복구 비용은 얼마인가 | 데이터 변경이 없다. 커밋 revert 로 끝난다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 열린 질문 둘은 운영 값·server 협의가 필요해 이번 범위 밖이다. 구현을 막지 않는다 |

코드와 대조해 확인한 것: 중지로 인한 취소는 `_watch` 가 `run.cancel()` 한 뒤 `_run` 의 `except CancelledError`
에서 삼켜지고(`watcher.done()` 분기), 그때 `aclosing` 이 소스를 닫아 락이 풀린 상태다. `_append` 의 거짓
반환은 `_relay` 에서 `return` 으로 끝난다. spec 과 어긋나지 않는다.

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/interfaces/turn_observer.py` | (신규) | `TurnObserver` ABC. `ended(reason)`, `stopped(lag_seconds)`, `watch_failed()`, `bind(running, capacity)` 와 `TurnEnd` 이유 집합 |
| `src/heymoa/infrastructure/observability/chat_turns.py` | (신규) | OTel 구현 `ChatTurnObserver`. 시작 때 카운터 0 등록, 게이지 콜백 |
| `src/heymoa/application/services/chat/turn_run_service.py` | 끝난 이유를 로그로만 남긴다 | 선택 인자 `observer`. `_watch` 가 본 시각을 돌려주고 `_relay*` 가 끝난 이유를 돌려주며 `_run` 이 보고한다. 감시 주기·취소 동작은 그대로 |
| `src/heymoa/main.py` | `TurnRunService` 조립 | `observer=ChatTurnObserver()` 를 넘긴다 |
| `tests/unit/infrastructure/observability/test_chat_turns.py` | (신규) | 관측자 단위 시험 (0 등록, 게이지, 히스토그램) |
| `tests/unit/application/chatbot/test_turn_runs.py` | 서비스 시험 | 중지·쓰기 거절·상한·드레인·동시 턴 시험 추가 |

`tools.py`·`approval.py`·`history.py`·분석 큐 코드는 건드리지 않는다.

## 순서

### 1. 관측 포트와 OTel 구현

- 바꾸는 것: `turn_observer.py`, `chat_turns.py` 와 `test_chat_turns.py`
- 검증: `uv run pytest tests/unit/infrastructure/observability/test_chat_turns.py && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 신규 파일뿐이라 revert 하면 원상복구된다

### 2. 서비스에서 보고

- 바꾸는 것: `turn_run_service.py` 에 `observer` 인자와 보고, `test_turn_runs.py` 시험 추가
- 검증: `uv run pytest tests/unit/application/chatbot -q`
- 되돌리기: 이 커밋만 revert 하면 된다. 기본값이 없음이라 기존 호출은 영향이 없다

### 3. 운영 조립

- 바꾸는 것: `main.py` 에서 관측자를 만들어 넘긴다
- 검증: `uv run pytest tests/unit/presentation -q`
- 되돌리기: 한 줄 revert

## 마지막 관문

`MOA_VERIFY` 전문을 구현이 끝난 뒤 한 번 통째로 돌린다. PR 을 쓰는 레포라 CI 가 같은 검사를 다시 돌린다.

## 안 하는 것

- 서버가 키를 쓴 시각부터 재는 확장 (spec 열린 질문, 별도 판단)
- 중지·감시 주기·락·하트비트(APP-882)·승인 쓰기 보호(APP-878) 변경
- 알람·대시보드·목표 값
