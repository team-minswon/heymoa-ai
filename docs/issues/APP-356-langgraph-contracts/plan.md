# LangGraph 계약 위반 정리 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1[1 도구 사건 가드] --> T2[2 거절 카드 문구]
    T2 --> T5[5 텍스트·Node 통합]
    T4[4 스트림 모드] --> T5
    T3[3 재시도 판정]
```

1·2·4·5는 `stream/events.py`를 같이 만져서 순서가 있다. 3은 `analysis/`만 건드려서 아무 때나
가도 된다. 5를 마지막에 두는 것은 앞의 셋이 그 파일의 모양을 먼저 정하기 때문이다.

## 태스크 <!-- designer -->

### 1. 시작을 낸 호출만 끝을 내는 가드

- **고칠 것**: `src/heymoa/infrastructure/agent/stream/events.py`,
  `src/heymoa/infrastructure/agent/stream/roles.py`,
  `src/heymoa/infrastructure/agent/builder.py`,
  `tests/unit/infrastructure/agent/chatbot/test_stream_events.py`
- **무엇을**: `_from_node`의 `node in self._roles.runs_tools` 조건을 지우고 `_finished_event` 안에서
  `call_id in self._started`가 아니면 `None`을 낸다. `NodeRoles.runs_tools` 필드와 `ROLES`의 그 줄을
  지운다. 테스트의 지역 `ROLES`도 두 필드만 남긴다.
- **덮는 케이스**: spec 「테스트 케이스」의 1, 2, 3, 4, 5
- **검증**: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_stream_events.py -m "not eval"` 를
  돌려서 `refusal`·`collect` 노드 이름으로 온 `ToolMessage`에 `ToolFinished`가 하나 나오고,
  시작을 안 낸 `call_id`에는 아무것도 안 나오면 통과다

### 2. 거절 카드의 사용자용 문구

- **고칠 것**: `src/heymoa/infrastructure/agent/stream/events.py`
- **무엇을**: `_finished_event`에서 `status == "error"`이고 `ToolResult.of(artifact)`가 `None`이면
  `summary`를 고정 문구로 낸다. 모델에게 주는 `REFUSED`·`ONE_AT_A_TIME` 본문이 카드로 나가는 것을 막는다.
  성공한 결과와 우리 artifact를 가진 실패는 지금 그대로 둔다.
- **덮는 케이스**: spec 「테스트 케이스」의 6
- **검증**: `uv run pytest tests/unit/infrastructure/agent/chatbot/test_stream_events.py -m "not eval"` 를
  돌려서 `refusal.REFUSED`로 만든 `ToolMessage`의 `ToolFinished.summary`에 도구 이름 목록이 안 들어가면 통과다

### 3. 재시도 판정을 우리 목록으로

- **고칠 것**: `src/heymoa/infrastructure/agent/analysis/timeouts.py`,
  `tests/unit/infrastructure/agent/analysis/test_sections.py`
- **무엇을**: `langgraph._internal._retry` import를 지운다. 원인 사슬 순회를 `is_timeout`과 공유하는
  헬퍼로 빼고, `RETRYABLE = (openai.APIConnectionError, openai.RateLimitError,
  openai.InternalServerError, httpx.TransportError)` 중 하나가 사슬에 있으면 참을 낸다.
  docstring을 "무엇을 재시도하나"로 다시 쓴다.
- **덮는 케이스**: spec 「테스트 케이스」의 7, 8, 9
- **검증**: `uv run pytest tests/unit/infrastructure/agent/analysis -m "not eval"` 통과와
  `! rg -q "langgraph\._internal" src tests`

### 4. 스트림 모드를 상태 키에서 떼기

- **고칠 것**: `src/heymoa/infrastructure/agent/stream/events.py`,
  `src/heymoa/infrastructure/agent/session.py`,
  `tests/unit/infrastructure/agent/chatbot/test_state_keys.py`, 새 테스트 파일 하나
- **무엇을**: `events.py`에 `MODES = ["messages", "updates"]`와 `GraphEvents.translate(mode, ...)`를
  두고 `session.py`가 그것만 쓰게 한다. `test_state_keys.py`의 리터럴 검사에서 `events.py`를
  `state.py`와 같이 선언 자리로 뺀다. `astream` 인자를 기록하는 가짜 그래프로 세션 테스트를 만든다.
- **덮는 케이스**: spec 「테스트 케이스」의 10, 11
- **검증**: `uv run pytest tests/unit/infrastructure/agent -m "not eval"` 통과와
  `! rg -q "stream_mode=\[MESSAGES" src`

### 5. 텍스트 추출과 `Node` 별칭 통합

