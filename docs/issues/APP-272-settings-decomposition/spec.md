# APP-272 Settings 분해와 좁은 설정 주입

## 무엇이 문제인가

`Settings` 하나가 DB·LLM·관측·server 연동·실행 설정을 전부 들고, 그 객체가 통째로 14곳에
주입된다. 값 하나 쓰는 함수가 전부를 안다.

```mermaid
flowchart LR
    S["Settings<br/>필드 20개"]
    S --> A["`create_engine`<br/>2개 씀"]
    S --> B["`build_chat_model`<br/>6개 씀"]
    S --> C["`resolve_prompt`<br/>1개 씀"]
    S --> D["`build_server_client`<br/>2개 씀"]
    S --> E["`LangGraphChatAgent`<br/>1개 씀"]
    style S fill:#fdd
```

`resolve_prompt`는 `langfuse_public_key` 하나를 보려고 DB URL과 큐 워커 수를 아는 객체를
받는다. 테스트가 값 하나 때문에 `Settings` 전체를 만든다.

## 어떻게 나누나

영역별 `BaseSettings` 다섯으로 쪼개고, 공통분모(소스 순서·`model_config`)를 base 하나에
둔 뒤 상속한다.

```mermaid
flowchart TD
    B["`EnvSettings`<br/>model_config · 소스 순서"]
    B --> D["`DatabaseSettings`"]
    B --> L["`LlmSettings`"]
    B --> O["`ObservabilitySettings`"]
    B --> V["`ServerSettings`"]
    B --> R["`RuntimeSettings`"]
    B --> S["`Settings`<br/>다섯을 담기만"]
    D -.담김.-> S
    L -.담김.-> S
    O -.담김.-> S
    V -.담김.-> S
    R -.담김.-> S
```

### 환경변수 이름은 안 바뀐다

중첩 `BaseModel`은 평평한 환경변수를 못 읽는다(확인함 — `validation_alias`를 줘도 기본값이
나온다). 그래서 각 영역을 **`BaseSettings` 자체**로 두고 `Settings`가 `default_factory`로
합성한다. 각 영역이 자기 이름으로 환경변수를 직접 읽으므로 `DATABASE_URL`·`DB_ECHO`가
그대로 산다. 배포·`.env.example`을 안 고친다.

필드명은 영역 안에서 짧게 쓰고(`db.url`) 환경변수 이름은 `alias`로 붙인다.
`populate_by_name=True`를 켜야 `DatabaseSettings(url=...)`가 조용히 무시되지 않는다(확인함).

### 설명은 주석이 아니라 `Field(description=)`으로

필드 옆 docstring 79줄을 지운다. 한 줄 설명은 `Field(description=)`에 넣고, 운영자가 볼
값(추론 강도 측정치 등)은 이미 `.env.example`에 있으므로 중복을 지운다. 함정 설명이 필요한
곳은 **메서드 docstring 하나**로 모은다 — `settings_customise_sources`의 소스 순서가 그것이다.

## 시그니처를 좁힌다

| 함수 | 지금 | 뒤 |
|---|---|---|
| `create_engine` | `Settings` | `DatabaseSettings` |
| `build_checkpoint_pool` | `Settings` | `DatabaseSettings` |
| `build_chat_model` | `Settings` + `for_chat` 플래그 | `LlmSettings` + `effort` |
| `build_embeddings` | `Settings` | `LlmSettings` |
| `build_tracing_callback_factory` | `Settings` | `ObservabilitySettings` |
| `build_http_client`·`build_server_client` | `Settings` | `ServerSettings` |
| `build_analysis_queue` | `Settings` | `ServerSettings` + `workers` |
| `Services.settings` | `Settings` | `ServerSettings` (라우트가 쓰는 건 이것뿐) |

플래그 인자 `for_chat`을 없앤다. writing-code.md가 플래그 인자를 받지 말라고 하고, 부르는
쪽이 이미 어느 쪽인지 안다.

## 프롬프트는 설정이 아니라 port다

`resolve_prompt(name, fallback, settings)`에서 `Settings`를 떼는 가장 곧은 길은 불리언을
넘기는 것이지만, 그러면 "키가 곧 스위치"라는 분기가 호출부마다 남는다. 대신 port 하나로
바꾼다.

```mermaid
flowchart LR
    G["그래프 둘"] -->|"`resolve(name, fallback)`"| P["`PromptSource`"]
    P -.구현.-> LF["`LangfusePrompts`<br/>키가 있을 때"]
    P -.구현.-> ST["`StaticPrompts`<br/>키가 없을 때"]
```

어느 구현을 쓸지는 조립 지점(`di.compose`)이 한 번 정한다. 그래프는 `Settings`도
Langfuse도 모른다.

## 생성자 인자를 줄인다

`LangGraphChatAgent`가 인자 일곱이다. 그래프 둘이 **함께** 쓰는 것(모델·프롬프트·콜백
팩토리)을 묶는다.

| 클래스 | 지금 | 뒤 |
|---|---|---|
| `LangGraphChatAgent` | 7 | 5 (`GraphRuntime` + 컨텍스트·checkpointer·deps·approvals) |
| `LangGraphAnalyzer` | 4 | 2 (`GraphRuntime` + embedder) |

## 안 하는 것

- 환경변수 이름 변경. 배포가 깨진다
- `app_env` 분기 제거. `os.environ`을 직접 보는 이유가 그대로 유효하다
- 소스 순서 변경. 시크릿은 환경변수 **아래**에 남는다

## 성공 기준

- `Settings` 주입이 `create_app`·`compose`에만 남는다
- `resolve_prompt`가 `Settings`를 모른다
- `test_config.py`가 절반 이하로 줄고 pydantic 자체 검증이 빠진다
- 환경변수 이름이 하나도 안 바뀐다 (`.env.example` diff 없음)
- 네 검사 통과, pytest 2회
