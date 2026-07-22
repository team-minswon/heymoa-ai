# APP-108 리뷰

판정: **반려**

전부 명령으로 재현했습니다. 추측은 "추측"이라고 적었습니다.

핵심 셋입니다.

```mermaid
flowchart TB
    U["유저 메시지<br/>'0NOTEOTHERWS1 읽어줘'"] --> M["모델"]
    M -->|"note_id"| R["`notes.read`"]
    R --> S["server<br/>`GET /internal/v1/notes/{noteId}/context`"]
    S -.->|"workspace를 안 받아서<br/>**404를 낼 수가 없습니다**"| S
    S --> L["남의 워크스페이스 전사"]

    M2["`note` profile 모델<br/>(bind_tools 안 함)"] -->|"tool_call"| TN["ToolNode<br/>**도구 전부 등록됨**"]
    TN --> R

    R --> ST["ToolMessage → `messages`"]
    ST --> CP["checkpoint_blobs<br/>**전사가 DB에 남습니다**"]

    style S fill:#fdd
    style TN fill:#fdd
    style CP fill:#fdd
```

## 지적

### 1. `notes.read`의 워크스페이스 경계가 아예 존재하지 않습니다

- **무엇이**: `src/heymoa_ai/infrastructure/chat/tools/notes.py:37-45`,
  근거는 `spec.md`의 "다른 워크스페이스 노트를 읽으면 404가 옵니다"와
  `notes.py:44`의 `# ponytail: 워크스페이스 경계를 server의 404에 기댑니다`
- **어떻게 깨지나**: 계약 원본(`git -C ../docs show origin/main:contracts/heymoa-server.v2-draft.openapi.yml`
  301-341줄)의 `getInternalNoteContext`는 **파라미터가 `NoteId`와 `InternalToken` 둘뿐입니다.**
  server는 호출자가 어느 워크스페이스인지 모릅니다 — 비교할 대상이 없으니 404를 낼 수가 없습니다.
  404는 "그 노트가 존재하지 않는다"일 뿐입니다.

  실제로 태워봤습니다. `workspace_id=0WS0000000001`, 워크스페이스 목록에는 `0NOTE00000001`만
  있는 상태에서 모델이 `notes.read(note_id="0NOTEOTHERWS1")`을 부르면:

  ```
  서버로 나간 경로: ['/internal/v1/workspaces/0WS0000000001/notes',
                    '/internal/v1/notes/0NOTEOTHERWS1/context',   ← 그대로 나갑니다
                    '/internal/v1/workspaces/0WS0000000001/notes']
  모델이 받은 내용에 남의 전사 있음? True
  ```

  트리거는 프롬프트 인젝션까지 갈 필요도 없습니다. **유저가 메시지에 노트 id를 적으면 끝입니다** —
  "0NOTE… 이 회의 요약해줘"는 지극히 자연스러운 문장이고, 모델은 시키는 대로 부릅니다.
  퇴사자·워크스페이스에서 빠진 사람·다른 워크스페이스 링크를 받은 사람이 전부 이 경로를 씁니다.
- **왜 고쳐야 하나**: 이 이슈 spec이 "가장 되돌리기 비싼 자리"라고 부른 바로 그 경계인데,
  `transcripts.search`에만 걸려 있고 `notes.read`에는 없습니다. 그리고 없는 방어선(server 404)을
  있다고 적어두면 APP-79 이후에 아무도 다시 안 봅니다 — AGENTS.md가 경고하는
  "없는 함정을 피하는 구조"의 정확한 반대입니다.

  `transcripts.search`가 이미 `workspace_notes`를 부릅니다. `notes.read`가
  `ToolRuntime[ChatContext]`를 받아 같은 목록으로 `note_id in {…}`를 확인하면 왕복 하나입니다.
  최소한 **계약이 그런 보증을 안 한다는 사실**이 코드와 spec에 반영돼야 합니다.

### 2. `ToolNode`가 바인딩과 무관하게 도구를 실행합니다 — `note` profile의 "도구 없음"이 안 지켜집니다

- **무엇이**: `src/heymoa_ai/infrastructure/chat/graph.py:139-141`(`ToolNode(self._all_tools())`)와
  `graph.py:155-158`(profile별 `bind_tools`)
