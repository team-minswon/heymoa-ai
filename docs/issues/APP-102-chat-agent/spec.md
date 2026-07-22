# 챗봇 agent 설계

이슈: APP-102 (하위 APP-76 · APP-108 · APP-79 · APP-78)

## 목적

**챗봇을 만드는 게 아니라 챗봇이 자랄 구조를 만듭니다.** 기능 여섯 개가 아니라
이음매 여섯 개를 정하는 문서입니다. 판단이 갈리면 **"새 agent·새 도구·새 이벤트를
추가할 때 어디를 고치게 되는가"**로 자릅니다. 두 곳 이상 고쳐야 하면 설계가 틀린 것입니다.

분석 파이프라인(APP-96)은 한 번 돌고 끝나는 실행이라 구조가 필요 없었습니다.
채팅은 다릅니다 — 도구 호출, 승인 후 재개, 검색, 멀티턴 상태가 매 턴 얽힙니다.

## 실측 — 지금 있는 것

단정하지 않고 확인한 것만 적습니다 (2026-07-23, `origin/dev` · `origin/main` 기준).

| 어디 | 무엇 | 확인 |
|---|---|---|
| heymoa-server | 개인 챗봇 요청이 **이미 우리에게 옵니다** | APP-106 Done, `AgentChatSseClient` |
| heymoa-server | `toolCredentials`가 워크스페이스 토큰으로 채워져 옵니다 | APP-104 Done, `ToolCredentialsHandler.buildForWorkspace` |
| heymoa-server | 내부 조회 API 2경로 | APP-121 Done |
| heymoa-server | **`X-Internal-Token`이 이미 필수입니다** | `InternalAgentContextController` — APP-122는 나머지 경로 확장 |
| heymoa-server | 공유 챗봇 | APP-105 **In Progress** — 아직 안 옵니다 |
| heymoa-server | 승인 중계 | APP-107 **Todo** — 재개를 부를 상대가 없습니다 |
| heymoa-ai | SSE 이벤트 6종 스키마 | `presentation/schemas/chat_events.py` (승인 2종 없음) |
| heymoa-ai | `pgvector` 확장 | 마이그레이션 `0001`에서 설치됨, 쓰는 테이블 없음 |

**서버가 우리에게 보내는 것** (`AgentChatMessageApiRequest.kt` 실측):

```kotlin
data class AgentChatMessageApiRequest(
    val message: String, val scope: String, val workspaceId: String,
    val noteId: String?, val requestedBy: String,
    val toolCredentials: Map<String, String>,
)
```

**서버 내부 조회 API가 돌려주는 것** (실측):

- 봉투는 `{success, data, error}` — `AppResponse.success(...)`
- 노트 컨텍스트: `{noteId, title, meetingStatus, transcript: [{text, startMs}], analysis: {overview, actionItems, insights} | null}`
- **전사에 `endMs`도 `speaker`도 없습니다.** 계약(`heymoa-ai.openapi.yml`)의 `TranscriptSegment`와 다릅니다 — 그건 분석용 payload고 이건 조회 응답입니다

## 여섯 이음매

```mermaid
flowchart TB
    subgraph 요청["요청 한 번"]
        A["① agent 구성<br/>profile 선택"]
        B["③ 컨텍스트 전략<br/>무엇을 읽어 넣나"]
        C["④ 도구<br/>ToolSpec 레지스트리"]
        D["⑤ 외부 인가<br/>toolCredentials 경로"]
        E["⑥ 승인<br/>interrupt · 재개"]
        F["② 이벤트화<br/>내부 사건 → SSE"]
    end
    A --> B --> C --> D --> E
    B -.발생.-> F
    C -.발생.-> F
    E -.발생.-> F
```

각 이음매는 **고칠 자리가 한 곳**이어야 합니다. 아래가 그 한 곳입니다.

| 이음매 | 새것을 추가할 때 고치는 곳 |
|---|---|
| agent 구성 | `PROFILES` 딕셔너리에 항목 하나 |
| 컨텍스트 전략 | `ContextStrategy` 구현 하나 |
| 도구 | `ToolSpec` 선언 하나 |
| 외부 인가 | `ToolSpec.credential` 키 하나 |
| 승인 | 없음 — `ToolSpec.kind`가 `write`면 자동으로 걸립니다 |
| 이벤트화 | 도메인 이벤트 하나 + 매핑 표 한 줄 |

