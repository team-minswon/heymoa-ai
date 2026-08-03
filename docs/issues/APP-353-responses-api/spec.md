# Responses API 전환과 gpt-5.6 이관 — 추론 강도·캐시·Fast mode

**종류**: 구현

`gpt-5.6`은 Chat Completions에서 함수 도구와 같이 쓰면 추론 강도가 `none`일 때만 안전하다고
OpenAI 업그레이드 가이드가 못박는다. 우리 채팅 경로는 오케스트레이터도 provider도 `bind_tools`를
부르고 `ChatLiteLLM`이 Chat Completions로 나가므로, 모델 이름만 바꾸면 깨진다. Responses API로
옮기는 것이 5.6 이관의 선행 조건이다. 이 이슈는 **그 전환과 전환이 조용히 깨뜨리는 것들**까지다.

## 지금 어떻게 생겼나 <!-- surveyor -->

- `src/heymoa/infrastructure/llm/models.py` — `build(spec, api_key, api_base)`가 `ChatLiteLLM`
  하나만 만든다. provider 분기가 없고 `model_kwargs={"reasoning_effort": spec.effort.value}`,
  `streaming=True`, `stream_options={"include_usage": True}`, `request_timeout=120`을 건다.
  docstring이 "provider별 차이가 여기 갇힙니다"라고 이미 선언한 자리다
- `src/heymoa/infrastructure/llm/registry.py:20,22` — `ModelRegistry.chat_model(spec)`이
  `(spec.model, spec.effort.value)`로 인스턴스를 재사용한다. 캐시 dict과 반환 타입이
  `ChatLiteLLM`으로 박혀 있다. `container.py:136`이 만든 인스턴스 하나가 채팅과 분석 양쪽에 쓰인다
- `src/heymoa/application/policies/nodes.py` — `Effort(StrEnum)`가 `minimal·low·medium·high`
  넷이고 `NodeSpec(model, effort, prompt)`은 frozen이다. `ProviderSpec`(`policies/chat.py:80`)과
  `SectionPolicy`(`policies/sections.py:33`)가 이것을 상속한다
- `src/heymoa/infrastructure/config/profiles.yml` — 채팅 다섯 자리(orchestrator `meeting`
  gpt-5/low, `note` gpt-5-mini/low, `workspace` gpt-5/low, provider `linear` gpt-5/medium,
  `github` gpt-5/medium)
- `src/heymoa/infrastructure/config/sections.yml` — 분석 세 자리(`overview` gpt-5-mini/low,
  `action_items` gpt-5/low, `insights` gpt-5/low)
- `src/heymoa/infrastructure/agent/orchestrator/model.py:46` — `bind_tools(tools,
  parallel_tool_calls=False)` 뒤 `call_linked(...)`. 응답이 `AIMessage`가 아니면 `TypeError`다
- `src/heymoa/infrastructure/agent/providers/nodes/model.py:46,52` — 같은 `bind_tools`인데
  근거 자리에 `[]`를 넘긴다. 프리픽스가 시스템 프롬프트 + 도구 스키마로 끝난다
- `src/heymoa/infrastructure/agent/analysis/section.py:56-62` — 섹션 셋이 같은 전사를 앞에 두고
  자기 지시만 맨 뒤에 붙인다. 주석이 캐시를 노린 순서라고 적어 뒀다. 셋이 **동시에** 돈다
- `src/heymoa/infrastructure/agent/context/history.py:152` — `_size`가
  `len(str(message.content))`로 이력 크기를 잰다. 지금은 content가 문자열이라 이 값이 본문 길이다
- `src/heymoa/infrastructure/agent/text.py:13-28` — `{"type": "text"}` 블록만 이어 붙인다.
  다른 블록은 조용히 버린다
- `src/heymoa/infrastructure/observability/metrics.py:119-132,236-238` — `usage_metadata`의
  `input_token_details.cache_read`를 누적해 `cache_hit_ratio`를, `first_output`으로
  `ttft_seconds`를 Langfuse score로 낸다. **턴 단위 합계라 노드별로 안 갈린다.**
  캐시 **쓰기**는 아예 안 센다
