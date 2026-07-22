# 도구 레지스트리 + 노트 검색 도구 3종

이슈: APP-108 (상위 [챗봇 agent 설계](../APP-102-chat-agent/spec.md) ④)

APP-76이 노드 하나짜리 그래프를 놨고, APP-78이 임베딩을 쌓았습니다.
**이 이슈가 둘을 잇습니다** — 그래프에 도구 루프가 붙고, 검색이 임베딩을 씁니다.

## 확인한 것 셋

상위 spec이 이름만 적어둔 것들입니다. 전부 돌려서 봤습니다.

| 단정 | 실제 | 어떻게 확인했나 |
|---|---|---|
| `ToolRuntime`으로 워크스페이스를 숨긴다 | **맞습니다.** `langchain.tools.ToolRuntime`이고, `runtime` 인자는 `tool_call_schema`에서 빠져 **모델에게 안 보입니다** | `bind_tools` 결과의 JSON을 찍었습니다 |
| 도구가 붙으면 `stream_mode="messages"`에 중간 델타가 섞인다 | **섞입니다.** `tools` 노드의 `ToolMessage`까지 이 모드로 흘러나옵니다 | 도구 루프를 돌려 `node=tools`로 이벤트가 나오는 것을 봤습니다 |
| 그래서 필터가 필요하다 | **이미 있습니다.** APP-76의 `_text_of`가 `AIMessageChunk`가 아니면 `""`를 돌려줍니다 | `ToolMessage`를 직접 넣어 `''`가 나오는 것을 확인했습니다 |

세 번째가 이 이슈에서 가장 값이 나간 확인입니다. **APP-76 spec ③이 "APP-108의 몫"으로 미뤄둔 일이 이미 끝나 있었습니다.** 새로 만들 것이 없습니다 — 대신 **회귀 테스트로 못 박습니다.**

한 가지 함정은 남습니다. 가짜 모델로 도구 루프를 테스트할 수 없습니다.

```
GenericFakeChatModel → tool_calls가 스트리밍에서 사라집니다 (content만 재조립)
```

그래서 대본대로 답하는 `ScriptedChatModel`을 테스트에 만듭니다.

## 그래프가 어떻게 바뀌나

```mermaid
flowchart LR
    START(( )) --> A[agent]
    A -->|"도구 호출 있음"| T[tools]
    T --> A
    A -->|"없음"| E((END))
```

APP-76의 직선이 조건부 edge가 됩니다. 노드 하나가 둘이 됩니다.

## 이 이슈에서 갈리는 지점 다섯

### ① `ToolSpec`이 경계입니다

`kind`와 `credential`은 **이 이슈에서 안 쓰입니다.** 그래도 지금 긋습니다 —
나중에 넣으면 도구 셋을 다시 다 손대야 합니다.

```python
@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    kind: Literal["read", "write"]   # write면 APP-79의 승인 게이트가 걸립니다
    credential: str | None           # "linear" — 내부 도구는 None
    build: Callable[[ChatDeps], BaseTool]
```

**`build`가 함수인 이유**는 도구가 클라이언트·저장소를 물어야 하는데
`TOOLS`는 모듈 수준 상수라 그것들을 import 시점에 못 알기 때문입니다.

| 무엇을 추가할 때 | 고치는 곳 |
|---|---|
| 새 도구 | `TOOLS` 목록에 `ToolSpec` 하나 |
| 새 provider | `ToolSpec.credential`에 키 하나 |
| 승인이 필요한 도구 | `kind="write"` — APP-79가 나머지를 합니다 |

### ② 워크스페이스를 모델이 못 정하게 합니다

**이 이슈에서 가장 되돌리기 비싼 자리입니다.** `workspaceId`를 도구 인자로 만들면
모델이 값을 정할 수 있고, 그러면 남의 워크스페이스를 찍습니다.

```mermaid
flowchart TB
    M["모델"] -->|"query만"| T["도구 함수"]
    R["`runtime.context`<br/>ChatTurn"] -->|"workspace_id · note_id"| T
    T --> S["server API · pgvector"]
    M -.->|"**닿지 않습니다**"| R
```

`runtime: ToolRuntime[ChatContext]` 인자는 `tool_call_schema`에서 빠집니다 —
실제로 `bind_tools` 출력에 안 들어가는 것을 확인했습니다.

### ③ 검색의 워크스페이스 경계 — `note_id IN (…)`

`transcript_embeddings`에 `workspace_id` 컬럼이 없습니다 (APP-78 결정).
그래서 **검색 전에 워크스페이스의 노트 목록을 받아 그 안에서만 찾습니다.**

```mermaid
sequenceDiagram
    autonumber
    participant M as 모델
    participant T as transcripts.search
    participant S as heymoa-server
    participant D as pgvector

    M->>T: query="결제 모듈 리팩터링"
    Note over T: workspace_id는 runtime.context에서<br/>모델이 못 정합니다
    T->>S: GET /workspaces/{id}/notes
    S-->>T: 이 워크스페이스의 note_id 목록
    T->>D: ORDER BY embedding <=> :q WHERE note_id IN (…)
    D-->>T: 상위 k개 (본문 · 시각)
    T-->>M: 결과
```

노트 목록을 매번 다시 받는 것이 왕복 하나를 더합니다. 캐시하지 않습니다 —
회의 중에 노트가 늘어나고, 캐시가 stale이면 방금 끝난 회의가 검색에서 빠집니다.