---

## ① agent 구성 — profile은 데이터입니다

agent는 **하나**입니다. 그래프도 하나입니다. 다른 것은 시스템 프롬프트와 초기 컨텍스트뿐이라
그걸 그래프로 표현하면 같은 함수의 사본이 세 개 생깁니다.

```python
@dataclass(frozen=True, slots=True)
class AgentProfile:
    key: str
    instruction: str            # 시스템 프롬프트 본체
    context: ContextStrategy    # 무엇을 읽어 넣나
    excludes_current_note: bool # 검색에서 현재 노트를 빼나
```

| profile | 언제 오나 | 초기 컨텍스트 | 성격 |
|---|---|---|---|
| `meeting` | 공유 챗봇 (`shared` + `note`) | 현재 노트 전사, **매 턴 최신** | 회의 진행 보조 — 논의 정리, 액션아이템, 결정 박제 |
| `note` | 개인 챗봇, 노트에서 열음 | 그 노트 전사 + 요약 통째 | 조사·질의 |
| `workspace` | 개인 챗봇, 워크스페이스에서 열음 | 노트 목록 인덱스 | 조사·검색 |

**도구는 셋 다 같은 레지스트리를 씁니다.** `meeting`만 `excludes_current_note=True`인데,
이미 전사를 통째로 들고 있어서 검색으로 다시 가져오면 컨텍스트가 중복되기 때문입니다.
이 필터는 도구 인자가 아니라 `runtime.context`에 있습니다 — 모델이 뒤집을 수 없어야 합니다.

### profile을 어떻게 유도하나

`scope`만으로는 `meeting`과 `note`를 못 가릅니다. **둘 다 `scope=note`로 옵니다.**
기획 §3.2가 "진행 중인 회의에 대한 개인 챗봇 질문도 가능하다"고 명시해서
`meetingStatus`로 대신 가를 수도 없습니다.

