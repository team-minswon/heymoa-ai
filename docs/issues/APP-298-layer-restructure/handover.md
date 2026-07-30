# 인수인계

앞에서 이 작업을 맡던 사람이 남깁니다. 아래를 그대로 새 세션에 붙여 쓰셔도 됩니다.

---

## 인수인계 프롬프트

```
당신은 heymoa-agent 재작성(APP-298)을 이어받습니다. 브랜치는
`refactor/app-298/layer-restructure`, 부모 이슈는 APP-258입니다.

## 지금 무슨 상황인가

구조가 문제였고 결함 12개를 `defects.md`에 정리해서 재설계하는 중입니다.
기능은 계속 늘어납니다. 구조가 없으면 늘 때마다 처음부터 다시 하게 됩니다.
"지금 규모에는 과하다"는 말은 이 목적을 되돌리는 말이니 하지 마세요.

## 네 검사 상태

    uv run ruff check .    통과
    uv run ruff format .   통과
    uv run mypy            통과 (strict, 303 파일)
    uv run lint-imports    통과 (계약 10개)
    uv run pytest          938 통과 / 1 실패

실패 1건은 `test_필드_제약이_계약과_같다`이고 이 작업 전부터 깨져 있었습니다.
옛 패키지(`heymoa_ai`)의 계약 대조라 새 코드와 무관합니다. 고치려면 계약
(`git -C ../docs show origin/main:develop/MVP1/contracts/openapi3-ai.yml`)과
`CreateAnalysisRequest`의 `minLength`·`maxLength`를 맞춰야 합니다.

## 제일 먼저 알아야 할 것

기획 순서를 어긴 상태입니다. `spec.md`가 "use case를 세로로 자른다. 레이어를
가로로 자르면 중간에 앱이 안 돌아서 검증이 안 된다"고 못 박았는데, 실제로는
domain → application → infrastructure를 가로로 쌓았습니다. 그 결과입니다.

- 조립 루트(`infrastructure/container.py`)가 없습니다
- `presentation/`에 `errors.py` 하나뿐입니다
- 앱이 안 뜹니다. 그래서 그래프가 실제로 도는지 확인한 사람이 없습니다

팀장님과 상의해서 채팅 세로를 닫는 것을 다음 일로 정했습니다. 이것부터 하세요.

## 다음에 할 일 (순서 그대로)

1. `infrastructure/container.py` 조립 루트. 여기만 모든 구현을 압니다.
   `default_catalog()`·`load_chat_policy()`·`load_prompts()`·`create_checkpoint_pool()`·
   `create_checkpointer()`·`TurnScopedContexts`·`InMemoryApprovalGate`·
   `LangGraphAgentRunner`·`ChatMessageService`를 엮습니다. 전부 지금 아무 데서도
   안 쓰입니다. 엮을 때 `AsyncPostgresSaver.setup()`과 pool `open()`을 부르세요.
   안 부르면 첫 요청에서 테이블이 없다고 죽습니다
2. `presentation/sse.py` 프레이밍·keepalive 15초·취소.
   `behaviors.md`의 "타임아웃이 소스를 취소하면 안 된다(`asyncio.wait`, `wait_for` 아님)"와
   "절단 시 `aclose`를 `CancelScope(shield=True)` 안에서"가 여기 걸립니다
3. `presentation/api/v1/` 채팅 SSE 라우트와 승인 라우트
4. `presentation/app.py`·`dependencies.py`
5. 그 살로 `behaviors.md`의 사슬 테스트를 씁니다. 소비자 `aclosing` →
   서비스 `aclosing` → 승인 세션이 한 사슬입니다. 하나만 빠져도 나머지가 무의미해서
   사슬 전체로 씁니다. 소비자를 중간에 끊고 승인이 404가 되는지 봅니다
6. 그다음 분석 경로를 세로로 닫습니다

## 안 된 것

| 무엇 | 왜 안 했나 |
|---|---|
| TTFT 계측 | `context_fetch_ms`·`assemble_ms`·`prefill_tokens`·`cache_read_tokens`·`first_token_ms`·`model_ms`가 하나도 없습니다. `stream_usage=True`는 복원해서 usage는 이제 옵니다. 붙일 자리는 `agent/session.py`와 `agent/orchestrator/model.py`입니다. `agent-design.md` 전체가 TTFT를 위한 것인데 그것을 볼 수단이 없습니다. 세로를 닫은 직후에 하세요 |
| 분석 그래프 | 아직 없습니다. 노드 재시도 1회·타임아웃 25초·`attempts` 계측이 설계에 있습니다 |
| GitHub 생성의 멱등성 | REST에 멱등 키가 없습니다. Linear는 클라이언트가 정한 `id`를 `tool_call_id`에서 파생시켜 막았는데, GitHub은 `providers/github.py`의 `guard`가 "생성 전 검색"을 강제하는 것까지입니다. 검색과 생성 사이의 창은 남아 있습니다 |
| `notes` provider | 설계 예시에는 `providers: [linear, github, notes]`인데 yml에 `notes`가 없습니다. 검색을 직결로 뺀 결정과 맞물린 것으로 보이는데 확인이 필요합니다 |
| 증분 전사 조회 | 계약 확장이 필요합니다. heymoa-server 쪽 이슈를 파야 합니다 |

## 설계 문서와 다르게 간 곳

`agent-design.md`와 `spec.md`를 고쳐 뒀지만 왜 바꿨는지는 여기 있습니다.

| 바뀐 것 | 왜 |
|---|---|
| `infrastructure/runtime.py`로 `AgentContext`를 올렸습니다 | `agent/`에 있어서 `tools → agent`와 `agent → tools`가 서로를 import하고 있었습니다. import-linter가 옛 패키지만 보고 있어서 아무도 못 잡았습니다. 계약을 새 패키지에도 걸어서 이제 CI가 막습니다 |
| `infrastructure/external/`을 갈랐습니다 | 외부 호출과 도구 선언이 한 파일에 있었습니다(`linear/issues.py` 402줄). external은 langchain도 `AgentContext`도 모릅니다 |
| `agent/branches/`를 만들었습니다 | 오케스트레이터가 갈래를 하드코딩했습니다. 이제 갈래가 자기 그래프와 "이 호출이 내 것"을 들고 오고, 라우터에 갈래 이름이 하나도 없습니다 |
| `agent/context/retrievers/`를 만들었습니다 | `if kind is WHOLE_NOTE`가 두 곳에 있었습니다. 컨텍스트 블록과 검색 제외 판정입니다. 근거 방식을 하나 더하면 한쪽을 빠뜨리게 되어 있었습니다 |
| `agent/providers/registry.py`와 provider별 파일 | 설계가 명시한 확장점인데 없었습니다. 지금 `linear.py`·`github.py`가 각자 멱등성 규칙을 갖습니다 |
| `infrastructure/rendering/` | 도구와 리트리버가 같은 노트를 다른 모양으로 렌더할 수 있었습니다 |
| 어휘: `spec.md`가 하위 agent를 `lane`이라 불렀는데 코드는 `provider`입니다 | `agent-design.md`가 이미 `provider`로 갔고 yml도 그렇습니다. 대신 앞사람이 라우팅 갈래에 `lane`을 쓰다가 뜻이 셋이 돼서 `branch`로 바꿨습니다. `lane`이라는 말은 이제 코드에 없습니다 |

## 이번에 고친 결함

코드 리뷰와 설계 대조에서 나온 것입니다. 전부 테스트가 있습니다
(`test_provider_exits.py`·`test_provider_guards.py`·`test_orchestrator_routing.py`·
`test_agent_history.py`·`test_approval_gate.py`).

- provider가 도구를 실행한 뒤 단계 한도에 걸리면 그 결과를 버렸습니다. 이슈를
  만들고도 "중단했습니다"만 올라가서 사용자가 다시 요청하면 이슈가 둘 됐습니다
- 탈출 조건 넷 중 둘(헛돎·연속 실패)이 docstring에만 있고 구현에 없었습니다
- Langfuse 프롬프트 버전 링크가 사라져 있었습니다 (`behaviors.md`가 "확인"으로 잠근 항목)
- `stream_usage=True`가 사라져 있었습니다 (같은 문서의 항목)
- 핸드오프에 다른 도구 호출이 섞이면 답 없는 `tool_call`이 남아 다음 호출이 400이었습니다
- 승인 판정이 `is` 비교였습니다. checkpoint 역직렬화가 StrEnum을 `str`로 돌려주면
  승인이 조용히 거절로 뒤집힙니다
- 거절 문구가 코드에 박혀 있었습니다. 이제 `chat/rejection` 프롬프트입니다
- 틀린 도구 이름에 등록된 목록을 안 알려줬습니다. `ToolNode`가 하던 일입니다
- 이력이 무한히 자랐습니다. 설계의 세 겹 중 뒤 둘을 `agent/context/history.py`에 넣었습니다
- 예산(`demote_after`·`max_chars`·`orchestrator_steps`·`max_failures`)이 코드에
  박혀 있었습니다. 이제 `profiles.yml`의 `limits:`입니다

## 팀장님과 일하는 법

앞사람이 밟은 지뢰를 그대로 적습니다.

1. 커밋 전에 반드시 물어보세요. 검사가 통과했다고 커밋하면 안 됩니다.
   지금 이 작업도 커밋 안 된 상태입니다. 워킹 트리에 그대로 있습니다
2. 최소 구성 논리로 구조를 접자고 하지 마세요. "파일 하나짜리 폴더는 안 만든다",
   "지금 규모엔 과하다"가 제일 크게 화를 부릅니다. 애매하면 나누는 쪽입니다
3. 주석에 다른 영역 이야기를 쓰지 마세요. 그 계층의 어휘로만 씁니다
4. 옛 코드를 기본값으로 들고 오지 마세요. 옮기는 게 아니라 다시 쓰는 것입니다
5. 수동적으로 반박하지 마세요. 기존 결정을 방어하기 전에 정말로 더 나은 방법이
   있는지 먼저 생각하세요
6. 중간에 테스트가 깨지는 것은 막을 일이 아닙니다. 테스트도 재작성 대상입니다
7. 선택지를 늘어놓고 묻는 것보다 판단해서 근거와 함께 내놓는 것을 훨씬 선호하십니다.
   앞사람이 이번에 질문을 세 번 던졌고 "왜 하라는 대로 안 하지"라는 말을 들었습니다
8. 기획을 먼저 읽으세요. 앞사람이 구조를 고치다가 `spec.md`를 안 보고 갔더니 기획에
   이미 답이 있던 것을 두 번 다시 만들었습니다. `spec.md` → `agent-design.md` →
   `behaviors.md` → `defects.md` 순서로 읽으면 됩니다

말투는 존댓말입니다. 줄표를 쓰지 마시고, 한 문장에 한 얘기만 담으세요.
```

