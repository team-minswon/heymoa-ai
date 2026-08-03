# LangGraph 계약 위반 정리 — 도구 사건·사설 API·스트림 모드

**종류**: 구현

`builder.ROLES.runs_tools`가 노드 위상의 손 사본이라 `refusal`·`collect`가 빠져 있고, 그 두
노드가 내는 `ToolMessage`가 `tool_call_result`로 안 나간다. 모델이 없는 도구 이름을 지어낸
턴에서 보드의 진행 중 카드가 영영 안 닫힌다. 같은 성격의 계약 위반 셋(사설 API import,
상태 채널 상수를 스트림 모드로 겸용, `_text` 다섯 벌)을 같이 걷는다.

## 지금 어떻게 생겼나 <!-- surveyor -->

- `src/heymoa/infrastructure/agent/stream/events.py` — LangGraph 스트림을 `TurnEvent`로 옮긴다.
  `:87`이 `ToolMessage`를 `node in self._roles.runs_tools`로 거르고, `:114`의 `_finished_event`가
  `_finished` 집합으로만 중복을 막는다. `:129`의 `_text`는 `AIMessageChunk`가 아니면 `""`를
  돌려주는데 `messages()`가 `:59-61`에서 그 `""`로 조기 반환한다. **중복 제거가 아니라 필터다.**
- `src/heymoa/infrastructure/agent/stream/roles.py` — `NodeRoles`. `runs_tools`는 여기 필드다.
- `src/heymoa/infrastructure/agent/builder.py` — `:34-38`의 `ROLES`에 `direct_tools`·`providers.TOOLS`만
  있다. `ToolMessage`를 내는 `branches/refusal.py:47`과 `branches/handoff/collect.py:27,34-38`이 빠졌다.
- `src/heymoa/infrastructure/agent/runner.py:100` — `ROLES`를 읽는 유일한 자리. `GraphEvents`를
  세션마다 새로 만든다. 세션은 `src/heymoa/application/services/chat_message.py:32-50`에서 턴 하나에
  하나이고, 승인 재개도 같은 세션의 while 루프 안이라 `_started`가 산다.
- `src/heymoa/infrastructure/agent/session.py` — `:104,107`이 상태 채널 상수 `MESSAGES`(= `"messages"`)를
  `stream_mode` 이름으로 겸용한다. 두 이름은 무관한데 글자가 같다.
- `src/heymoa/infrastructure/agent/state.py` — `:33`의 `MESSAGES` 상수와 `:68`의 `type Node` 원본.
- `src/heymoa/infrastructure/agent/analysis/timeouts.py` — `:11`이 `langgraph._internal._retry.default_retry_on`을
  import하고 `:54`가 마지막 판정을 위임한다. `src/heymoa/infrastructure/agent/analysis/__init__.py:60-65`가
  `RetryPolicy(retry_on=worth_retrying)`로 쓴다. 설치본 `_retry.py`는 deny 목록에 안 걸리면 `True`라
  **지금은 5xx·연결 실패·429가 이미 재시도되고 `BadRequestError`(400)까지 재시도된다.**
- `_text` 사본 다섯: `src/heymoa/infrastructure/agent/orchestrator/model.py:68`,
  `src/heymoa/infrastructure/agent/providers/nodes/model.py:69`,
  `src/heymoa/infrastructure/agent/providers/nodes/summary.py:28`,
  `src/heymoa/infrastructure/agent/analysis/section.py:104`, 그리고 위 `stream/events.py:129`.
  `type Node` 사본 셋: `state.py:68` · `orchestrator/model.py:26` · `providers/nodes/model.py:23`.
- `tests/unit/infrastructure/agent/chatbot/test_stream_events.py:16-31` — 자기 `NodeRoles`를 만들어
  써서 `builder.ROLES`가 그래프와 어긋나도 안 빨개진다.
- `tests/unit/infrastructure/agent/chatbot/test_state_keys.py:55-65` — **`agent/` 안에서 `state.py`를
  뺀 어느 파일이든 `"messages"` 리터럴을 쓰면 실패한다.** 스트림 모드를 리터럴로 떼는 순간 걸린다.