- **고칠 것**: 새 파일 `src/heymoa/infrastructure/agent/text.py`,
  `src/heymoa/infrastructure/agent/stream/events.py`,
  `src/heymoa/infrastructure/agent/orchestrator/model.py`,
  `src/heymoa/infrastructure/agent/providers/nodes/model.py`,
  `src/heymoa/infrastructure/agent/providers/nodes/summary.py`,
  `src/heymoa/infrastructure/agent/analysis/section.py`
- **무엇을**: `text_of(content)` 하나를 두고 다섯 자리가 그것을 부른다. 블록 목록이면 `str` 조각과
  `{"type": "text"}` 블록만 이어 붙인다. `events.py`의 `messages()`에는 `isinstance(chunk,
  AIMessageChunk)` 검사를 눈에 보이게 남긴다. 두 `model.py`의 `type Node` 사본과 그 때문에 남아 있던
  `Callable` import를 지우고 `state.Node`를 쓴다.
- **덮는 케이스**: spec 「테스트 케이스」의 12, 13
- **검증**: `uv run pytest -m "not eval and not integration and not e2e"` 통과와
  `! rg -q "^def _text" src`, 그리고 `uv run mypy`

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. allow-list로 좁히면 429가 빠지고, 동시 실행 상한을 안 두는 ADR의 받침이 사라진다 | 고침. `openai.RateLimitError`를 목록에 명시하고 케이스 7로 못박았다. 목표를 "429는 남기고 400은 뺀다"로 다시 썼다. ADR은 근거가 유지되므로 안 고친다 |
| 2. 카드를 닫는 문구가 모델용 지시문이라 내부 도구 명단이 `summary`로 나간다 | 고침. 태스크 2로 뗐다. artifact 없는 실패는 고정 문구로 닫는다. `ToolNode`가 내는 예외 문자열도 같이 가려진다 |
| 3. `stream/events.py`의 `_text`는 중복이 아니라 `AIMessageChunk` 필터다 | 고침. 공유 헬퍼는 `content` 모양만 다루고 chunk 검사는 `messages()`에 남긴다. 케이스 13이 완성 `AIMessage`로 `TextDelta`가 안 나가는 것을 본다 |
| 4. 블록 목록 결함은 관측된 적이 없다. 돌고 있다면 모든 턴이 NO_ANSWER여야 한다 | 절반 받음. 지금 안 터진다는 진단이 맞다(`ChatLiteLLM`이 `str`로 정규화한다). 그래서 spec에서 버그가 아니라 APP-353 대비로 적었고, 검증도 `text_of` 단위 테스트로만 한다. 재현 테스트나 장애 취급은 안 한다 |
| 5. spec이 템플릿 그대로라 판정 명령이 하나도 없다 | 고침. 성공 기준 여덟 줄에 전부 명령을 붙였다. 지적한 둘은 케이스 11(모드 상수가 상태 키를 안 참조), 케이스 7~9(예외를 손으로 만들어 직접 호출)로 적었다 |
| 6. 성격이 다른 넷을 한 PR에 묶으면 되돌리기가 전부-아니면-전무다 | 절반 받음. 커밋은 태스크 다섯으로 쪼개고 되돌리는 조건도 항목마다 적었다. PR은 하나로 간다 — 이슈 하나가 PR 하나이고, 네 항목의 파일이 겹치는 것은 `stream/events.py` 하나뿐이라 revert 단위는 커밋으로 충분하다 |
| 7. `runs_tools`를 지워도 `answers`·`narrates`에 같은 함정이 남는다 | 안 고침. 맞는 지적이지만 `providers.MODEL`이 서브그래프 안 노드라 부모 `StateGraph.nodes`와 대조가 안 되고, 서브그래프 순회를 넣으면 이 이슈가 커진다. spec 「확인 못 한 것」에 남겼다. 이번에 사용자에게 보이던 명단 하나는 없어진다 |
| 8. 승인 재개 시나리오는 안 물린다 (종이호랑이) | 절반 받음. 같은 세션 안 재개라는 진단은 맞다. 다만 SSE가 끊긴 뒤 interrupt가 남은 스레드로 새 요청이 오는 경로는 `_started`가 비어서, `runs_tools`로는 나가던 끝이 안 나갈 수 있다. 좁고 지금도 동작을 모르는 경로라 받아들이고 「되돌리는 조건」에 시드 방안을 적었다 |
| 9. 공유 `_text`의 자리는 import 방향 문제가 아니다 (종이호랑이) | 받음. `agent/text.py` 하나로 정하고 위치 논쟁을 안 한다. `lint-imports`는 검사 넷에서 같이 돈다 |
