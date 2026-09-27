# 에이전트 채팅 턴 실패 경계 구현 순서

- 이슈: [APP-722](https://linear.app/minswon/issue/APP-722)
- spec: docs `docs/app-722/turn-failure-bounds:projects/_미분류/APP-722/spec.md` @ `c039a9c`
- 프로젝트 브랜치: 없음(미분류 이슈) ← `dev`
- APP 브랜치: `fix/app-722/turn-failure-bounds` ← `origin/dev`
- 병합: APP → `dev` squash. 이 작업에서는 PR 을 열지 않는다. 병합 여부는 사람이 정한다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 채팅 `error` 의 `code` 는 `asyncapi-web-server.yml` 에서 예시만 있는 자유 문자열이고, 새 코드 없이 `TIMEOUT`·`LLM_PROVIDER_ERROR` 만 낸다. 취소 키 읽기는 `asyncapi-server-ai.yml` 이 이미 정한 동작을 더 자주 할 뿐이다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 114.8초와 `github-twice` 2회는 D-29 문서의 장치 실측을 옮긴 것이다. 이 레포에서 다시 재지 않았다. 잘린 답이 COMPLETED 로 굳은 표본은 없다고 spec 에 적혀 있다 |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | `TurnRuns` 생성자는 컨테이너 한 곳과 시험. `ChatMessageService.__call__` 은 첫 턴과 재개 두 경로. `ModelRegistry.chat_model` 은 채팅 builder 두 자리와 분석·실시간 맥락 노드가 부르고, 시험 더블 `tests/doubles/assembly.py` 의 `_FixedRegistry` 가 시그니처를 재정의한다 — 인자를 같이 받는다 |
| 되돌리기 | 복구 비용은 얼마인가 | 저장 형식이 안 바뀐다. 셋 다 커밋 하나씩이라 따로 revert 된다. 진행 감시는 builder 의 켜는 인자 한 줄로 끈다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 열린 질문 없음 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/services/turn_runs.py` | 사건마다 `is_cancelled` 를 본다 | 턴마다 감시 태스크가 `CANCEL_WATCH_SECONDS` 간격으로 보고 턴 태스크를 취소한다 |
| `src/heymoa/application/services/chat_message.py` | 락 밖에서만 승인 id 대조 | 락 안에서 한 번 더 대조하고 다르면 사건 없이 끝난다 |
| `src/heymoa/infrastructure/llm/progress.py` | (신규) | 청크 감시 함수와 `ChatOpenAI` 하위 클래스 |
| `src/heymoa/infrastructure/llm/models.py` · `registry.py` | 늘 `ChatOpenAI` | `ClientOptions` 의 켜는 필드로 하위 클래스를 고른다. `chat_model` 이 인자를 받는다 |
| `src/heymoa/infrastructure/agent/chatbot/builder.py` | `chat_model(spec)` | 두 자리가 진행 감시를 켠다 |
| `src/heymoa/domain/exceptions.py` · `application/policies/failures.py` | 채팅 LLM 실패 유형 없음 | 무진행·완료 신호 없음 예외 둘과 `_CODES` 두 줄 |
| `tests/unit/application/chatbot/test_turn_runs.py` | 프레임 경계 판정 시험 | 청크를 안 주는 소스의 중지 시험 추가 |
| `tests/unit/application/chatbot/test_chat_message.py` | (신규) | 겹친 재개 시험 |
| `tests/unit/infrastructure/llm/test_progress.py` | (신규) | 무진행·완료 신호·첫 진행 전 대기 시험 |
| `tests/doubles/assembly.py` | `_FixedRegistry.chat_model` | 새 인자를 받아 버린다 |

## 순서

각 단계는 시험을 먼저 쓰고 dev 코드에서 빨간 것을 본 뒤 구현한다.

### 1. 중지 감시

- 바꾸는 것: `turn_runs.py` 감시 태스크, 시험 하나
- 검증: `uv run pytest tests/unit/application/chatbot/test_turn_runs.py`
- 되돌리기: 이 커밋만 revert

### 2. 락 안 재대조

- 바꾸는 것: `chat_message.py`, 시험 파일 신규
- 검증: `uv run pytest tests/unit/application/chatbot/test_chat_message.py`
- 되돌리기: 이 커밋만 revert

### 3. LLM 진행 감시

- 바꾸는 것: 예외 둘, `_CODES`, `progress.py`, `models.py`·`registry.py`·`builder.py`, 시험 더블, 시험 파일 신규
- 검증: `uv run pytest tests/unit/infrastructure/llm tests/unit/application` 과 `uv run mypy`
- 되돌리기: 이 커밋만 revert

## 마지막 관문

세 단계를 마친 뒤, 커밋 전에 워크트리에서 검증 전문을 한 번 돈다.

## 안 하는 것

- 분석·실시간 맥락 노드의 진행 감시. spec 범위 밖
- ctl Pub/Sub, 박동, 동시 상한, 첫 진행 상한. spec 범위 밖
