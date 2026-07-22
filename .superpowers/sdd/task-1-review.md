# APP-76 리뷰

판정: 조건부 통과

`uv run pytest` 112 passed / 3 skipped, `ruff` · `mypy --strict` · `lint-imports` 전부 통과했습니다.
레이어도 크리덴셜 경로도 설계대로입니다. 다만 **checkpointer를 커넥션 하나에 묶은 것이
운영에서 두 가지로 깨집니다.** 아래 1·2를 고치거나, 못 고치면 `ponytail:` 주석과
`decisions.md`에 되돌리는 조건을 명시해 주세요.

## 지적

### 1. checkpointer 커넥션이 한 번 끊기면 프로세스가 살아 있는 내내 채팅이 죽습니다

- **무엇이**: `src/heymoa_ai/presentation/app.py:56` — `AsyncPostgresSaver.from_conn_string(...)`
- **어떻게 깨지나**: 실제로 돌려 확인했습니다. `from_conn_string`은 `AsyncConnection`
  **하나**를 열고(`langgraph/checkpoint/postgres/aio.py:81`), `_cursor`는 그 하나를
  `self.lock`으로 직렬화해 계속 재사용합니다(`aio.py:375`, `_ainternal.py:16-18`).
  psycopg에 자동 재연결이 없어서 백엔드가 한 번 끊기면 그걸로 끝입니다.

  ```
  1차 조회 OK: None
  # 서버 쪽에서 pg_terminate_backend
  2차 조회 실패: AdminShutdown: terminating connection due to administrator command
  3차 조회 실패: OperationalError: the connection is closed
  4차 조회 실패: OperationalError: the connection is closed   ← 재기동 전까지 계속
  ```

  Postgres 재시작·`idle_session_timeout`·LB의 idle 커넥션 정리, 어느 하나면 됩니다.

  ```mermaid
  sequenceDiagram
      autonumber
      participant L as lifespan
      participant S as `AsyncPostgresSaver`
      participant C as 커넥션 1개
      participant P as Postgres
      L->>S: from_conn_string() → setup()
      S->>C: connect
      Note over C,P: pg 재시작 / idle timeout
      P--xC: 끊김
      rect rgb(255,230,230)
          L->>S: 이후 모든 턴
          S->>C: aput / aget_tuple
          C--xS: OperationalError: the connection is closed
      end
  ```

- **왜 고쳐야 하나**: 채팅이 전부 죽는데 프로세스는 살아 있어서 헬스체크가
  재기동을 안 시킵니다. `psycopg_pool.AsyncConnectionPool`을 열어
  `AsyncPostgresSaver(pool)`로 넘기면(langgraph가 pool을 1급으로 지원합니다)
  끊긴 커넥션을 풀이 버리고 새로 뽑습니다. 커넥션 하나로 전 요청을 직렬화하는
  병목도 같이 없어집니다.

### 2. DB가 죽어 있으면 앱이 기동조차 못 합니다 — 헬스체크와 분석까지 같이 죽습니다

- **무엇이**: `src/heymoa_ai/presentation/app.py:56`
- **어떻게 깨지나**: 확인했습니다.

  ```
  $ DATABASE_URL=…:5999/nope  (닫힌 포트)
  기동 실패: OperationalError connection failed: connection to server at "127.0.0.1", port 5999 failed
  ```

  `from_conn_string`이 lifespan에서 즉시 `AsyncConnection.connect`를 합니다.
  이 커밋 전에는 엔진만 만들어서 기동이 DB에 안 묶였고, `app.py:36`과
  `db.py:48`의 주석이 아직 그렇게 적혀 있습니다 — **주석이 거짓이 됐습니다.**
- **부수 피해**: `finally` 블록(`app.py:69-74`)이 `async with saver` 안에 있어서,
  saver 연결이 실패하면 그 위에서 이미 만든 `queue` · `client` · `server_client` ·
  `engine`이 하나도 정리되지 않습니다.
- **왜 고쳐야 하나**: DB 순간 장애 때 `/health`와 `POST /internal/v1/analyses`까지
  같이 못 뜹니다. 지금 설계는 "엔진 생성이 커넥션을 안 연다"에 기대고 있는데
  그 전제가 이 줄에서 깨졌습니다. 풀로 바꾸면(1번) `open(wait=False)`로
  기동과 연결을 다시 분리할 수 있고, `setup()`만 첫 요청으로 미루거나
  실패를 삼키면 됩니다.

### 3. checkpointer·DB 장애가 `LLM_PROVIDER_ERROR`로 나가고, 예외 원문이 UI로 갑니다

- **무엇이**: `src/heymoa_ai/infrastructure/chat/graph.py:117-119`
- **어떻게 깨지나**: 2번 상황에서 `astream`이 던지는 것은
  `OperationalError: the connection is closed`인데, `except Exception`이
  전부 받아 `code=LLM_PROVIDER_ERROR`, `message=str(exc)`로 내보냅니다.
  heymoa-server 로그에는 "AI(LLM)가 죽었다"로 남고, 유저 화면에는
  `the connection is closed`라는 영문이 그대로 뜹니다.
