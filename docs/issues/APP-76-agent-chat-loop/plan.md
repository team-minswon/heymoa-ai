# 구현 계획

설계: [`spec.md`](spec.md)

## 순서

```mermaid
flowchart LR
    T1["1<br/>설정 + 컨텍스트 클라이언트"] --> T2["2<br/>도메인 이벤트 + 포트 + DTO"]
    T2 --> T3["3<br/>profile · 컨텍스트 전략 · 그래프"]
    T3 --> T4["4<br/>use case + 잠금"]
    T4 --> T5["5<br/>wire 스키마 · 매퍼 · 엔드포인트"]
    T5 --> T6["6<br/>통합 테스트 (checkpoint 내용 · 2턴)"]
```

일렬입니다. 아래 것이 위 것의 타입을 씁니다.

## 작업 여섯

전부 **테스트를 먼저 쓰고 실패를 본 뒤** 구현합니다.

### 1. 설정 + 컨텍스트 클라이언트

| 파일 | 무엇 |
|---|---|
| `infrastructure/config.py` | `heymoa_server_base_url` · `internal_token: SecretStr` 추가 |
| `infrastructure/db.py` | `psycopg_url(url)` — `+psycopg`를 뗍니다 |
| `infrastructure/heymoa_server/context_client.py` | `HttpContextClient` — 두 경로, `X-Internal-Token` |
| `infrastructure/heymoa_server/schemas.py` | 응답 봉투 `{success, data, error}` 파싱 |

테스트(`tests/unit/test_context_client.py`, `httpx.MockTransport`):
- 두 경로 모두 `X-Internal-Token` 헤더가 실립니다
- `analysis`가 `null`이어도 파싱됩니다 (진행 중 회의)
- 4xx·5xx·타임아웃이 `ContextUnavailableError`로 올라옵니다
- `psycopg_url`이 `+psycopg`를 뗍니다

### 2. 도메인 이벤트 + 포트 + DTO

| 파일 | 무엇 |
|---|---|
| `domain/entities/chat.py` | `TurnStarted` · `TextDelta` · `TurnFinished` · `TurnFailed` |
| `domain/ports/chat.py` | `ChatAgent` Protocol (`stream` → `AsyncIterator[ChatTurnEvent]`) |
| `domain/errors.py` | `ContextUnavailableError` · `ChatFailedError` |
| `application/dto/chat.py` | `ChatRequest` (frozen) |
| `application/errors.py` | `CONTEXT_UNAVAILABLE` 추가 |

테스트는 3에서 같이 봅니다 — 여기는 타입 선언뿐입니다.

### 3. profile · 컨텍스트 전략 · 그래프

| 파일 | 무엇 |
|---|---|
| `infrastructure/chat/profiles.py` | `AgentProfile` · `PROFILES` · `select_profile(chat_kind, scope)` |
| `infrastructure/chat/context.py` | `ContextStrategy` Protocol · `WholeNote` · `NoteIndex` |
| `infrastructure/chat/graph.py` | `ChatState` · `ChatContext` · `LangGraphChatAgent` |

테스트(`tests/unit/test_chat_graph.py`, `GenericFakeChatModel` + `MockTransport`):
- `select_profile`이 표대로 고릅니다
- `WholeNote`가 `analysis=null`일 때 "진행 중"을 프롬프트에 적습니다
- `NoteIndex`가 노트 목록을 넣습니다
- 노드가 `TextDelta`를 순서대로 흘리고 `TurnFinished`로 끝냅니다
- 컨텍스트 조회 실패가 `TurnFailed(CONTEXT_UNAVAILABLE)`이 됩니다

### 4. use case + `chatId` 잠금

| 파일 | 무엇 |
|---|---|
| `application/use_cases/send_chat_message.py` | `SendChatMessage` — 잠금 + 이벤트 중계 |

테스트(`tests/unit/test_send_chat_message.py`):
- 같은 `chatId` 두 요청이 겹치지 않습니다 (하나가 끝나야 다음이 시작)
- 다른 `chatId`는 겹칩니다

### 5. wire 스키마 · 매퍼 · 엔드포인트

| 파일 | 무엇 |
|---|---|
| `presentation/schemas/chat_events.py` | `chatId`·`messageId`를 `UUID` → `str` |
| `presentation/schemas/agent_chats.py` | `AgentChatMessageRequest` (`chatKind` 포함) |
| `presentation/mappers/chat_events.py` | 도메인 이벤트 → wire 4종 |
| `presentation/api/agent_chats.py` | `StreamingResponse(media_type="text/event-stream")` |
| `presentation/di.py` · `app.py` | checkpointer·클라이언트 배선, `setup()` |

테스트(`tests/unit/test_chat_events.py` 보강 · `tests/unit/test_chat_mapper.py`):
- `chatId`에 13자 TSID를 넣어도 파싱됩니다
- 매퍼가 도메인 이벤트 4종을 wire 4종으로 옮깁니다
- `to_sse` 출력이 계약 형식입니다

### 6. 통합 테스트

`tests/integration/test_chat_stream.py` — 실제 Postgres + `GenericFakeChatModel`.

- **checkpoint 행에 전사 문자열도 토큰 문자열도 없습니다**
- 같은 `chatId`로 두 번 보내면 두 번째 프롬프트에 첫 턴이 있습니다
- 조회 API 호출 횟수 = 턴 수 (매 턴 다시 당깁니다)
- 컨텍스트 500이면 `message_start` → `error`로 끝나고 `message_end`가 없습니다

## 끝났다고 말하기 전에

`ruff check` · `mypy` · `lint-imports` · `pytest`를 **두 번** 돌립니다.
`test_contract_parity.py`의 `known_missing`에서 messages 경로를 빼야 합니다 — 안 빼면
"계약에 있는데 구현에 없다"가 반대로 실패합니다.