```mermaid
flowchart LR
    A[모델이 없는 이름을 부름] --> B[tool_call_start 나감]
    B --> C[`refusal` 노드가 ToolMessage]
    C --> D{node가 runs_tools에?}
    D -->|없다| E[버림]
    E --> F[카드가 안 닫힘]
```

## 확인 못 한 것 <!-- surveyor -->

- 게이트웨이의 429가 우리 코드에 정확히 어느 타입으로 도착하는지. `ChatLiteLLM`이라 litellm이
  openai 예외로 올린다고 보고 설계했지만 실행으로 확인하지 않았다. litellm 예외가 openai 타입의
  하위가 아니면 새 `worth_retrying`이 429를 놓친다.
- openai SDK 안쪽 기본 재시도(`DEFAULT_MAX_RETRIES = 2`)와 노드 `RetryPolicy`가 곱해지는지.
  `src/heymoa/infrastructure/llm/models.py`는 `num_retries`를 안 넘긴다. 곱해지면 과금이 최대 6배다.
- SSE가 끊긴 뒤 checkpoint에 interrupt가 남은 스레드로 새 요청이 들어오는 경로. `_started`가 빈
  새 세션이라 그 턴의 `tool_call_result`가 안 나갈 수 있다. 지금도 그 경로의 동작을 아무도 모른다.
- `ROLES.answers`·`narrates`의 이름이 실제 그래프 노드와 맞는지 검증하는 자리는 이번에도 없다.
  `providers.MODEL`이 서브그래프 안 노드라 부모 `StateGraph.nodes`와 대조가 안 된다.

## 하려는 것과 하지 않는 것 <!-- designer -->

한다.

- `NodeRoles.runs_tools`를 없애고 `_finished_event`를 `call_id in self._started`로 막는다.
- 우리 artifact가 없는 실패 `ToolMessage`의 카드 문구를 사용자용 고정 문구로 바꾼다.
  지금 그대로 두면 모델에게 주는 내부 도구 명단이 `tool_call_result.summary`로 나간다.
- `langgraph._internal` import를 없애고 `worth_retrying`을 우리 목록으로 적는다. **429를 남긴다.**
- 스트림 모드를 상태 키에서 떼고, `GraphEvents`가 모드 목록과 분기를 갖는다.
- `_text` 다섯 벌을 `agent/` 직속의 새 파일 `text.py` 하나로 모으고 블록 목록에서
  `type == "text"`만 뽑는다. `AIMessageChunk` 검사는 `messages()` 호출부에 남긴다.
  `type Node`는 `state.py` 것만 남긴다.

안 한다.

- durability·재시도 횟수·checkpoint 누적 측정은 APP-362다.
- openai SDK 안쪽 재시도와 `RetryPolicy`가 곱해지는 문제를 정리하는 것.
- `ROLES.answers`·`narrates`의 노드 이름 검증. 서브그래프 순회가 필요해서 이번엔 명단 하나만 줄인다.
- PR 쪼개기. 네 항목이 파일을 안 겹치므로 커밋으로 나누고 PR은 하나로 간다.

## 설계 <!-- designer -->

**시작을 낸 호출만 끝을 낸다.** 노드 이름 명단이 필요 없어지고, 지난 턴 이력이 부모 업데이트에
실려 다시 와도 `_started`에 없어 걸러진다. 같은 턴의 재방출은 `_finished`가 막고, 핸드오프
도구는 `skips` 때문에 시작을 안 냈으니 지금처럼 조용히 버려진다.

```mermaid
flowchart LR
    A[ToolMessage 도착] --> B{call_id가 _started에?}
    B -->|아니다| C[버림<br/>지난 턴·핸드오프]
    B -->|맞다| D{이미 _finished?}
    D -->|맞다| C
    D -->|아니다| E{우리 artifact가 있나}
    E -->|있다| F[결과 요약으로 카드를 닫음]
    E -->|없고 status=error| G[고정 문구로 카드를 닫음]
```