그래서 계약에 `chatKind`를 추가합니다 (아래 [계약 변경](#계약-변경)).

```mermaid
flowchart LR
    R["요청<br/>chatKind · scope"] --> D{chatKind}
    D -->|shared| M["profile: meeting"]
    D -->|personal| S{scope}
    S -->|note| N["profile: note"]
    S -->|workspace| W["profile: workspace"]
```

`chatKind`는 **서버가 아는 사실**(공유 챗봇인가 개인 챗봇인가)이지 우리 profile 이름이 아닙니다.
서버가 `meeting`이라는 단어를 알 필요는 없습니다. 결합을 여기서 끊습니다.

---

## ② 그래프와 상태

노드는 하나입니다. 도구 루프만 붙습니다.

```mermaid
flowchart LR
    START(( )) --> A[agent]
    A -->|도구 호출 있음| T[tools]
    T --> A
    A -->|없음| E((END))
```

### state에 무엇이 남나 — 이게 이 설계의 급소입니다

`AsyncPostgresSaver`가 state를 통째로 checkpoint 테이블에 씁니다.
**전사가 state에 들어가면 회의 녹취가 DB에 중복 적재되고, `toolCredentials`가
들어가면 비밀이 영속화됩니다** (CLAUDE.md 규칙 3).

컨텍스트 조립을 별도 노드로 빼면 그 반환값이 state가 됩니다. 그래서 안 뺍니다.

```python
async def agent(state: ChatState, runtime: Runtime[ChatContext], config):
    profile = PROFILES[state["profile_key"]]
    system = await profile.context.assemble(runtime.context)  # 로컬 변수로만 존재합니다
    model = MODEL.bind_tools(tools_for(profile, runtime.context))
    reply = await model.ainvoke([SystemMessage(system), *state["messages"]], config)
    return {"messages": [reply]}                               # 이것만 checkpoint에 남습니다
```

| 무엇 | 어디 | 왜 |
|---|---|---|
| `messages` | state | 멀티턴에 필요합니다. 이게 checkpoint의 존재 이유입니다 |
| `profile_key` | state | 짧은 문자열입니다. 도구 루프가 돌아왔을 때 다시 필요합니다 |
| 전사·노트 목록 | **로컬 변수** | 매 턴 새로 읽습니다. 진행 중 회의의 최신 스냅숏이 공짜로 반영됩니다 |
| `toolCredentials` | **`runtime.context`** | `configurable`에 넣으면 `get_checkpoint_metadata`가 스칼라를 전부 복사해 영속화합니다 |
| `workspaceId` · `noteId` | `runtime.context` | 모델이 못 정합니다. 워크스페이스 경계가 여기서 강제됩니다 |

**`toolCredentials`를 `configurable`에 넣지 않는 것이 규칙 3입니다.** context7으로 확인한
`context_schema` + `runtime.context`가 정확히 그 경로입니다.

---

## ③ 컨텍스트 전략

```python
class ContextStrategy(Protocol):
    async def assemble(self, ctx: ChatContext) -> str: ...
```

| 구현 | 무엇을 읽나 | 쓰는 profile |
|---|---|---|
| `WholeNote` | `GET /internal/v1/notes/{noteId}/context` | `meeting` · `note` |
| `NoteIndex` | `GET /internal/v1/workspaces/{id}/notes` | `workspace` |

`WholeNote`는 `analysis`가 `null`일 수 있습니다 (회의 진행 중엔 요약이 없습니다).
그때는 전사만 넣고 "이 회의는 아직 진행 중이라 요약이 없습니다"를 프롬프트에 적습니다.

프롬프트 조립은 **캐시가 걸리는 순서**로 합니다. `CachedPrompt`가 이미 그 규칙을 갖고 있습니다 —
prefix가 먼저 와야 OpenAI가 앞에서부터 일치 구간을 잡습니다.

```
[고정 instruction] → [전사·목록] → [턴별 지시]
```

진행 중 회의는 전사가 매 턴 늘어나서 캐시가 뒷부분에서 깨집니다. 앞부분은 살아남습니다.

---

## ④ 도구 — ToolSpec이 경계입니다

도구는 **직접 정의**합니다. MVP 도구가 다섯 개 안팎이라 MCP 런타임을 세우는 비용이 크고,
MCP는 조회/쓰기 분류를 안 줘서 승인 게이트가 이름 문자열 매칭에 의존하게 됩니다.

대신 **`ToolSpec`이라는 경계를 지금 긋습니다.** 나중에 MCP는 "ToolSpec을 생성하는
어댑터" 구현 하나로 붙습니다 — `docs/roadmap.md`의 Bedrock 어댑터와 같은 패턴입니다.

```python
@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str                       # "linear.create_issue"
    kind: Literal["read", "write"]  # write면 승인 게이트가 자동으로 걸립니다
    credential: str | None          # "linear" — toolCredentials의 키. 내부 도구는 None
    build: Callable[[ChatContext], BaseTool]
```

| 도구 | kind | credential | 무엇 |
|---|---|---|---|
| `notes.list` | read | — | 워크스페이스 노트 목록 (제목·날짜·상태·요약 유무) |
| `notes.read` | read | — | 특정 노트 전사 + 요약 통째 |
| `transcripts.search` | read | — | 전사 시맨틱 검색 (pgvector) |
| `linear.search_issues` | read | `linear` | 이슈 검색 |
| `linear.create_issue` | **write** | `linear` | 이슈 생성 |
| `github.create_issue` | **write** | `github` | 이슈 생성 |

**연동 안 된 도구는 바인딩하지 않습니다.** `ToolSpec.credential`이 `toolCredentials`에
없으면 모델에게 아예 안 보입니다. 없는 도구를 부르고 실패하는 것보다 낫습니다.

```mermaid
flowchart LR
    R["ToolSpec 전체"] --> F1{credential이<br/>toolCredentials에<br/>있나}
    F1 -->|없음| X["바인딩 안 함"]
    F1 -->|있음 · None| F2{profile이<br/>허용하나}
    F2 -->|예| B["bind_tools"]
    F2 -->|아니오| X
```

---

## ⑤ 외부 인가

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant A as agent 노드
    participant T as 도구
    participant E as Linear API

    S->>A: toolCredentials (단기 토큰)
    Note over A: runtime.context에만 담습니다<br/>state 금지 · configurable 금지
    A->>T: ToolRuntime[ChatContext]
    T->>T: ctx.credentials["linear"]
    T->>E: Authorization: Bearer …
    E-->>T: 결과 또는 401
```

| 규칙 | 강제 |
|---|---|
| state·checkpoint에 안 들어갑니다 | checkpoint 행을 읽어 토큰 문자열이 없음을 확인하는 테스트 |
| 로그에 안 나옵니다 | 마스킹 후에만 로깅합니다. `docs/roadmap.md`의 "로그 마스킹" 트리거가 지금입니다 |
| 요청 스코프에만 삽니다 | `runtime.context`는 실행마다 새로 만들어집니다 |

**도구 401은 스트림을 끊지 않습니다.** `tool_call_result{status: error}`로 내보내고
agent가 실패를 반영해 답을 이어갑니다. 다음 요청에 서버가 새 토큰을 주면 자연 복구됩니다.

---

## ⑥ 승인 — 두 요청에 걸친 interrupt

`ToolSpec.kind == "write"`면 도구가 실행 전에 `interrupt()`를 부릅니다.
**승인은 다른 HTTP 요청으로 오는데 SSE 스트림은 첫 요청이 붙들고 있습니다.**

```mermaid
sequenceDiagram
    autonumber
    participant S as heymoa-server
    participant M as POST …/messages<br/>(SSE 열림)
    participant G as LangGraph
    participant P as 승인 레지스트리
    participant V as POST …/approvals/{id}

    S->>M: 메시지
    M->>G: astream
    G-->>M: interrupted (승인 필요)
    M-->>S: tool_approval_request {approvalId, tool, summary}
    M->>P: await Future[approvalId]
    Note over M,P: 스트림은 열린 채 대기<br/>타임아웃 있음

    S->>V: 승인/거절
    V->>P: Future 해소
    V-->>S: 204

    P-->>M: decision
    M-->>S: tool_approval_resolved
    M->>G: astream(Command(resume=decision))
    G-->>M: 도구 실행 → 결과
    M-->>S: tool_call_result → token… → message_end
```

### 제약을 정직하게 적습니다

**승인 레지스트리는 같은 프로세스 안에 있어야 합니다.** 두 요청이 다른 인스턴스로 가면
승인이 영원히 안 옵니다. `InProcessQueue`가 정확히 같은 제약을 갖고 있고 같은 방식
(port 뒤에 숨김)으로 처리돼 있으니 선례를 따릅니다.

```python
# ponytail: 단일 인스턴스 전제입니다. 다중 인스턴스로 가면 Redis pub/sub 구현으로 교체합니다
```

| 경우 | 결과 |
|---|---|
| APPROVED | 도구 실행 → `tool_call_result` → 스트림 계속 |
| REJECTED | 도구 미실행 → agent가 거절을 반영 → **`message_end`로 정상 종료** |
| 타임아웃 만료 | REJECTED와 같습니다. `error`가 아닙니다 — 계약이 그렇게 정했습니다 |
| 없는 approvalId | 404 |

**같은 `chatId`로 동시에 astream이 돌면 안 됩니다.** checkpoint를 두 실행이 같이 쓰면 깨집니다.
`chatId`별 asyncio 락으로 막습니다. 서버의 공유 챗봇 입력 잠금이 대부분 막아주지만
개인 챗봇에는 그 잠금이 없습니다.

---

## ⑦ 이벤트화

레이어 규칙 때문에 매핑이 두 단입니다. `domain/ports/chat.py`의 `ChatAgent`가
presentation 스키마를 yield할 수 없습니다 — 의존이 바깥으로 흐릅니다.
분석 쪽이 `AnalysisResult` → `SucceededCallback`으로 하는 것과 같은 모양입니다.

```mermaid
flowchart LR
    G["LangGraph 스트림"] --> D["도메인 이벤트<br/>domain/entities/chat.py"]
    D --> W["wire 스키마<br/>presentation/schemas/chat_events.py"]
    W --> SSE["text/event-stream"]
```

| 출처 | 도메인 이벤트 | wire (SSE) |
|---|---|---|
| 스트림 시작 | `TurnStarted` | `message_start` |
| `stream_mode="messages"` | `TextDelta` | `token` |
| `stream_mode="updates"` 도구 시작 | `ToolStarted` | `tool_call_start` |
| `stream.interrupts` | `ApprovalRequested` | `tool_approval_request` |
| 승인 레지스트리 해소 | `ApprovalResolved` | `tool_approval_resolved` |
| 도구 반환 | `ToolFinished` | `tool_call_result` |
| 정상 종료 | `TurnFinished` | `message_end` |
| 예외 | `TurnFailed` | `error` |

스트림 모드는 둘을 같이 씁니다: `astream(..., stream_mode=["messages", "updates"], version="v2")`.

### 지금 있는 버그

`chat_events.py`의 `chatId`·`messageId`가 `UUID`인데 **실제 값은 13자 TSID**(`0K9GVJT2C4Q2A`)입니다.
계약도 `type: string`이고 서버도 13자 TSID를 보냅니다. 지금 구현하면 첫 요청에서 파싱이 터집니다.
`str`로 고칩니다.

---

## ⑧ 임베딩

MVP에 포함합니다. **기획 v2 §4의 "임베딩 보류"를 뒤집습니다** — 근거와 되돌리는 조건은
ADR로 남깁니다. GraphRAG(neo4j)는 제외합니다.

요약 인덱스(`notes.list`)와 벡터 검색(`transcripts.search`)을 **둘 다 도구로 두고
agent가 고릅니다.** 질문 유형이 갈리기 때문입니다.

| 질문 | 무엇이 잡나 |
|---|---|
| "지난주 회의 뭐 있었어?" | 요약 인덱스입니다. 벡터는 메타 질문을 못 잡습니다 |
| "결제 모듈 리팩터링 얘기 언제 나왔어?" | 벡터 검색입니다 |

### 적재는 분석 파이프라인에서

`POST /internal/v1/analyses`가 이미 전사 전체를 payload로 받습니다.
새 API도 새 server 이슈도 필요 없습니다.

```mermaid
flowchart LR
    START(( )) --> O[generate-overview]
    START --> A[generate-action-items]
    START --> I[generate-insights]
    START --> E["embed-transcript<br/>(추가)"]
    O --> END(( ))
    A --> END
    I --> END
    E --> END
```

**임베딩 실패가 분석 callback을 죽이면 안 됩니다.** 요약이 본체고 임베딩은 부산물인데
노드가 예외를 올리면 그래프 전체가 `FAILED` callback을 쏩니다. 노드 안에서 삼키고
로그만 남깁니다. 재적재 경로는 실제로 빠진 노트가 생기면 만듭니다 (`ponytail:` 주석으로 천장 표시).

대가가 있습니다. **진행 중인 회의는 벡터 검색에 안 잡힙니다.** 단 그 노트는 `meeting`/`note`
profile에서 통째로 주입되므로 실질 손실이 작습니다.

### 테이블

세그먼트는 한 문장이라 그대로 임베딩하면 검색 품질이 안 나옵니다. 시간순 ~500토큰 윈도우로 묶습니다.

```mermaid
erDiagram
    transcript_embeddings {
        bigserial id PK
        varchar note_id "검색 필터. 인덱스"
        int chunk_index
        text text
        bigint start_ms
        vector embedding "1536 · text-embedding-3-small"
        timestamptz created_at
    }
```

| 왜 이렇게 | |
|---|---|
| `end_ms` 없음 | 서버 조회 응답에 없습니다. 분석 payload엔 있지만 두 경로가 갈리면 안 맞습니다 |
| `UNIQUE (note_id, chunk_index)` | 재분석 시 `note_id` DELETE 후 INSERT로 멱등입니다 |
| `workspace_id` 없음 | `CreateAnalysisRequest`에 없습니다. 대신 `notes.list` 결과로 `note_id IN (…)` 필터를 겁니다 |
| HNSW 인덱스 | 데이터가 적어 빌드가 사실상 공짜입니다. 나중에 넣으면 락이 걸립니다 |

**워크스페이스 경계를 `note_id IN (…)`로 거는 게 핵심입니다.** 시스템 컨텍스트에
이미 노트 목록을 깔아두므로 왕복이 늘지 않습니다. 노트가 수백 개를 넘으면
`CreateAnalysisRequest`에 `workspaceId`를 추가합니다.

마이그레이션은 `0003` 하나입니다. `pgvector` 확장은 `0001`에 이미 있습니다.

---

## 에러 경계

계약이 이미 갈라놨습니다. **도구 실패는 스트림이 계속되고, 치명 오류만 스트림이 끝납니다.**

```mermaid
flowchart TB
    A[요청] --> MS[message_start]
    MS --> L{무엇이 실패했나}
    L -->|LLM 장애| E1["error LLM_PROVIDER_ERROR<br/>스트림 종료"]
    L -->|컨텍스트 조회 실패| E2["error CONTEXT_UNAVAILABLE<br/>스트림 종료"]
    L -->|도구 401·오류| E3["tool_call_result status=error<br/>스트림 계속"]
    L -->|승인 타임아웃| E4["tool_approval_resolved REJECTED<br/>message_end로 정상 종료"]
```

컨텍스트 조회가 `agent` 노드 안에서 일어나므로 실패 시점이 항상 `message_start` 뒤입니다.
헤더가 나간 뒤에 400을 못 돌려주는 문제가 자연히 사라집니다.

`error`로 끝나면 서버는 부분 스트리밍된 응답을 저장하지 않습니다 (tee 대상 아님).

---

## 모듈 배치

의존은 안쪽으로만 흐릅니다. `uv run lint-imports`가 강제합니다.

```
domain/
  entities/chat.py            도메인 이벤트 8종
  ports/chat.py               ChatAgent · ApprovalRegistry
application/
  dto/chat.py                 ChatRequest · ApprovalDecision
  use_cases/send_chat_message.py
  use_cases/resolve_approval.py
infrastructure/
  chat/graph.py               LangGraphChatAgent
  chat/profiles.py            AgentProfile · PROFILES
  chat/context.py             ContextStrategy · WholeNote · NoteIndex
  chat/tools/registry.py      ToolSpec · TOOLS
  chat/tools/notes.py         notes.list · notes.read
  chat/tools/search.py        transcripts.search
  chat/tools/linear.py        linear.*
  chat/tools/github.py        github.*
  chat/approval.py            InProcessApprovalRegistry
  chat/embedding.py           청킹 + 임베딩
  heymoa_server/context_client.py   내부 조회 API (X-Internal-Token)
  store/embeddings.py         PgEmbeddingStore
presentation/
  api/agent_chats.py          POST …/messages · POST …/approvals/{id}
  schemas/chat_events.py      wire 8종 (승인 2종 추가, UUID→str 수정)
  mappers/chat_events.py      도메인 이벤트 → wire
```

의존 추가는 `langgraph-checkpoint-postgres==3.1.0` (+ `psycopg-pool`) 두 개뿐입니다.

**checkpoint 테이블은 Alembic으로 감싸지 않습니다.** LangGraph가 `checkpoint_migrations`로
자기 버전을 관리해서 두 시스템이 같은 테이블을 건드리면 충돌합니다.
`migrations/env.py`의 `include_object`가 이미 `checkpoint*`를 배제하고 있습니다.
배포 파이프라인의 별도 스텝에서 `checkpointer.setup()`으로 만듭니다.

---

## 테스트

넷이 이 설계의 진짜 검증점입니다. 나머지는 보조입니다.

| 무엇을 지키나 | 어떻게 |
|---|---|
| **checkpoint에 전사·토큰이 없습니다** | 실제 행을 읽어 전사 문자열과 토큰 문자열이 없음을 assert |
| **워크스페이스 경계를 안 넘습니다** | 다른 워크스페이스 노트를 심고 `transcripts.search`가 안 잡는지 |
| **`note` profile은 도구를 안 부릅니다** | 도구 호출 0회 assert. 기획의 "즉답"이 지켜지는지 |
| **write 도구는 승인 전에 실행 안 됩니다** | 승인 없이 스트림을 끝내고 외부 호출 0회 assert |

보조로는 SSE 직렬화가 계약과 맞는지, 재분석 시 임베딩이 중복되지 않는지,
도구 401이 스트림을 안 끊는지, 승인 타임아웃이 `message_end`로 끝나는지를 봅니다.

**테스트는 두 번 돌립니다.** `TEST_DATABASE_URL`로 DB를 재사용하면 지난 실행이 남긴
행 때문에 두 번째부터 깨지는 게 있습니다. checkpoint 테이블이 특히 그렇습니다.

---

## 계약 변경

`../docs`의 `contracts/`를 고칩니다. **전부 추가·optional이라 하위 호환이 깨지지 않습니다.**

| 파일 | 무엇 | 왜 |
|---|---|---|
| `heymoa-ai.openapi.yml` | `AgentChatMessageRequest.chatKind: personal \| shared` 추가 | `scope`만으로는 `meeting`과 `note`를 못 가릅니다 |
| `heymoa-ai.openapi.yml` | 내부 조회 API 호출 시 `X-Internal-Token` 명시 | 서버가 이미 강제하고 있는데 계약에 없습니다 |

`chatKind`는 **optional로 넣고 기본값을 `personal`로 둡니다.** 서버(APP-105)가
공유 챗봇을 붙이기 전까지 개인 챗봇만 오기 때문입니다. 필수로 하면 지금 도는 요청이 깨집니다.

APP-105가 진행 중이라 **지금이 넣기 가장 싼 시점입니다.** 머지된 뒤엔 양쪽을 다 고쳐야 합니다.

---

## 구현 순서

`meeting` profile과 승인 흐름은 **지금 만들어도 붙일 상대가 없습니다** (APP-105 In Progress,
APP-107 Todo). 반면 `workspace`·`note` profile은 APP-106이 Done이라 만들자마자 E2E가 돕니다.

```mermaid
flowchart LR
    subgraph P1["1단 — 붙일 상대 있음"]
        direction TB
        C["계약 변경<br/>chatKind"] --> L["루프 + checkpointer<br/>profile · 이벤트"]
        L --> M["임베딩<br/>분석 그래프 + 0003"]
        M --> T["도구 레지스트리<br/>notes.* · search"]
    end
    subgraph P2["2단 — 상대 완료 후"]
        direction TB
        A["승인 interrupt<br/>meeting profile"] --> X["외부 도구<br/>linear · github"]
    end
    P1 --> P2
```

| 단 | 이슈 | 붙일 상대 |
|---|---|---|
| 1 | 계약 변경 (APP-128) | — |
| 1 | 루프 + checkpointer + profile + 이벤트 매핑 (APP-76) | APP-106 Done |
| 1 | 전사 임베딩 (APP-78) | 없음 (우리 안에서 끝납니다) |
| 1 | 도구 레지스트리 + 내부 검색 도구 (APP-108) | APP-121 Done · APP-78 |
| 2 | `meeting` profile + 승인 + 외부 도구 (APP-79) | APP-105 · APP-107 |

**`ToolSpec`·승인 레지스트리·이벤트 매핑의 설계는 1단에서 확정하고 구현만 2단으로 미룹니다.**
그래야 2단이 구조를 뜯지 않고 채우기만 합니다. 발행할 곳 없는 이벤트 스키마를
미리 만들지는 않습니다 — 그건 빈 껍데기입니다.

---

## 되돌리는 조건

| 결정 | 뒤집을 때 |
|---|---|
| 임베딩을 MVP에 포함 | 노트 수백 개 규모에서도 요약 인덱스만으로 충분하다고 관측되면 |
| 도구를 직접 정의 | 도구가 15개를 넘거나 provider가 셋을 넘으면 MCP 어댑터로 |
| 승인 레지스트리가 in-process | 인스턴스를 둘 이상 띄우면 Redis pub/sub으로 |
| profile이 데이터 | profile마다 그래프 모양이 실제로 달라지면 노드로 쪼갭니다 |
| `note_id IN (…)` 필터 | 노트가 수백 개를 넘으면 `CreateAnalysisRequest`에 `workspaceId` 추가 |
