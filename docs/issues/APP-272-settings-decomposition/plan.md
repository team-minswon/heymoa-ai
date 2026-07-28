# APP-272 실행 계획

```mermaid
flowchart LR
    T1["1 · `config.py` 분해<br/>base + 영역 5"] --> T2["2 · `PromptSource` port"]
    T1 --> T3["3 · 어댑터 시그니처 좁히기<br/>db · llm · tracing"]
    T2 --> T4["4 · `GraphRuntime`으로<br/>생성자 축소"]
    T3 --> T5["5 · `di`·`services`·`deps` 배선"]
    T4 --> T5
    T5 --> T6["6 · 테스트 정리<br/>`test_config.py` 감량"]
```

## 1. `config.py` 분해

`EnvSettings` base에 `model_config`(`populate_by_name=True` 추가)와
`settings_customise_sources`를 둔다. 영역 다섯이 상속한다.

| 영역 | 필드 (환경변수) |
|---|---|
| `DatabaseSettings` | `DATABASE_URL` · `DB_ECHO` |
| `LlmSettings` | `LLM_PROVIDER` · `LLM_MODEL` · `LLM_BASE_URL` · `LLM_REASONING_EFFORT` · `LLM_CHAT_REASONING_EFFORT` · `OPENAI_API_KEY` · `EMBEDDING_MODEL` |
| `ObservabilitySettings` | `LOG_LEVEL` · `LOG_DIR` · `LANGFUSE_*` 4 |
| `ServerSettings` | `HEYMOA_SERVER_BASE_URL` · `INTERNAL_TOKEN` · `CALLBACK_TIMEOUT_SECONDS` |
| `RuntimeSettings` | `ANALYSIS_WORKERS` · `APPROVAL_TIMEOUT_SECONDS` |

필드 설명은 전부 `Field(description=)`. 필드 옆 docstring을 남기지 않는다.

`aws_secrets._load`에 캐시를 건다. 영역이 다섯이라 안 걸면 기동 시 AWS 호출이 5배가 된다.

## 2. `PromptSource` port

`domain/ports`가 아니라 `infrastructure`에 둔다 — Langfuse 연동 세부이고 domain 규칙이 아니다.
`resolve_prompt` 자유 함수를 `LangfusePrompts.resolve` · `StaticPrompts.resolve`로 가른다.

## 3. 어댑터 시그니처

`create_engine(db)` · `build_checkpoint_pool(db)` · `build_chat_model(llm, effort=)` ·
`build_embeddings(llm)` · `build_tracing_callback_factory(obs)` ·
`build_http_client(server)` · `build_server_client(server)` ·
`build_analysis_queue(server, workers, ...)`.

`for_chat` 플래그를 없애고 부르는 쪽이 강도를 고른다.

## 4. `GraphRuntime`

```
GraphRuntime(model, prompts, callback_factory)
LangGraphAnalyzer(runtime, embedder=None)
LangGraphChatAgent(runtime, context_client, checkpointer=None, deps=None, approvals=None)
```

## 5. 배선

`Services.settings: Settings` → `Services.server: ServerSettings`.
`deps.SettingsDep` → `ServerSettingsDep`. `analyses.py`가 쓰는 건 `heymoa_server_base_url`뿐이다.

## 6. 테스트

`test_config.py`에서 pydantic 자체 동작(기본값 존재·타입 강제)을 걷어내고 우리 규칙만 남긴다 —
소스 순서, `prod` 분기, 로그 레벨 정규화, 환경변수 이름 보존.

**환경변수 이름 보존 테스트를 새로 넣는다.** 이번 분해가 깨뜨릴 수 있는 유일한 운영 계약이다.

## 검사

각 단계 뒤 `ruff` · `mypy` · `lint-imports`, 마지막에 `pytest` 2회.
