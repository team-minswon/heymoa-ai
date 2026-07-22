# 채팅 루프 — SSE · checkpointer · profile · 이벤트 매핑

이슈: APP-76 (상위 [챗봇 agent 설계](../APP-102-chat-agent/spec.md))

상위 설계는 여섯 이음매를 다 그려놨습니다. **이 문서는 그중 지금 붙일 상대가 있는 것만
골라 좁힙니다.** 도구·승인·임베딩은 여기서 만들지 않습니다 — 발행할 곳도 부를 상대도 없어서
만들면 죽은 코드가 됩니다.

## 무엇을 만드나

```mermaid
flowchart LR
    S["heymoa-server"] -->|"POST …/messages"| E["엔드포인트<br/>`api/agent_chats.py`"]
    E --> U["`SendChatMessage`<br/>use case"]
    U --> A["`LangGraphChatAgent`<br/>노드 하나 + checkpointer"]
    A -->|"매 턴"| C["`ContextClient`<br/>server 내부 조회 API"]
    A --> P[("checkpoint<br/>heymoa_ai DB")]
    U -->|"도메인 이벤트"| M["매퍼"]
    M -->|"SSE 4종"| S
```

| 만드는 것 | 안 만드는 것 | 왜 |
|---|---|---|
| `note` · `workspace` profile | `meeting` profile | 공유 챗봇(APP-105)이 아직 안 옵니다 |
| `message_start`·`token`·`message_end`·`error` | 도구·승인 이벤트 4종 | 발행할 곳이 없습니다 (APP-108·APP-79) |
| 노드 하나짜리 그래프 | tools 루프 edge | 바인딩할 도구가 없습니다 |
| checkpointer로 멀티턴 | 승인 재개 | 부를 상대(APP-107)가 없습니다 |

## 이 이슈에서 갈리는 지점 여섯

상위 spec이 답을 안 준 자리입니다. 여기를 정하는 게 이 문서의 일입니다.

### ① DB URL을 그대로 넘기면 checkpointer가 안 붙습니다

**확인했습니다.** `Settings.database_url`은 SQLAlchemy 방언(`postgresql+psycopg://`)인데
psycopg는 그걸 못 읽습니다.

```
SA-style: ProgrammingError: missing "=" after "postgresql+psycopg://…" in connection info string
PG-style: OK
```

`+psycopg`를 떼는 함수 하나를 `infrastructure/db.py`에 둡니다. 설정을 둘로 늘리지 않습니다 —
같은 DB를 가리키는 값이 둘이면 반드시 갈라집니다.

### ② checkpoint 테이블은 lifespan에서 만듭니다

상위 spec은 "배포 파이프라인의 별도 스텝"이라고 적었습니다. **그 스텝이 아직 없습니다.**
없는 스텝에 기대면 기동은 되고 첫 요청에서 죽습니다.

`await checkpointer.setup()`을 lifespan에서 부릅니다. 멱등이고, LangGraph가
`checkpoint_migrations` 테이블로 자기 버전을 관리합니다. Alembic은 이미
`include_object`로 `checkpoint*`를 배제하고 있어서 충돌하지 않습니다.

```python
# ponytail: 단일 인스턴스 전제입니다. 인스턴스가 둘 이상이면 배포 스텝으로 옮깁니다
```

### ③ 스트림 모드는 `messages` 하나만 씁니다

**확인했습니다.** 노드가 `ainvoke`를 불러도 `stream_mode="messages"`는 토큰 단위로 흘립니다 —
노드 안에서 `astream`을 쓸 필요가 없습니다.

`message_end.content`는 흘린 델타를 이어붙여 만듭니다. `updates` 모드를 같이 켜서
최종 메시지를 다시 받을 수도 있지만, 그러면 같은 텍스트가 두 경로로 들어와서
둘이 어긋날 때 어느 쪽이 맞는지 정할 근거가 없습니다.

> 도구가 붙으면 중간 LLM 호출의 델타도 이 모드로 섞여 들어옵니다. 그때 필터가 필요합니다 —
> APP-108의 몫입니다.

### ④ 컨텍스트 클라이언트는 agent가 아니라 use case가 부릅니다… 가 아닙니다

**agent 노드 안에서 부릅니다.** 이유는 상위 spec ②와 같습니다 — use case가 부르면
그 결과를 그래프에 넘겨야 하고, 넘기는 경로는 state뿐이라 전사가 checkpoint에 실립니다.

대신 **실패 지점이 `message_start` 뒤로 밀립니다.** 헤더가 나간 뒤라 400을 못 돌려줍니다.
그래서 컨텍스트 조회 실패는 `error{code: CONTEXT_UNAVAILABLE}`로 나갑니다.

```mermaid
sequenceDiagram
    autonumber
    participant S as heymoa-server
    participant E as 엔드포인트
    participant G as agent 노드
    participant C as 내부 조회 API

    S->>E: POST …/messages
    E-->>S: 200 + message_start
    Note over E,S: 헤더가 이미 나갔습니다
    E->>G: astream(context=ChatContext)
    G->>C: GET …/context (X-Internal-Token)
    alt 200
        C-->>G: 전사 + 요약
        G-->>E: 토큰…
        E-->>S: token… → message_end
    else 실패
        C-->>G: 4xx · 5xx · 타임아웃
        E-->>S: error CONTEXT_UNAVAILABLE
    end
```

### ⑤ `chatKind`는 받되 쓰지 않습니다