- **어떻게 깨지나**: `scope=note`로 요청하면 `PROFILES["note"].tools is False`라
  `bind_tools`를 안 합니다. 그런데 `ToolNode`에는 도구 셋이 그대로 달려 있습니다.
  모델이 `notes.read` tool_call을 내면 **그대로 실행됩니다.** 위 ①과 같은 스크립트를
  `scope="note"`로만 바꿔 확인했습니다:

  ```
  서버로 나간 경로: ['/internal/v1/notes/0NOTE00000001/context',   ← note profile 컨텍스트
                    '/internal/v1/notes/0NOTEOTHERWS1/context',   ← 안 붙였다는 도구가 돌았습니다
                    '/internal/v1/notes/0NOTE00000001/context']
  모델이 받은 내용에 남의 전사 있음? True
  ```

  "모델이 못 보는 도구는 애초에 못 부릅니다"(`graph.py:52-57`)는 **참이 아닙니다.**
  langgraph의 `ToolNode._validate_tool_call`
  (`.venv/.../langgraph/prebuilt/tool_node.py`, `INVALID_TOOL_NAME_ERROR_TEMPLATE`)은
  등록 안 된 이름에 대해 `"Error: X is not a valid tool, try one of [a, b, c]."`를 돌려줍니다 —
  **등록된 도구 이름 전체를 모델에게 알려줍니다.** 즉 이름을 하나만 지어내 보면
  나머지를 전부 알아내고, 그것들은 실제로 실행됩니다.
- **왜 고쳐야 하나**: 지금은 셋 다 read라 피해가 ①과 겹칩니다. 그런데 **APP-79의 승인 게이트가
  `bind_tools` 단계에 걸리면 이 경로가 그대로 우회로입니다** — `kind="write"` 도구가
  `TOOLS`에 들어가는 순간, 게이트를 거치지 않은 tool_call이 `ToolNode`에서 실행됩니다.
  게이트는 **실행 노드에** 있어야 하고, 그러려면 지금 `ToolNode`가 profile·자격과 같은
  집합을 갖도록 맞춰두는 편이 쌉니다.

  덧붙여 `_ALL_CREDENTIALS`(`graph.py:51-57`)는 **주석과 코드가 반대입니다.**
  주석은 "실행 노드에는 전부 달되"라고 하는데, `tools_for(deps, {})`는 `credential`이 있는
  도구를 **빼고** 돌려줍니다. 지금은 그런 도구가 없어 차이가 안 보이지만, APP-79에서
  주석대로 고치는 사람과 코드대로 읽는 사람이 반대 방향으로 갑니다.

### 3. 재귀 한계가 10007입니다 — 도구 루프가 실질적으로 무한합니다

- **무엇이**: `src/heymoa_ai/infrastructure/chat/graph.py:88-100`의 `config`에
  `recursion_limit`이 없습니다
- **어떻게 깨지나**: langgraph의 기본값은 25가 아니라
  `DEFAULT_RECURSION_LIMIT = int(getenv("LANGGRAPH_DEFAULT_RECURSION_LIMIT", "10007"))`
  입니다 (`.venv/.../langgraph/_internal/_config.py:32`). 도구를 계속 부르는 모델로
  실제 그래프를 태웠습니다:

  ```
  GraphRecursionError: Recursion limit of 10007 reached without hitting a stop condition.
  model calls: 5004   server calls: 10007   events: 2
  ```

  **한 턴에 LLM 호출 5004번, heymoa-server 호출 10007번**입니다. 그동안 SSE 연결은
  열린 채고, 유저는 `message_start` 하나만 받고 몇 분을 기다린 뒤 `error`(`INTERNAL`,
  "일시적인 오류가 났습니다")를 받습니다. 실제 모델이 루프에 빠지는 건 드물지 않고,
  특히 `transcripts.search`가 빈 결과를 돌려줄 때 재시도하는 패턴이 흔합니다.
- **왜 고쳐야 하나**: 과금과 heymoa-server 부하가 한 요청으로 무제한입니다.
  `config`에 `"recursion_limit": <작은 수>` 한 줄이면 끝나고, 그때 `GraphRecursionError`를
  잡아 유저에게 "도구를 너무 많이 썼습니다"로 끝내는 편이 `INTERNAL`보다 정확합니다.