---

## 지금 코드 구조

```
infrastructure/
├── runtime.py              AgentContext. 그래프도 도구도 읽는다
├── context.py              TurnScopedContext(s). 턴 하나짜리 조회 창구
├── approvals.py            InMemoryApprovalGate. 단일 인스턴스 전제
├── rendering/              우리 데이터 → 모델이 읽는 텍스트
│   ├── notes.py            note · index
│   └── transcripts.py      hits
├── external/               바깥과의 통신만. langchain을 모른다
│   ├── http.py             Transport · request · FailureError · bearer
│   ├── github.py           REST 호출 + describe
│   └── linear/             client · issues(문서·변수·멱등 키) · options
├── tools/                  모델에게 보이는 표면. 선언 · 렌더 · 상한
│   ├── spec.py catalog.py result.py boundary.py
│   ├── notes.py transcripts.py github.py
│   └── linear/             issues · options · __init__(SPECS)
└── agent/
    ├── builder.py          틀: 여기서만 계층을 엮는다
    ├── runner.py           틀: AgentRunner 구현
    ├── session.py          틀: 턴 하나 스트리밍
    ├── state.py            공통: AgentState · ProviderState · Handoff · Node
    ├── tool_output.py      공통: normalize · refuse
    ├── stream/             events(사건 변환) · roles(노드 역할)
    ├── context/            history(이력 접기) · retrievers/(근거)
    ├── orchestrator/       __init__(위상) · model · binding · routing · branch
    ├── branches/           갈래 하나 = 모듈 하나
    │   ├── handoff/        __init__(서브그래프) · tool · prep · collect
    │   ├── direct_tools.py
    │   └── refusal.py
    └── providers/          하위 agent
        ├── __init__.py     registry 경유 조립
        ├── registry.py     이름 → 규칙. 등록은 한 줄
        ├── loop.py         공통 골격 (위상)
        ├── exits.py        탈출 판정
        ├── guard.py        provider별 규칙의 계약
        ├── linear.py       Linear 규칙
        ├── github.py       GitHub 규칙
        └── nodes/          model · approval · tools · routing · summary
```

## 그래프

```mermaid
flowchart LR
    S((START)) --> O["orchestrate<br/>답을 쓰거나 갈래를 고른다"]
    O -->|호출 없음| E((END))
    O -->|직결 도구| D["direct_tools"] --> O
    O -->|핸드오프| H["handoff_provider<br/>서브그래프"] --> O
    O -->|아무도 안 맡음| R["refusal<br/>도구 목록을 알려준다"] --> O
```

```mermaid
flowchart LR
    P["prep<br/>이력을 task로"] --> L["provider 루프<br/>서브그래프"] --> C["collect<br/>요약을 ToolMessage로"]
```

```mermaid
flowchart LR
    M["model"] -->|도구 없음| F["finish"]
    M -->|쓰기| A["approval<br/>interrupt만"] --> T["tools"]
    M -->|읽기| T
    T -->|단계 남음| M
    T -->|한도·헛돎·연속 실패| ST["stop<br/>사유 + 실행된 것"]
```