- `worth_retrying`은 `is_timeout`과 같은 원인 사슬 순회를 쓰고, 사슬 어딘가에
  `openai.APIConnectionError`(`APITimeoutError`가 하위) · `openai.RateLimitError` ·
  `openai.InternalServerError` · `httpx.TransportError`(`TimeoutException`이 하위)가 있으면 참이다.
  그 밖은 거짓이라 `BadRequestError`·`AuthenticationError`·`ValueError`는 안 부른다.
- 스트림 모드는 `src/heymoa/infrastructure/agent/stream/events.py`가 갖는다. `MODES = ["messages", "updates"]`(리스트여야 langgraph가
  3-튜플을 준다)와 `GraphEvents.translate(mode, ...)`를 두고, `session.py`는 상태 키를 안 본다.
  `test_state_keys.py`의 리터럴 검사에서 `events.py`를 `state.py`와 같이 선언 자리로 빼 준다.
- 새 파일 `text.py`의 `text_of(content)`는 `str`이면 그대로, 목록이면 `str` 조각과
  `{"type": "text", "text": ...}` 블록만 이어 붙인다. reasoning·tool_use 블록은 안 싣는다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| `runs_tools`에 `refusal`·`collect`를 더한다 | 한 줄이다 | 명단이 그래프의 손 사본이라는 원인이 그대로 남는다. 갈래가 늘면 또 어긋난다 |
| `default_retry_on`을 우리 파일에 통째로 옮겨 적는다 (deny 목록 + 기본 참) | 오늘 동작이 그대로다 | 400·인증 오류까지 3회 과금되는 것이 딸려 온다. `worth_retrying` docstring과 코드가 또 갈라진다 |
| 이슈 본문대로 "타임아웃·연결 실패·5xx"만 참으로 둔다 | 단순하다 | **429가 빠진다.** `docs/decisions/2026-07-31-no-analysis-concurrency-cap.md`가 "섹션 재시도가 429를 먹는다"를 근거로 동시 실행 상한을 안 두고 있어서, 받침을 빼는 것이 된다 |
| `uv.lock`에 langgraph 상한을 박고 사설 import를 둔다 | 지금 코드를 안 고친다 | 상한은 사설 API가 안 옮겨진다는 보장이 아니라 업그레이드 금지일 뿐이다 |
| 스트림 모드 상수를 `session.py`에 둔다 | 파일이 안 는다 | `test_state_keys.py`가 `session.py`를 리터럴 검사에서 빼야 하는데, 그 파일이 상태 키를 제일 많이 쓴다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| adapter (`src/heymoa/infrastructure/agent/stream/events.py`) | 단위 | 대역. `GraphEvents`에 항목을 손으로 넣는다. 그래프를 안 띄운다 |
| adapter (`session.py`) | 단위 | 대역. `astream`을 기록하는 가짜 그래프로 모드 목록과 분기만 본다 |
| adapter (`src/heymoa/infrastructure/agent/analysis/timeouts.py`) | 단위 | 대역. 예외를 손으로 만들어 `worth_retrying`을 직접 부른다. 실물 429는 못 만든다 |
| infrastructure 전체 | 검사 명령 | 실물. `rg`로 사설 import가 없음을, `lint-imports`로 방향을 본다 |
| application (턴 전체) | 통합 | 실물. 기존 `tests/integration/test_chat_tools_loop.py`가 회귀만 본다. 새로 안 만든다 |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | 시작을 낸 `call_id`의 `ToolMessage`가 `refusal` 노드 이름으로 옴 | `ToolFinished` 하나 | 정상 |
| 2 | 같은 것이 `collect` 노드 이름(핸드오프 leftovers)으로 옴 | `ToolFinished` 하나 | 정상 |
| 3 | 핸드오프 도구(`skips`)의 `call_id`로 온 `ToolMessage` | 아무 사건도 안 나감 | 경계 |
| 4 | 같은 `call_id`의 `ToolMessage`가 두 번 (부모 aggregate 재방출) | `ToolFinished` 하나뿐 | 경계 |
| 5 | 시작을 안 낸 `call_id` (지난 턴 이력이 실려 옴) | 아무 사건도 안 나감 | 실패 |
| 6 | `status="error"`이고 우리 artifact가 없는 거절 `ToolMessage` | `summary`에 도구 명단이 없고 고정 문구가 나감 | 실패 |
| 7 | `worth_retrying(openai.RateLimitError)` | 참 | 정상 |
| 8 | `__cause__`로 감싼 `openai.APIConnectionError` | 참. 사슬을 걷는다 | 경계 |
| 9 | `worth_retrying(openai.BadRequestError)` 와 `ValueError` | 둘 다 거짓 | 실패 |
| 10 | 가짜 그래프로 `GraphSession.stream()` | `astream`이 `["messages", "updates"]` 리스트를 받고 모드마다 다른 번역기가 불린다 | 정상 |
| 11 | 상태 키 상수를 바꾼 채 스트림 모드를 확인 | `MODES`가 `state.MESSAGES`를 안 참조해서 모드가 그대로다 | 실패 |
| 12 | `content`가 `[{"type": "text", ...}, {"type": "reasoning", ...}]` | 텍스트 블록만 이어 붙고 reasoning은 안 들어간다 | 경계 |
| 13 | `messages()`에 `AIMessageChunk`가 아닌 완성 `AIMessage` | `TextDelta`가 안 나간다. 답이 두 번 안 흐른다 | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. `origin/main`을 fetch해서 봤고 `tool_call_result`는 이미 있는 사건이다. 안 나가던 것이 나가기 시작할 뿐이다 |
| 관측 (Langfuse · 로그) | `metrics.count_event()`가 세는 사건이 는다. 거절 턴마다 `tool_call_result` 하나다. 턴당 사건 수 지표가 계단으로 올라간다 |
| 비용 (토큰 · 과금되는 실행) | 재시도 판정이 좁아져 400·인증 오류의 재시도가 사라진다(감소). 429는 그대로 재시도한다(변화 없음) |
| 시크릿 (`toolCredentials` 경로) | 안 건드린다. `configurable`에는 `thread_id`만 남는다 |