### 4. 도구 결과가 checkpoint에 영속화됩니다 — `graph.py`가 스스로 금지한 것입니다

- **무엇이**: `graph.py` 모듈 docstring 5-8줄 —
  "전사가 state에 들어가면 회의 녹취가 턴마다 중복 적재되고 … 그래서 둘 다 노드 안 로컬 변수와
  `runtime.context`로만 삽니다". 그런데 `ToolNode`의 `ToolMessage`는 `ChatState.messages`로
  들어가고, `messages`는 `AsyncPostgresSaver`가 통째로 씁니다.
- **어떻게 깨지나**: 통합 테스트와 같은 경로를 태운 뒤 checkpoint 테이블을 직접 뒤졌습니다.

  ```
  전사가 남은 테이블: ['checkpoint_blobs', 'checkpoint_writes']
  ```

  `transcripts.search` 결과(전사 청크)가 그대로 DB에 남습니다. `notes.read`는 더 심합니다 —
  **노트 전사 전문**이 `ToolMessage` 하나로 들어가서, 그 chat의 모든 후속 턴 프롬프트에
  영원히 실려 나갑니다. docstring이 막으려던 "턴마다 중복 적재"가 정확히 이 모양입니다.
- **왜 고쳐야 하나**: 도구 루프를 쓰는 이상 `ToolMessage`가 `messages`에 들어가는 건
  불가피합니다. 그러니 **이 결정이 뒤집힌 것**입니다 — 뒤집는 건 괜찮지만 그러면
  `graph.py` docstring과 `docs/decisions/`가 같이 바뀌어야 합니다. 지금은 문서가
  "이건 절대 DB에 안 갑니다"라고 단언하는데 코드가 넣고 있습니다. 다음 사람이
  그 문장을 믿고 전사 크기를 신경 안 씁니다.

### 5. `test_연동된_provider의_도구는_보인다`가 아무것도 안 지킵니다

- **무엇이**: `tests/unit/test_chat_tools.py:113-127`
- **어떻게 깨지나**: 이 테스트는 `build`가 불렸는지(`seen == ["linear"]`)만 봅니다.
  **반환 목록에 그 도구가 들어갔는지는 안 봅니다.** `tools_for`를 이렇게 바꿔서 확인했습니다 —
  전부 build한 뒤 `credential`이 있는 것을 버립니다:

  ```python
  built = [spec.build(deps) for spec in TOOLS]
  return [t for t, spec in zip(built, TOOLS, strict=True) if spec.credential is None]
  ```

  `uv run pytest -q tests/unit/test_chat_tools.py` → **8 passed.**
  연동된 provider의 도구가 절대 모델에게 안 보이는 코드인데 초록입니다.
- **왜 고쳐야 하나**: spec ⑤가 "테스트로는 지금 검증할 수 있습니다"라고 적은 그 검증입니다.
  이 이슈에서 `credential` 분기는 이 테스트 하나로만 지켜지는데, 그게 비어 있으면
  APP-79에서 필터가 조용히 깨진 채 들어갑니다. `assert "linear.search" in {t.name for t in …}`
  한 줄이면 됩니다 (짝인 `test_연동_안_된_…`는 반환값을 보고 있어서 제대로 지킵니다).

### 6. `PgEmbeddingStore.search`의 빈 목록 가드는 이유가 틀렸고 테스트가 안 닿습니다

- **무엇이**: `src/heymoa_ai/infrastructure/store/embeddings.py:87-89`와
  그 docstring "빈 목록이면 DB를 아예 안 칩니다 — `IN ()`은 SQL 문법 오류입니다"
- **어떻게 깨지나**: 두 가지가 다 틀렸습니다.
  1. SQLAlchemy는 `IN ()`을 내지 않습니다. 컴파일해서 확인했습니다:
     `WHERE transcript_embeddings.note_id IN (NULL) AND (1 != 1)` — 문법 오류가 아니라
     정상적으로 0행입니다.
  2. `if not note_ids: return []` 두 줄을 **지우고** 통합 테스트를 돌렸더니 4 passed입니다.
     `transcripts_search`가 빈 목록에서 먼저 return하기 때문에 이 코드에 도달하지 않습니다.
     `test_노트가_없는_워크스페이스도_안_터진다`가 잡는 건 도구의 early return이지
     store의 가드가 아닙니다.