- **왜 고쳐야 하나**: 코드를 나눈 이유가 `domain/errors.py:33-34`에
  적힌 그대로 — server가 "AI가 죽었나 / 내가 안 줬나"를 가려 보는 것입니다.
  LLM이 아닌 실패가 LLM 코드로 가면 그 구분이 무의미해집니다. 계약도
  `message`를 "UI 표시 가능한 사유"로 정의합니다(`agent-chat.components.asyncapi.yml`
  Error). `ContextUnavailableError`처럼 고정 문구를 쓰고 원문은 `logger.exception`에만
  남기면 됩니다(로그는 이미 있습니다).

### 4. `scope=note`인데 `noteId`가 없으면 400이 아니라 "컨텍스트 없이" 답합니다

- **무엇이**: `src/heymoa_ai/presentation/schemas/agent_chats.py:44` +
  `src/heymoa_ai/infrastructure/chat/context.py:33-34`
- **어떻게 깨지나**: `{"message": "…", "scope": "note", "workspaceId": "W", "noteId": null}`을
  보내면 검증을 통과하고, `WholeNote.assemble`이 `"노트가 지정되지 않았습니다."`를
  프롬프트에 넣습니다. 유저는 노트 질문을 했는데 근거 없는 답을 받고,
  server 로그에는 정상 턴으로 남습니다.
- **왜 고쳐야 하나**: 계약이 `noteId`를 "scope=note일 때 필수"로 못박았고
  (`heymoa-ai.openapi.yml` AgentChatMessageRequest), 이 실패는 **헤더가 나가기 전**이라
  400으로 돌려줄 수 있는 유일한 자리입니다. `@model_validator` 한 줄이면 됩니다.
  지금 코드는 스스로 400을 못 내는 자리(컨텍스트 조회 실패)와 낼 수 있는 자리를
  똑같이 취급하고 있습니다.

### 5. `workspaceId`를 필수로 잡았는데 계약은 optional입니다

- **무엇이**: `src/heymoa_ai/presentation/schemas/agent_chats.py:43`
- **어떻게 깨지나**: 계약의 `required`는 `[message, scope]`뿐입니다
  (`heymoa-ai.openapi.yml`). 계약상 적법한 `{"message":…,"scope":"note","noteId":…}`
  요청이 우리 쪽에서 400으로 떨어집니다.
- **왜 고쳐야 하나**: 계약 설명이 "항상 포함한다"라 실제 위험은 낮지만, 우리가
  계약보다 엄격한 쪽으로 어긋나 있다는 사실 자체가 배포 뒤에나 드러납니다.
  `chatKind`를 optional로 받은 것과 판단 기준이 다릅니다 — 둘 중 하나로 맞추거나,
  `../docs` 계약에서 `workspaceId`를 required로 올려 주세요.

### 6. 멀티턴 테스트가 "이어진다"를 실제로는 안 지킵니다

- **무엇이**: `tests/integration/test_chat_stream.py:179-194`
- **어떻게 깨지나**: 이 테스트가 보는 것은 (a) 두 번째 응답 텍스트,
  (b) 컨텍스트 조회 2회, (c) checkpoint 덤프에 두 유저 메시지가 들어 있음뿐입니다.
  (a)는 `GenericFakeChatModel`이 히스토리와 무관하게 iterator 순서로 뱉는 값이고,
  (c)는 `thread_id`가 턴마다 달라도(= 대화가 안 이어져도) 두 행이 다 남으니 참입니다.
  즉 `add_messages`나 `thread_id` 배선이 깨져도 **이 테스트는 초록입니다.**
- **왜 고쳐야 하나**: spec의 성공 기준이 "**두 번째 프롬프트에 첫 턴이 있는지**"인데
  지금 그걸 보는 검사가 없습니다. `_agent`가 넘기는 messages를 받아 적는
  스파이 모델(`ainvoke`에서 인자를 리스트에 append)로 바꾸면
  `assert "첫 질문입니다" in 두_번째_호출의_messages` 한 줄로 실제 기준이 걸립니다.
  같은 파일의 `test_checkpoint에_전사도_크리덴셜도_없다`가 가드 assert
  (172-174행)로 공허함을 막은 것과 대비됩니다 — 그건 잘 돼 있습니다.

### 7. 지금 쓰이지 않는 코드 셋

값이 없어서 지웁니다(과잉 설계).

| 무엇 | 어디 | 상태 |
|---|---|---|
| `NoteContext.in_progress` | `context_client.py:46-48` | 호출자 0 |
| `WorkspaceNote.has_analysis` | `context_client.py:58-60` | 프로덕션 호출자 0. 자기 필드를 그대로 돌려주는 property라 `test_context_client.py:80`도 아무것도 안 지킵니다 (`context.py:56`은 `n.hasAnalysis`를 직접 씁니다) |
| `ChatFailedError` | `domain/errors.py:23-27` | 어디서도 `except`하지 않습니다. 서브클래스 하나짜리 기반 예외입니다 |