## 되돌리는 조건 <!-- designer -->

- **`_started` 가드**: 끊긴 뒤 재개된 턴에서 카드가 안 닫힌다는 보고가 나오면, 세션을 열 때
  checkpoint의 미응답 `tool_call`로 `_started`를 시드하는 쪽으로 넓힌다.
- **`worth_retrying` allow-list**: 재시도가 필요했는데 안 된 예외가 로그에 잡히면(분석 섹션이
  1회 실패로 끝나는 사례) 그 타입을 더한다. 목록이 다섯을 넘으면 deny 목록으로 되돌린다.
- **거절 카드 고정 문구**: 사용자가 무엇이 실패했는지 모르겠다고 하면 도구 이름만 남기고
  명단은 뺀 문구로 다시 쓴다.
- **`text_of` 블록 처리**: APP-353 뒤에 답이 비거나 reasoning이 화면에 섞이면 블록 판정을 다시 본다.

## 성공 기준 <!-- designer -->

- [ ] 없는 도구 이름을 지어낸 턴에서도 카드가 닫힌다 — `uv run pytest tests/unit/infrastructure/agent/chatbot/test_stream_events.py -m "not eval"` 가 케이스 1·2를 덮고 통과
- [ ] 시작을 안 낸 호출의 끝은 안 나간다 — 같은 명령이 케이스 3·4·5를 덮고 통과
- [ ] 거절 카드에 내부 도구 명단이 안 실린다 — `uv run pytest tests/unit/infrastructure/agent/chatbot/test_stream_events.py -m "not eval" -k 거절`
- [ ] `langgraph._internal`을 import하는 자리가 레포에 없다 — `! rg -q "langgraph\._internal" src tests`
- [ ] 429는 재시도하고 400은 안 한다 — `uv run pytest tests/unit/infrastructure/agent/analysis -m "not eval"`
- [ ] 상태 키 이름을 스트림 모드로 안 쓴다 — `! rg -q "stream_mode=\[MESSAGES" src` 와 케이스 10·11 통과
- [ ] `_text` 사본이 사라진다 — `! rg -q "^def _text" src`
- [ ] 검사 넷이 통과한다 — `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`