**워크스페이스에 노트가 없으면 DB를 아예 안 칩니다.** 왕복 하나를 아끼는 것이고,
안 막아도 터지지는 않습니다 — SQLAlchemy가 `IN (NULL) AND (1 != 1)`로 컴파일합니다.

### ④ 어떤 도구를 어느 profile에 붙이나

| 도구 | `note` | `workspace` | 왜 |
|---|---|---|---|
| `notes.list` | ✗ | ✓ | `note`는 이미 그 노트를 통째로 갖고 있습니다 |
| `notes.read` | ✗ | ✓ | 같습니다 |
| `transcripts.search` | ✗ | ✓ | 같습니다 |

**`note` profile은 도구가 없습니다.** 기획의 "즉답"이 그것이고, APP-76의
성공 기준에도 들어 있습니다. profile에 `tools: bool` 하나를 더합니다.

### ⑤ 바인딩과 실행이 같은 집합을 봅니다

**`ToolNode`에 도구를 통째로 달면 안 됩니다.** 모델이 바인딩 안 된 이름을 불러도 실행되고,
`ToolNode`는 이름이 틀리면 **등록된 도구 목록 전체를 에러 메시지로 알려줍니다** —
이름 하나만 지어내면 나머지를 다 알아냅니다.

턴마다 `ToolNode`를 새로 만들어 `bind_tools`와 같은 집합을 답니다.
**APP-79의 승인 게이트가 여기 걸려야 합니다** — `bind_tools` 단계에 걸면 그대로 우회됩니다.

### ⑥ 연동 안 된 도구는 모델에게 안 보입니다

```mermaid
flowchart LR
    R["TOOLS 전체"] --> F1{"credential이<br/>None인가"}
    F1 -->|"예 (내부 도구)"| F2{"profile이<br/>도구를 쓰나"}
    F1 -->|"아니오"| F3{"toolCredentials에<br/>그 키가 있나"}
    F3 -->|"있음"| F2
    F3 -->|"없음"| X["바인딩 안 함"]
    F2 -->|"예"| B["bind_tools"]
    F2 -->|"아니오"| X
```

없는 도구를 부르고 실패하는 것보다 아예 안 보이는 게 낫습니다.
이 이슈에는 `credential`이 있는 도구가 아직 없어서 **이 분기는 APP-79에서 처음 값을 갖습니다.**
그래도 지금 만듭니다 — 테스트로는 지금 검증할 수 있습니다.

## 도구 셋

| 이름 | 인자 (모델이 정함) | context에서 (모델이 못 정함) | 돌려주는 것 |
|---|---|---|---|
| `notes.list` | — | `workspace_id` | 노트 목록 (id·제목·날짜·상태·요약 유무) |
| `notes.read` | `note_id` | — | 그 노트 전사 + 요약 |
| `transcripts.search` | `query`, `limit` | `workspace_id` | 상위 청크 (본문·`note_id`·시각) |

`notes.read`의 `note_id`는 **모델이 정합니다.** `notes.list`나 `search` 결과에서 골라야 해서
그렇습니다. **경계는 우리가 겁니다** — 목록을 받아 그 안에 있는지 봅니다.

> 처음에는 "server가 404를 준다"고 적었는데 **없는 방어선이었습니다.** 계약의
> `getInternalNoteContext`는 파라미터가 `noteId`와 내부 토큰 둘뿐이라 **server는 호출자
> 워크스페이스를 모릅니다.** 404는 "그 노트가 없다"일 뿐입니다. 리뷰에서 실제로 태워
> 남의 전사가 프롬프트에 실리는 것을 확인하고 고쳤습니다.

## 모듈 배치

```
infrastructure/chat/tools/registry.py   ToolSpec · TOOLS · tools_for
infrastructure/chat/tools/notes.py      notes.list · notes.read
infrastructure/chat/tools/search.py     transcripts.search
infrastructure/chat/graph.py            tools 노드 + 조건부 edge
infrastructure/chat/profiles.py         AgentProfile.tools
infrastructure/store/embeddings.py      search() 추가
```

## 테스트

| 무엇을 지키나 | 어떻게 |
|---|---|
| **다른 워크스페이스 노트가 안 잡힙니다** | 두 워크스페이스에 임베딩을 심고 검색 |
| **모델이 workspace_id를 못 정합니다** | `bind_tools` 출력에 그 필드가 없음을 assert |
| **`note` profile은 도구를 안 붙입니다** | 바인딩 목록이 비었는지 |
| **연동 안 된 provider의 도구가 안 보입니다** | `credential`이 있는 가짜 `ToolSpec`으로 |
| **도구 출력이 토큰으로 안 샙니다** | 도구 루프를 태우고 `token` 이벤트에 도구 결과가 없는지 |
| "검색 → 읽기 → 답변"이 이어집니다 | `ScriptedChatModel`로 2턴 도구 루프 |

## 되돌리는 조건

| 결정 | 뒤집을 때 |
|---|---|
| `recursion_limit` 12 | 도구 왕복 다섯 번으로 부족해지면 올립니다. **기본값은 25가 아니라 10007입니다** |
| `note_id IN (…)` 필터 | 노트가 수백 개를 넘으면 `CreateAnalysisRequest`에 `workspaceId`를 넣고 컬럼으로 |
| 노트 목록을 매번 다시 받음 | 왕복이 병목으로 관측되면 짧은 TTL 캐시 |
| `notes.read` 경계를 우리가 검사 | server가 워크스페이스를 받게 계약을 고치면 우리 검사를 뺍니다 |
| 도구를 직접 정의 | 도구가 15개를 넘거나 provider가 셋을 넘으면 MCP 어댑터로 |