- `tests/unit/infrastructure/llm/test_models.py` — `build()`가 켠 값을 하나씩 짚는다.
  `ChatLiteLLM`의 `extra="ignore"` 때문에 인자 이름을 틀려 사용량이 한 번도 안 실린 적이 있어서다.
  같은 파일이 "대본 모델은 청크를 직접 내서 이 값과 무관하게 초록입니다"라고 적어 뒀다
- `src/heymoa/infrastructure/config/settings.py:76-77` — `LLM_API_KEY`·`LLM_BASE_URL`.
  `.env.example:15`이 "게이트웨이나 vLLM을 쓸 때만 채웁니다"라고 적었다
- `docs/issues/APP-319-latency-breakdown/findings.md` — 채팅 턴 `cache_hit_ratio`가 이미
  0.57~0.81이고 분석 턴에는 이 점수가 없다. 느린 턴의 86~99%는 첫 토큰 뒤다

이미 되어 있는 것: `Effort.MINIMAL`(APP-319), `langchain-openai>=1.4.0`(`pyproject.toml:13`),
`cache_read`·`reasoning` 토큰 계측, tiktoken 계수기(`src/heymoa/infrastructure/llm/measure.py`).

```mermaid
flowchart LR
    Y[profiles.yml · sections.yml<br/>자리 여덟] --> N[NodeSpec<br/>model · effort · prompt]
    N --> R["ModelRegistry<br/>ChatLiteLLM로 타입 고정"]
    R --> B["models.build()<br/>분기 없음"]
    B --> L["ChatLiteLLM<br/>streaming · stream_options<br/>reasoning_effort · request_timeout"]
    L --> C[Chat Completions]
    C -.->|"5.6 + 도구 = 강도 none만 안전"| X((깨짐))
    H["history.py `_size`<br/>len(str(content))"] --> R
    M["metrics<br/>cache_read만 셈"] --> R
```

## 확인 못 한 것 <!-- surveyor -->

- **실제 API를 한 번도 안 불렀다.** 아래 넷은 `langchain-openai 1.4.0` 설치본 소스와 OpenAI
  문서로만 확인한 것이다
- `stream_options={"include_usage": True}`를 Responses로 보내면 400인지 조용한 무시인지.
  `ChatOpenAI`는 모르는 인자를 `model_kwargs`로 옮겨 payload에 실어 보낸다(`base.py:1127-1130`)
- `reasoning_effort`의 우리 값 중 `minimal`이 Responses에서 받아들여지는지
- **지원하지 않는 effort 값이 오류인지 무시인지** 문서에 없다. 조용히 무시되면 yml만 바뀌고
  동작은 그대로 굳는다
- `service_tier`가 `"fast"`를 받는지. LangChain 레퍼런스가 적은 값은 `auto·default·flex`다.
  게다가 `priority`/`flex`를 주면 usage 키에 접두사가 붙어(`base.py:4196`)
  `cache_hit_ratio`가 통째로 0이 된다. `"fast"`도 같은지 모른다
- **provider 서브그래프의 캐시 적중을 안 쟀다.** 우리 score는 턴 단위 합계다. 노드별 수치는
  Langfuse generation observation을 봐야 하고 운영 키가 필요하다
- gpt-5.6 계열의 캐시 **읽기** 단가. 문서에서 확인한 것은 쓰기 1.25배뿐이다
- 전사 토큰 수를 안 재고 있어서 분석 경로의 금액 변화를 못 댄다
- Luna의 컨텍스트 상한이 문서끼리 어긋난다(모델 페이지 1,050,000 · 업그레이드 가이드 400K)
- `LLM_BASE_URL`이 채워진 환경(게이트웨이·vLLM)이 `/v1/responses`를 구현하는지
- `ChatOpenAI`를 api key 없이 만들면 그 자리에서 죽는지. `registry.py:25`가 미리 만드는 구조라
  키 없는 개발·테스트 환경의 기동이 달라질 수 있다
- Langfuse 프롬프트 링크(`llm/prompts.py:91-93`)가 블록 리스트 content에서도 붙는지

## 하려는 것과 하지 않는 것 <!-- designer -->

**하려는 것.** 전환과, 전환이 조용히 깨뜨리는 것까지다.

1. `models.build()`를 모델 이름으로 가른다. `bedrock/`으로 시작하면 지금 그대로 `ChatLiteLLM`,
   아니면 `ChatOpenAI`. 인자 대응은 설계 절의 표가 정한다. `registry.py`의 타입을 `BaseChatModel`로 넓힌다