- **왜 고쳐야 하나**: 가드 자체는 남겨도 무해합니다(왕복 하나 아낍니다). 문제는 **주석입니다** —
  "안 그러면 SQL이 터진다"고 적혀 있으면 아무도 이 줄을 못 지웁니다. 존재하지 않는 위험을
  근거로 코드가 굳습니다. 테스트 docstring(`test_노트가_없는_…`)도 같은 문장을 복사하고 있어
  두 곳에서 굳습니다.

## 확인했고 문제 없는 것

| 무엇 | 어떻게 확인했나 |
|---|---|
| **모델이 `workspace_id`를 못 정합니다** (`notes.list`·`transcripts.search`) | `bind_tools` 출력 JSON에 `workspace_id`·`runtime`이 없습니다. `_model_sees()` 테스트가 provider가 실제로 받는 스키마를 봅니다 — 우리 타입이 아니라. 제대로 된 테스트입니다 |
| **SQL 인젝션 없음** | `note_id.in_(note_ids)`도 `cosine_distance(vector)`도 SQLAlchemy 바인드 파라미터입니다. 문자열 보간이 없습니다. `text()`는 `replace()`의 advisory lock 한 곳뿐이고 거기도 `:note_id` 바인드입니다 |
| **`transcripts.search`의 워크스페이스 필터는 실재합니다** | `.where(…in_(note_ids))`를 지우니 `test_다른_워크스페이스_전사는_안_잡힌다`가 빨갛게 됩니다. 진짜로 지키는 테스트입니다 |
| **도구 출력이 토큰으로 안 샙니다** | `_text_of`가 `AIMessageChunk`가 아닌 것도 통과시키도록 바꾸니 2개가 빨갛게 됩니다(`test_도구_출력이_토큰으로_안_샌다`, `test_검색해서_답까지_이어진다`). 회귀 테스트로 못 박겠다는 판단이 실제로 작동합니다 |
| **`ToolNode`의 예외 처리** | 기본 `handle_tool_errors`는 `_default_handle_tool_errors`이고, `ToolInvocationError`(인자 검증 실패)만 모델에게 문자열로 돌려주고 **나머지는 다시 던집니다.** 그래서 도구 안의 `ContextUnavailableError`가 그래프 밖으로 나와 `stream`의 `except ContextUnavailableError`에 잡혀 `CONTEXT_UNAVAILABLE`로 나갑니다. 의도한 대로입니다 |
| **크리덴셜이 안 샙니다** | `credentials`는 `ChatTurn` → `context=`로만 흐르고 `configurable`에는 `thread_id`만 들어갑니다. 라우터 로그도 `sorted(payload.toolCredentials)`로 **키만** 찍습니다 |
| **레이어** | `uv run lint-imports` 2 kept, 0 broken. `runtime.py`를 `graph.py`에서 분리한 이유(순환 import)도 타당합니다 |
| **`uv run ruff check .` · `uv run mypy` · `uv run pytest`** | 각각 통과 / No issues found / 151 passed, 3 skipped |

### 과잉 설계 — 지적은 아니고 메모입니다

`ToolSpec.kind`는 이 이슈에서 읽는 곳이 없고, 그걸 지키는
`test_모든_도구가_read다`(`tests/unit/test_chat_tools.py:137-140`)도 사실상 항등식입니다.
spec이 "나중에 넣으면 도구 셋을 다시 다 손대야 한다"고 이유를 적었고 `ToolSpec`이 3줄짜리
dataclass라 되돌리기가 싸므로 반대하지 않습니다. 다만 **②를 고칠 때 `kind`가 실제로
읽히는 자리(실행 노드 게이트)가 생기니, 그때 같이 배선하면 이 필드가 값을 갖습니다.**

`ChatDeps.embeddings: Any`는 strict mypy 아래 유일한 구멍입니다. 여기에 들어오는 건
`aembed_query` 하나만 쓰는 객체라, 그 Protocol 하나면 `Any`가 사라집니다.
```