## 확인했고 문제 없는 것

- **SSE 중간 예외**: `LangGraphChatAgent.stream`이 `except Exception`으로 전부 받아
  `TurnFailed`로 바꿉니다(`graph.py:111-120`). `CancelledError`·`GeneratorExit`는
  `BaseException`이라 안 잡혀서 클라이언트 끊김이 `error` 이벤트로 오인되지 않습니다.
  `to_wire`의 `match`는 union 4종을 전부 덮고 mypy strict가 누락을 막습니다.
- **`chatId` 잠금**: 실제로 돌려 확인했습니다. 태스크 취소(클라이언트 끊김) → 해제,
  소비 없이 버린 generator → GC 파이널라이저가 돌면서 해제, 만들기만 하고 안 쓰면
  애초에 획득 안 함, 같은 `chatId` 동시 2건 → 직렬화. 새는 경로를 못 찾았습니다.
- **`stream_mode="messages"` 델타 혼입**: 지금 그래프의 LLM 호출은 노드 하나의
  `ainvoke` 하나뿐이라 섞일 곳이 없습니다. 도구가 붙는 APP-108의 몫이라는 spec ③의
  판단이 맞습니다.
- **노드가 `ainvoke`인데 토큰이 흐르는 것**: 우연이 아닙니다.
  `BaseChatModel._should_stream`이 attached handler에 `_StreamingCallbackHandler`가
  있으면 True를 돌려줍니다(`langchain_core/language_models/chat_models.py:571-573`).
  `ChatOpenAI`에도 그대로 적용됩니다.
- **크리덴셜 경로 (규칙 3)**: `configurable`에는 `thread_id`만 들어가고
  (`graph.py:89`), 크리덴셜은 `context=ChatContext(turn=…)`으로만 흐릅니다.
  로그는 키만 찍습니다(`api/agent_chats.py:49`, `sorted(payload.toolCredentials)`).
  `INTERNAL_TOKEN`은 `SecretStr`이고 `test_context_client.py:112`가 `repr` 유출을 봅니다.
  통합 테스트의 checkpoint 덤프 검사(`test_chat_stream.py:161-176`)는 가드 assert가
  있어서 공허하지 않습니다 — bytea를 UTF-8 바이트로 비교한 것까지 맞습니다.
- **계약 준수**: SSE 4종의 필드·이름이 `agent-chat.components.asyncapi.yml`과 일치합니다.
  `to_sse`가 `event: <name>\ndata: <json>\n\n`을 내고 `event` 필드를 payload에서 뺍니다.
  `message_end`는 실패 시 안 나가고 `error` 뒤로 스트림이 끝납니다(테스트 209행).
  `id`를 `UUID`에서 `str`로 되돌린 것은 계약(`type: string`)이 맞습니다.
  내부 조회 API 응답 모델도 `heymoa-server.v2-draft.openapi.yml`의 예시와 일치합니다.
- **`psycopg_url`**: `+psycopg` 방언 제거가 맞고 테스트가 양쪽을 봅니다.
  Alembic의 `include_object`가 `checkpoint*`를 이미 배제하고 있어 충돌하지 않습니다.
- **레이어**: `lint-imports` 2계약 KEPT. `infrastructure → presentation` 없이
  도메인 이벤트 + 매퍼로 끊은 모양이 분석 쪽과 같습니다.

## 확인 못 한 것

- 리뷰 뒤에 들어온 `tests/e2e/test_analyses.py` ·
  `tests/integration/test_analyses_idempotency.py`의 `openai_api_key="sk-test"` 수정은
  **확인 못 했습니다.** 다만 원인 진단은 코드와 맞습니다 — `app.py:62`의
  `app.state.chat_model_override or build_chat_model(settings)`가 lifespan에서
  무조건 `ChatOpenAI`를 만들고, `llm.py`가 `openai_api_key`가 비면 `api_key=None`을
  넘겨서 기동이 죽습니다. 위 지적 2번(기동이 새 의존에 묶였다)과 같은 뿌리입니다.
  키를 테스트마다 넣는 대신 채팅 모델 생성을 첫 요청으로 미루면 둘이 같이 없어집니다.
- 실제 heymoa-server·실제 OpenAI를 붙인 경로는 **확인 못 했습니다.** E2E를 만들지
  않기로 한 결정(`decisions.md`)에 동의하지만, 그래서 `X-Internal-Token` 실제 인증과
  `ChatOpenAI` 델타 분해는 아직 아무도 안 봤습니다.
- 다중 인스턴스에서의 `chatId` 잠금·`setup()` 경합은 단일 인스턴스 전제라
  **확인 못 했습니다.** `ponytail:` 주석과 되돌리는 조건이 적혀 있어 지금은 그대로 둡니다.