2. `store=False`를 명시한다. 안 하면 서버 item id가 우리 checkpoint에 굳어 스레드가 죽는다
3. `output_version="responses/v1"`을 명시한다. 안 하면 환경변수 하나로 content 모양이 바뀐다
4. `src/heymoa/infrastructure/agent/context/history.py`의 `_size`를 `text_of` 기준으로 바꾼다. 블록 리스트가 되면 JSON 껍데기가
   이력 예산을 갉아먹는다
5. 캐시 **쓰기** 토큰을 센다(`input_token_details["cache_creation"]`). 5.6부터 쓰기가 유료라
   `cache_hit_ratio` 하나로는 요금이 올랐는지 내렸는지 판정이 안 된다
6. `gpt-5-mini` 두 자리(`profiles.yml` note orchestrator, `sections.yml` overview)를
   `gpt-5.6-luna`로 바꾸고, 여덟 자리 전부에 왜 그 모델·강도인지 yml 주석 한 줄을 단다
7. 실물 호출 한 번을 eval로 못 박는다. 이 전환이 깨지는 방식이 전부 조용해서 대본으로는 안 잡힌다

**하지 않는 것.** 넷은 조사 결과가 "지금 하면 손해"라고 말해서 뺐다.

- **`prompt_cache_key`를 안 붙인다.** 이건 프리픽스 해시 라우팅을 돕는 힌트이고, 트래픽이
  몰릴 때 값이 난다. 우리 총 트래픽이 Langfuse score 299건이고 채팅 적중률이 이미 0.57~0.81이다.
  게다가 프롬프트 이름 단위 키는 프리픽스 경계와 어긋난다 — 분석 셋은 프리픽스가 같은데 키가
  갈리고(`section.py:60`의 캐시 설계를 되돌린다), 채팅 셋은 프리픽스가 노트마다 다른데 키가 하나다
- **Fast mode를 안 켠다.** `service_tier`가 `"fast"`를 받는지 확인 못 했고, `priority`/`flex`에서
  usage 키에 접두사가 붙어 우리 캐시 지표가 0이 되는 것이 확인됐다. **이 전환의 성패를 재는
  바로 그 지표를 끄면서 전환할 수는 없다**
- **`Effort`에 값을 안 더하고 자리별 강도도 안 바꾼다.** 이번에 그 값을 쓰는 자리가 하나도
  없고, 값을 늘리면 yml에 모델이 안 받는 값을 적을 수 있게 된다(`nodes.py:11`이 그러면 호출이
  터진다고 적어 뒀다). 자리별 재조정은 APP-319가 남긴 실측이 먼저다
- **provider 프롬프트를 안 늘린다.** `linear.issues` 도구 스키마만 1,443 토큰이라 시스템
  프롬프트를 합치면 1,520이고, **이미 1,024를 넘는다.** "왕복 여섯이 전부 콜드"라는 이슈의
  전제가 linear에서는 틀렸다. github는 393이라 못 넘지만, 631 토큰을 채우는 손익분기가
  핸드오프당 모델 호출 4.1회다. 그 분포는 Langfuse `tool_roundtrips`에 이미 쌓이고 있다
- **`gpt-5` 여섯 자리는 안 건드린다.** Terra는 `gpt-5`보다 비싸다(입력 $2.00/출력 $12.00 대
  $1.25/$10.00). 자리별 실측이 없다
- **turn 사이 추론 재사용(`store`+`encrypted_content`)을 안 한다.** checkpoint에 암호화 블롭이
  쌓이고 이력 예산 계산이 다시 흔들린다
- **분석 섹션을 직렬화하지 않는다.** 셋이 동시에 돌아 서로의 캐시를 못 보는 것은 사실이지만,
  분석 셋은 이번에 5.6으로 안 올라가므로 쓰기 과금이 안 붙는다

후속으로 남기는 것(이슈로 판다): 자리별 effort·모델 실측과 재조정, `tool_roundtrips` 분포를
본 뒤의 github 프롬프트 정비, fast mode, `prompt_cache_key`, 분석 경로의 전사 토큰 계측.

## 설계 <!-- designer -->