계약에 `chatKind`가 들어왔습니다([docs#2](https://github.com/team-minswon/docs/pull/2), 병합됨).
`Wire`가 `extra="forbid"`라 **필드를 안 받으면 요청이 400으로 떨어집니다.** 그래서 받습니다.

profile은 이 이슈에서 `scope`로만 고릅니다. `(shared, note)`가 `meeting`으로 가는 것은
APP-79입니다. 지금 그 분기를 넣으면 갈 곳 없는 profile 키가 생깁니다.

| `chatKind` | `scope` | profile | 언제 |
|---|---|---|---|
| `personal` | `note` | `note` | 지금 |
| `personal` | `workspace` | `workspace` | 지금 |
| `shared` | `note` | `note` (임시) | APP-79에서 `meeting`으로 |

### ⑥ 같은 `chatId`에 동시 요청이 오면 막습니다

checkpoint를 두 실행이 같이 쓰면 대화가 뒤섞입니다. 공유 챗봇에는 server의 입력 잠금이
있지만 **개인 챗봇에는 없습니다.** `chatId`별 `asyncio.Lock` 하나로 막습니다.

`InProcessQueue`와 같은 제약(단일 인스턴스)이고 같은 방식으로 처리합니다.

---

## state에 무엇이 남나

이 이슈의 성공 기준이 여기 걸려 있습니다.

```python
class ChatState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    profile_key: str
```

| 무엇 | 어디 | 확인 |
|---|---|---|
| `messages` | state | checkpoint에 남습니다. 멀티턴의 근거입니다 |
| `profile_key` | state | 짧은 문자열입니다 |
| 전사·노트 목록 | **노드 안 로컬 변수** | checkpoint 행에 전사 문자열이 없음을 테스트로 assert |
| `toolCredentials` | **`runtime.context`** | 같은 테스트에서 토큰 문자열도 없음을 assert |
| `workspaceId` · `noteId` · `requestedBy` | `runtime.context` | 모델이 못 정합니다 |

`context=`가 실제 경로인 것을 확인했습니다 —
`astream(input, config=…, context=Ctx(…), stream_mode=…)`가 실측 시그니처입니다.

## 모듈 배치

```
domain/
  entities/chat.py            ChatTurnEvent 4종 (TurnStarted·TextDelta·TurnFinished·TurnFailed)
  ports/chat.py               ChatAgent Protocol
application/
  dto/chat.py                 ChatRequest (workspace_id·note_id·scope·credentials…)
  use_cases/send_chat_message.py   chatId 잠금 + 이벤트 중계
infrastructure/
  chat/graph.py               LangGraphChatAgent
  chat/profiles.py            AgentProfile · PROFILES
  chat/context.py             ContextStrategy · WholeNote · NoteIndex
  heymoa_server/context_client.py  내부 조회 API (X-Internal-Token)
presentation/
  api/agent_chats.py          POST …/messages
  schemas/agent_chats.py      AgentChatMessageRequest
  schemas/chat_events.py      UUID → str 수정
  mappers/chat_events.py      도메인 이벤트 → wire
```

**도메인 이벤트를 두는 이유는 레이어 계약 때문입니다.** `infrastructure`가
`presentation`을 import하면 `lint-imports`가 막습니다. 분석 쪽이
`AnalysisResult` → `SucceededCallback`으로 하는 것과 같은 모양입니다.

## 새 설정 둘

| 이름 | 기본값 | 없으면 |
|---|---|---|
| `HEYMOA_SERVER_BASE_URL` | `http://localhost:8080` | 컨텍스트를 못 당깁니다 |
| `INTERNAL_TOKEN` | `""` | server가 401을 돌려줍니다. `SecretStr`입니다 |

`SecretStr`인 이유는 `openai_api_key`와 같습니다 — 평문이면 `Settings`를 찍는 순간 샙니다.

## 테스트

| 무엇을 지키나 | 어떻게 |
|---|---|
| **checkpoint에 전사·토큰이 없습니다** | 실제 행을 `SELECT`해 두 문자열이 없음을 assert |
| **2턴이 이어집니다** | 같은 `chatId`로 두 번 보내고 두 번째 프롬프트에 첫 턴이 있는지 |
| **매 턴 컨텍스트를 다시 당깁니다** | 조회 API 호출 횟수 = 턴 수. 진행 중 회의 스냅숏 갱신의 근거입니다 |
| **`scope=note`가 즉답합니다** | 도구가 없으니 자동으로 참입니다. 노드 실행 1회 assert로 대신합니다 |
| 컨텍스트 실패가 `error`로 끝납니다 | 조회 API를 500으로 세워두고 이벤트 순서 assert |
| SSE 직렬화가 계약과 같습니다 | `to_sse` 출력 대조 |

LLM은 `GenericFakeChatModel`로 세웁니다 — 실측했고 토큰 단위로 흘립니다.
server 내부 조회 API는 `httpx.MockTransport`로 세웁니다.

**E2E는 만들지 않습니다.** 실제 heymoa-server를 띄울 수 없어서 통합 테스트가 상한입니다.

## 되돌리는 조건

| 결정 | 뒤집을 때 |
|---|---|
| `setup()`을 lifespan에서 | 인스턴스가 둘 이상이 되면 배포 스텝으로 |
| `stream_mode="messages"` 하나 | 도구가 붙어 중간 호출 델타가 섞이면 `updates`를 같이 켜서 필터 |
| `chatId` 잠금이 in-process | 인스턴스가 둘 이상이면 Redis 잠금으로 |
| `chatKind`를 무시 | APP-79에서 `meeting` profile과 함께 씁니다 |