갈라지는 코드는 `models.build()` 한 함수다. 나머지 셋(`registry` 타입, `history._size`,
`metrics`)은 **그 교체가 조용히 깨뜨리는 자리**라 같이 간다.

```mermaid
flowchart LR
    N[NodeSpec] --> R["ModelRegistry<br/>반환 BaseChatModel"]
    R --> B["models.build()"]
    B -->|"이름이 `bedrock/*`"| L["ChatLiteLLM<br/>지금 그대로"]
    B -->|그 밖| O["ChatOpenAI<br/>use_responses_api=True<br/>output_version=responses/v1<br/>store=False<br/>reasoning_effort · timeout · base_url"]
    O --> RS[Responses API]
    L --> CC[Chat Completions]
    RS --> U["usage: cache_read + cache_creation"]
    U --> M["metrics<br/>cache_hit_ratio + cache_write_ratio"]
    RS --> BL["content가 블록 리스트"]
    BL --> T["`text_of` 그대로 (text 블록만)"]
    BL --> H["`history._size`를 `text_of` 기준으로"]
```

인자 대응이다. 근거는 설치본 langchain-openai 소스(`base.py`)다.

| 지금 (`ChatLiteLLM`) | OpenAI 분기 | 왜 |
|---|---|---|
| `model_kwargs={"reasoning_effort": ...}` | `reasoning_effort=spec.effort.value` | 실제 필드다(`base.py:787`). Responses payload에서 `reasoning={"effort": ...}`로 변환된다(`4282`). 필드로 둬야 타입이 지킨다 |
| `request_timeout=120` | `timeout=120` | `request_timeout`은 alias다(`725-727`). 값은 그대로 |
| `api_base=` | `base_url=` | alias다(`703`). 빈 문자열은 지금처럼 `None`으로 떨군다 |
| `streaming=True` | `streaming=True` | 이름도 역할도 같다. `core/chat_models.py:565`가 이 필드로 스트리밍 경로를 고른다 |
| `stream_options={"include_usage": True}` | **없앤다** | Responses 경로가 이 인자를 안 쓴다(`_astream_responses` `1535-1595`). SDK 타입에도 그 키가 없다. usage는 `response.completed` 청크로 온다(`5083-5097`). **`ChatOpenAI`는 모르는 인자를 버리지 않고 payload로 실어 보낸다** |
| (없음) | `use_responses_api=True` | 전환의 본체 |
| (없음) | `output_version="responses/v1"` | 기본값이 `from_env("LC_OUTPUT_VERSION")`이라(`1098-1100`) 환경변수 하나로 content 모양이 바뀐다 |
| (없음) | `store=False` | 아래 |

**`store=False`가 이 설계에서 가장 비싼 판단이다.** `store`가 `False`가 아니면 다음 왕복 입력에
`{"type": "reasoning", "id": "rs_..."}`와 assistant message의 `msg_...` id가 그대로 실린다
(`base.py:4653-4660`). 기본값 `None`은 "저장된 것"으로 취급된다(`1040`, docstring `4556-4559`).
우리는 이력을 Postgres checkpointer에 **영구** 보관하므로, 서버 item이 만료된 뒤 그 스레드를
이어가면 매 턴 400이 나고 사용자가 복구할 수 없다. 얻는 것(도구 왕복 사이 추론 연속성)보다
잃는 것(되살릴 수 없는 스레드)이 크다. 암호화 블롭으로 들고 다니는 대안은 이력 예산을 다시
흔들어서 이번에 안 간다.

그래프 쪽은 안 바뀐다. `AIMessageChunk` 타입, `text_of`의 `{"type":"text"}` 필터, `tool_calls`
분기, `parallel_tool_calls=False`, checkpoint 직렬화, `toolCredentials` 경로 전부 그대로 돈다.
추론 블록은 `{"type": "reasoning"}`이라 `text_of`가 걸러서 사용자에게 안 샌다.

## 검토한 다른 안 <!-- designer -->

| 안 | 좋은 점 | 안 고른 이유 |
|---|---|---|
| `ChatLiteLLM`에 `model_kwargs`로 Responses 인자를 얹는다 | 파일이 안 갈라진다 | litellm이 Chat Completions로 나가는 것 자체가 문제라 해결이 안 된다. `extra="ignore"`라 이름을 틀려도 조용하다 |
| 전부 `ChatOpenAI`로 바꾸고 `ChatLiteLLM`을 지운다 | 갈래가 없어 제일 짧다 | Bedrock 경로가 사라진다. 성공 기준이 "Bedrock이 그대로 돈다"이다 |
| `NodeSpec`에 `provider` 필드를 더해 명시적으로 고른다 | 이름 규칙에 안 기댄다 | 여덟 자리에 같은 말을 여덟 번 적게 된다. 지금도 이름이 provider를 정하고 있어 두 곳이 어긋날 수 있다 |
| `store` 기본값을 그대로 둔다 | 도구 왕복 사이 추론이 이어져 토큰이 준다 | 서버 item 만료 뒤 그 스레드가 영구히 400을 낸다. 사후 보정 수단이 없다 |
| `store=False, include=["reasoning.encrypted_content"]` | 서버 상태에 안 기대면서 추론을 이어받는다 | 블롭이 checkpoint에 쌓이고 이력 예산 계산이 또 흔들린다. 전환과 같이 가면 원인을 못 가린다 |
| `prompt_cache_key`를 `spec.prompt`로 붙인다 (원안) | 새 설정이 없다 | 프리픽스 경계와 어긋난다. 분석 셋은 프리픽스가 같은데 키가 갈리고, 채팅은 반대다. 트래픽 규모상 라우팅 힌트의 값이 안 보인다 |
| `prompt_cache_key`를 대화 단위로 붙인다 | 경계가 맞는다 | 키를 잘게 쪼갤수록 기계당 트래픽이 줄어 캐시 수명 안에 재방문할 확률도 준다. 어느 쪽이 이기는지 문서로 못 정했다 |
| 레지스트리 캐시 키에 프롬프트를 더한다 | 자리마다 다른 손잡이를 굽을 수 있다 | `test_registry.py:32-37`이 "프롬프트는 호출 인자이지 클라이언트의 성질이 아닙니다"를 못 박았다. 뒤집을 근거가 없어졌다 |
| provider 프롬프트를 1,024 토큰까지 채운다 | 프리픽스가 캐시 최소 조건을 넘는다 | linear는 도구 스키마만으로 이미 1,520이라 필요가 없고, github는 손익분기가 핸드오프당 4.1회라 분포를 보기 전에는 근거 없는 지출이다 |
| 여덟 자리를 다 `gpt-5.6`으로 올린다 | 이슈 제목 그대로다 | Terra가 `gpt-5`보다 비싸고 자리별 실측이 없다 |

## 어떻게 검증하나 <!-- designer -->

| 계층 | 무엇으로 | 대역인가 실물인가 |
|---|---|---|
| infrastructure (`src/heymoa/infrastructure/llm/models.py`) | 단위 | 실물 객체를 만들되 호출은 안 한다. 두 분기의 속성을 하나씩 짚는다 — 인자 이름이 틀려도 생성은 성공한다 |
| infrastructure (`src/heymoa/infrastructure/llm/registry.py`) | 단위 | 실물. 타입이 넓어져도 같은 조합이 한 번만 만들어지는지 본다 |
| infrastructure (`src/heymoa/infrastructure/agent/context/history.py`) | 단위 | 대역 메시지. 블록 리스트 content를 직접 만들어 넣는다. 외부가 없다 |
| infrastructure (`src/heymoa/infrastructure/observability/metrics.py`) | 단위 | 대역 usage 매핑. 캐시 쓰기 토큰과 새 score를 짚는다 |
| infrastructure (그래프 노드) | 단위 | 대본 모델. 블록 리스트 응답에서 `TURN_CONTENT`와 `tool_calls` 분기가 도는지 |
| 전 계층 | eval (`uv run pytest -m eval`) | **실물 OpenAI. 한 번만 돈다.** 대본은 청크를 직접 내서 이 전환이 깨지는 방식(토큰이 안 흐름·usage 키가 사라짐)을 구조적으로 못 잡는다. 이 레포가 그것으로 두 번 물렸다 |
| 운영 | Langfuse score + `scripts/measure_chat_latency.py` | 실물. 전후 `ttft_seconds`·`cache_hit_ratio`·`cache_write_ratio` 비교는 배포 뒤 이 경로로만 나온다 |

## 테스트 케이스 <!-- designer -->

| # | 무엇을 넣으면 | 무엇이 나와야 하나 | 갈래 |
|---|---|---|---|
| 1 | `NodeSpec(model="gpt-5.6-luna", effort=low, ...)`로 `build` | `ChatOpenAI`가 나오고 `use_responses_api is True`, `output_version == "responses/v1"`, `reasoning_effort == "low"` | 정상 |
| 2 | 같은 spec으로 `build` | `store is False`. `None`이면 스레드가 나중에 죽는다 | 정상 |
| 3 | `model="bedrock/anthropic.claude-3"`로 `build` | `ChatLiteLLM`이 나오고 `streaming`·`stream_options`·`reasoning_effort`·`request_timeout`이 지금 그대로다 | 정상 |
| 4 | OpenAI 분기로 만든 모델의 `model_kwargs` | `stream_options`가 **없다**. `ChatOpenAI`는 모르는 인자를 payload로 실어 보낸다 | 경계 |
| 5 | `api_base=""`(`.env.example`을 복사한 모양)로 `build` | 두 분기 다 기본 엔드포인트로 떨어진다. 빈 문자열이 base_url로 안 간다 | 경계 |
| 6 | 모델·강도가 같은 spec 둘을 `ModelRegistry`에 넣는다 | 같은 인스턴스가 나온다. 반환 타입이 `BaseChatModel`로 넓어져도 재사용이 유지된다 | 경계 |
| 7 | reasoning 블록 + text 블록으로 된 content를 이력에 넣고 접는다 | `_size`가 text 블록 길이만 센다. JSON 껍데기가 24,000자 예산을 갉아먹지 않는다 | 경계 |
| 8 | reasoning 블록만 있는 content | `_size`가 0이고 `text_of`가 빈 문자열이다. 사용자에게 추론이 안 샌다 | 경계 |
| 9 | `usage_metadata`에 `input_token_details = {"cache_read": 100, "cache_creation": 400}` | `cache_read_tokens=100`·`cache_write_tokens=400`이 쌓이고 `cache_write_ratio` score가 나온다 | 정상 |
| 10 | `input_token_details`에 `cache_creation`이 없다 (Bedrock·구버전) | 쓰기 0으로 세고 예외가 안 난다. `cache_hit_ratio`는 지금처럼 나온다 | 실패 |
| 11 | 프리필이 0인 턴 | `cache_write_ratio`를 안 낸다. 0으로 나누지 않는다 | 실패 |
| 12 | 모델이 `AIMessage`가 아닌 것을 돌려준다 | 지금처럼 `TypeError`로 끊는다. 빈 답으로 넘어가지 않는다 | 실패 |
| 13 | (eval, 실물 1회) `ChatOpenAI` 분기로 짧은 턴을 흘린다 | `TextDelta`가 두 번 이상 나오고 `usage_metadata["input_token_details"]`에 `cache_read` 키가 있다. 하나라도 없으면 이 이슈의 성패가 관측 불가다 | 실패 |

## 걸쳐 있는 것 <!-- designer -->

| 무엇 | 어떻게 되나 |
|---|---|
| 계약 (`../docs`의 openapi3-ai.yml) | 안 바뀐다. SSE 이벤트 모양도 그대로다. `AIMessageChunk` 타입과 `src/heymoa/infrastructure/agent/stream/events.py`가 보는 것이 안 바뀐다 |
| 관측 (Langfuse · 로그) | `cache_write_ratio` score와 로그 필드 `cache_write_tokens`가 는다. `input_token_details.cache_read`·`output_token_details.reasoning` 키는 Responses에서도 그대로다(`base.py:4198,4204`). **단 `service_tier`를 나중에 켜면 키에 접두사가 붙어 지표가 0이 된다** — 그래서 이번에 안 켠다. 대시보드는 전환 전후 기간을 갈라서 본다 |
| 비용 (토큰 · 과금되는 실행) | 5.6부터 캐시 쓰기가 uncached의 1.25배다. 손익분기 적중률은 `0.25/(1.25-r)`로 20~25% 구간이고, 채팅은 이미 0.57~0.81이라 넘는다. 이번에 5.6으로 가는 두 자리는 Luna(입력 $0.20/출력 $1.20)라 `gpt-5-mini`($0.25/$2.00)보다 싸고, 쓰기 1.25배를 물어도 입력 단가가 $0.25로 지금과 같다. 분석 셋은 안 올리므로 동시 실행에서 오는 쓰기 손해가 안 생긴다. eval은 **한 번만** 돈다 |
| 시크릿 (`toolCredentials` 경로) | 안 걸린다. 모델 생성은 `LLM_API_KEY`만 쓰고 자격증명은 `context=`로만 흐른다. `store=False`라 프롬프트가 OpenAI 쪽에 남지도 않는다 |
| 이력 예산 (`src/heymoa/infrastructure/agent/context/history.py`) | 여기가 조용히 깨지는 자리라 이번 범위에 넣었다. 안 고치면 24,000자 예산을 실제 대화보다 훨씬 일찍 넘겨 앞 대화를 접는다. 로그에 아무것도 안 남고 답 품질만 떨어진다 |

## 되돌리는 조건 <!-- designer -->

- 전환 뒤 채팅 `cache_hit_ratio` 중앙값이 0.5 아래로 내려가거나 `cache_write_ratio`가 0.25를
  넘으면(손익분기 상단) `models.build()`의 OpenAI 분기를 지우고 `ChatLiteLLM`으로 되돌린다
- Responses 응답에서 `usage_metadata`에 `input_token_details`가 안 실리면 되돌린다.
  지표가 사라지면 이 전환의 성패를 아무도 못 본다
- `LLM_BASE_URL`을 쓰는 환경에서 `/v1/responses`가 404를 내면, 분기 기준을 모델 이름이 아니라
  `api_base` 유무로 바꾼다
- `gpt-5.6-luna` 두 자리에서 eval 품질 점수가 지금보다 떨어지면 yml에서 `gpt-5-mini`로
  되돌린다. 코드는 안 건드린다
- 스레드가 400을 내기 시작하면 `store=False`가 안 먹은 것이다. 그때는 이력에서 reasoning
  블록을 걷어내는 것을 후속으로 판다

## 성공 기준 <!-- designer -->

- [ ] OpenAI 모델은 `ChatOpenAI(use_responses_api=True, store=False, output_version="responses/v1")`로, `bedrock/*`는 지금 인자 그대로 `ChatLiteLLM`으로 나온다 — `uv run pytest tests/unit/infrastructure/llm/test_models.py -q`
- [ ] OpenAI 분기에 `stream_options`가 안 실린다 — `uv run pytest tests/unit/infrastructure/llm/test_models.py -q -k stream`
- [ ] 블록 리스트 content에서 이력 크기가 텍스트 길이로만 세어진다 — `uv run pytest tests/unit/infrastructure/agent/context -q -k size`
- [ ] 캐시 쓰기 토큰이 쌓이고 `cache_write_ratio` score가 나온다 — `uv run pytest tests/unit/infrastructure/observability -q -k cache`
- [ ] 검사 넷이 통과한다 (지금 기준선: 단위 1768 passed · mypy 0 · ruff 0 · 계약 7 kept) — `harness/current/bin/wf checks`
- [ ] 실물 호출 한 번에서 토큰이 흐르고 usage 키가 실린다 — `uv run pytest -m eval -q -k responses` (**과금된다. 한 번만 돈다**)
- [ ] 여덟 자리마다 왜 그 모델·강도인지 yml 주석 한 줄이 있다 — `grep -c '^  #' src/heymoa/infrastructure/config/profiles.yml src/heymoa/infrastructure/config/sections.yml` (사람이 읽고 판정한다)
- [ ] 전환 전후 `ttft_seconds`·`cache_hit_ratio` 비교가 이슈 댓글에 있다 — **불가**. 배포 뒤 Langfuse score 조회가 필요하고 명령으로 못 가린다. 조회 방법은 `docs/issues/APP-319-latency-breakdown/findings.md`의 「조회 명령」과 같다
- [ ] provider 경로의 `cache_hit_ratio`가 0이 아니다 — **불가**. 우리 score는 턴 단위 합계라 노드별로 안 갈린다. Langfuse generation observation을 사람이 봐야 한다. 다만 `linear.issues` 도구 스키마가 1,443 토큰이라 **프리픽스는 이미 캐시 최소 조건을 넘는다**
