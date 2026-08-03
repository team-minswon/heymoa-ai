# APP-353 그래프 쪽 검토 — `ChatLiteLLM` → `ChatOpenAI(use_responses_api=True)`

근거는 전부 이 워크트리에 설치된 `langchain-openai 1.4.0` · `langchain-core 1.5.0` ·
`openai` SDK 소스와 context7의 `/websites/reference_langchain`이다. API를 실제로 부르지는 않았다.
못 확인한 것은 맨 아래에 모았다.

```mermaid
flowchart LR
    A["노드 `ainvoke`"] --> B{"`_should_stream`<br/>core:565"}
    B -->|"`streaming=True`"| C["`ChatOpenAI._astream`<br/>base:3504"]
    C -->|"`_use_responses_api`"| D["`_astream_responses`<br/>base:1535"]
    D --> E["`on_llm_new_token`<br/>base:1589"]
    E --> F["LangGraph `messages` 모드"]
    F --> G["`GraphEvents.messages`<br/>`stream/events.py:76`"]
    G --> H["SSE `TextDelta`"]
```

## 짚은 것

### 1. reasoning item이 `id`로 checkpoint에 굳어서 스레드를 영구히 죽일 수 있다

가장 비싼 것이다. Responses API에서 돌아온 `AIMessage`를 다음 왕복의 입력으로 되돌릴 때,
`_construct_responses_api_input`이 reasoning 블록과 assistant message 블록을 **서버에 저장된
item id 참조**로 다시 실어 보낸다.

- `.venv/.../langchain_openai/chat_models/base.py:4658-4660` — `store`가 `False`가 아니면
  `{"type": "reasoning", "id": "rs_..."}`를 그대로 input에 넣는다
- 같은 파일 `4653-4654` — assistant message item도 `store is not False`면 `id`(`msg_...`)를 붙인다
- `store` 기본값은 `None`(`base.py:1040`)이고, docstring(`4556-4559`)이 "None은 저장된 것으로 취급"이라고 못박는다

우리는 이력을 **Postgres checkpointer**에 영구 보관한다. 그래서 이 id들이 우리 DB에 남고,
서버 쪽 item이 만료된 뒤(또는 ZDR·store 비활성 조직에서) 그 스레드를 이어가면 매 턴 400이 난다.
사용자가 복구할 방법이 없다. `context/history.py:17-26`이 적어 둔 `ABORTED` 함정과 정확히 같은 계열이고,
그때와 달리 우리가 사후에 고칠 수단이 없다.

**어떻게 하면 되나**: 둘 중 하나를 spec에서 명시적으로 고르고 근거를 적는다.

| 안 | 무엇이 되나 | 대가 |
|---|---|---|
| `store=False` | reasoning 블록·message id가 입력에서 빠진다(`4653`·`4659`). 이력의 원본이 우리 checkpoint 하나가 된다 | 도구 왕복 사이 reasoning 연속성을 잃는다 |
| `store=False, include=["reasoning.encrypted_content"]` | reasoning이 암호화 블롭으로 실려서 서버 상태에 안 기댄다 | 블롭이 checkpoint에 쌓인다. **아래 2번이 같이 터진다** |

기본값(`store=None`)을 그냥 두는 것은 세 번째 안이 아니라 위 실패를 받아들이는 것이다.

### 2. `_size()`가 reasoning 블록까지 글자로 세서 이력 예산이 무너진다

`context/history.py:152-153`이 `len(str(message.content))`로 이력 크기를 잰다.
지금은 `content`가 문자열이라 이 값이 곧 본문 길이다. Responses로 바꾸면 `content`가 블록 리스트가 되고,
`str()`에 `{'type': 'reasoning', 'id': ..., 'summary': [...]}` 같은 JSON 껍데기가 통째로 들어간다.
1번의 두 번째 안을 고르면 base64 암호화 블롭까지 세어진다.

결과는 조용하다. `MAX_HISTORY_CHARS = 24_000`(`history.py:37`)을 실제 대화보다 훨씬 일찍 넘겨서
`_summarize`가 앞 대화를 접는다. 답 품질이 떨어지는데 로그에는 아무것도 안 남는다.

**어떻게 하면 되나**: `_size`를 `text_of(message.content)` 기준으로 바꾼다.
`infrastructure/agent/text.py`가 이미 그 함수다. spec의 「걸쳐 있는 것」에 `history.py`를 적는다.

### 3. `stream_options={"include_usage": True}`는 Responses에서 쓰레기 인자다

- `_astream_responses`(`base.py:1535-1595`)는 `stream_options`를 **아예 안 건드린다**.
  chat completions 경로(`base.py:1891-1893`)만 그것을 붙인다
- Responses의 `StreamOptions`에는 `include_obfuscation` 하나뿐이다
  (`openai/types/responses/response_create_params.py:393-405`). `include_usage`라는 키가 없다
- 사용량은 `response.completed` 청크에서 온다(`base.py:5083-5097` → `_create_usage_metadata_responses` `4185-4218`)

즉 `stream_usage`도 `stream_options`도 Responses에서는 손잡이가 아니다. **아무것도 안 해도 usage가 실린다.**

그리고 `ChatLiteLLM`과 달리 `ChatOpenAI`는 모르는 인자를 조용히 버리지 않는다.
`_build_model_kwargs`(`base.py:1127-1130`)가 `model_kwargs`로 옮기고, `_default_params`(`1363-1368`)가
그것을 payload에 그대로 병합한다. 남겨두면 요청에 실려 나간다.

**어떻게 하면 되나**: `stream_options`를 지운다. `tests/unit/infrastructure/llm/test_models.py`의
`test_토큰_사용량을_켠다`와 `test_모르는_인자는_조용히_사라진다`는 전제가 사라지므로 같이 다시 쓴다
(후자는 반대 성질, 즉 "모르는 인자가 payload로 새어 나간다"를 지키는 테스트가 되어야 한다).

`metrics.record_usage`(`observability/metrics.py:126-132`)가 읽는 키는 그대로 맞는다.
`_create_usage_metadata_responses`가 `input_token_details.cache_read`(`4204`)와
`output_token_details.reasoning`(`4198`)을 낸다. **단** `service_tier`를 `priority`/`flex`로 주면
키에 접두사가 붙어(`4196`) 지표가 통째로 0이 된다. 지금 안 쓰니 지금은 문제없고, 쓰게 되면 깨진다.

### 4. `output_version`을 안 박으면 환경 변수 하나로 content 모양이 바뀐다

`output_version` 필드 기본값이 `from_env("LC_OUTPUT_VERSION", default=None)`이다(`base.py:1098-1100`).
`None`은 스트리밍 변환기가 `"responses/v1"`로 해석하지만(`base.py:5037-5041`), 환경에
`LC_OUTPUT_VERSION`이 있으면 우리 코드 한 줄 안 고치고 `AIMessage.content` 모양이 바뀐다.
`v0`이면 reasoning이 `additional_kwargs`로 가고 content가 문자열이 된다(`5237-5241`).

**어떻게 하면 되나**: `output_version="responses/v1"`을 생성자에 명시한다. 문서도 새 앱에 이것을 권한다
(context7 `/websites/reference_langchain`, "ChatOpenAI with Responses API and output_version").

### 5. 그 밖에 설계에 한 줄씩 적어야 하는 것

- `reasoning_effort`는 `model_kwargs`가 아니라 실제 필드다(`base.py:787`).
  Responses payload에서 `reasoning={"effort": ...}`로 자동 변환된다(`base.py:4282-4283`).
  `model_kwargs`로 넘겨도 결과는 같지만, 필드로 두어야 타입이 지킨다
- `request_timeout`은 `timeout` alias(`base.py:725-727`), `api_base`는 `base_url` alias(`703`)다
- 새 손잡이가 하나 생긴다. `stream_chunk_timeout` 기본 120초(`base.py:1566`, `1134-1143`).
  청크 간 무응답 상한이라 `REQUEST_TIMEOUT_SECONDS`와 의미가 다르다. 기본값으로 둬도 되지만 안다고 적어둔다
- `llm/registry.py:20,22`가 캐시 dict과 반환 타입을 `ChatLiteLLM`으로 박아 뒀다.
  OpenAI만 바꾸면 `BaseChatModel`로 넓히고 `models.build` 안에서 모델 이름으로 가른다.
  `models.py`의 "이름이 곧 provider" 주석이 이번에 반쯤 거짓이 되므로 같이 고친다
- 분석 경로(`analysis/section.py:70`)도 같은 `registry`를 쓴다. `gpt-5` 섹션 셋이 같이 Responses로 넘어간다.
  spec의 범위에 이걸 적었는지 확인한다. 「하려는 것」이 채팅뿐이면 `build`의 분기 조건이 그것을 갈라야 한다

## 물은 것에 대한 답

**1. `messages` 스트림에 토큰이 흐르려면**

`streaming=True`를 그대로 유지한다. 이름이 같고 역할도 같다.
`langchain_core/language_models/chat_models.py:565-569`가 `"streaming" in self.model_fields_set`이고
`True`면 스트리밍 경로를 탄다고 정한다. 그 뒤 `ChatOpenAI._astream`(`base.py:3504-3513`)이
`_use_responses_api`로 갈라 `_astream_responses`를 부르고, 거기서 청크마다
`await run_manager.on_llm_new_token(...)`(`base.py:1589`)이 돈다.
LangGraph의 `messages` 모드가 잡는 것이 이 콜백이다.

SSE `TextDelta`가 나오는 자리는 `infrastructure/agent/stream/events.py:76-81`이다.
`AIMessageChunk`이고 `text_of`가 빈 문자열이 아니고 노드가 `roles.answers`면 `TextDelta`를 낸다.
`session.py:100-108`이 `stream_mode=list(MODES)` · `subgraphs=True`로 그 스트림을 돌린다.
**이 경로는 그대로 돈다.** 청크 타입도 `AIMessageChunk`으로 같다(`base.py:5228`).

`stream_usage`는 Responses 경로에 안 걸린다(위 3번). `stream_options`는 지운다.

**2. content가 리스트 블록으로 올 때**

`text_of`(`agent/text.py:13-28`)는 `{"type": "text"}` 블록만 이어 붙인다. Responses 스트림의 텍스트 델타가
정확히 그 모양이고(`base.py:5051-5053`), reasoning은 `{"type": "reasoning", ...}`(`5188-5224`),
도구 호출은 `{"type": "function_call", ...}`(`5131-5141`)이라 둘 다 걸러진다.
**추론 요약이 사용자에게 새지 않는다.** 손 안 대도 된다.

`TURN_CONTENT` 누적(`orchestrator/model.py:60`, `providers/nodes/model.py:62`)도 그대로다.
`response.completed` 청크는 usage와 metadata만 싣고 content는 빈 리스트라(`base.py:5083-5101`)
같은 문장이 두 번 더해지지 않는다.

`response.tool_calls` 분기(`providers/nodes/model.py:58`)도 그대로다. tool call은
content 블록과 별개로 `tool_call_chunks`(`base.py:5122-5130`)로 오고, 그것이 `tool_calls`로 합쳐진다.

`output_version`은 필요하다. 값이 아니라 **명시**가 필요하다(위 4번).

**3. checkpointer 직렬화**

블록은 `model_dump(exclude_none=True, mode="json")` 결과(`base.py:5191`)라 전부 JSON 값이다.
`JsonPlusSerializer`가 삼킨다. **직렬화 자체는 안 깨진다.**

깨지는 것은 역방향, 즉 다음 왕복에 그 블록을 다시 보낼 때다. 위 1번이 그것이다.
`_pop_index_and_sub_index`(`base.py:4660`, `4677`)가 청크 병합용 `index` 키는 떼어 주므로
그쪽은 걱정 안 해도 된다.

다음 왕복에 reasoning item이 **필요한가**: OpenAI는 도구 왕복 사이에 reasoning을 되돌려 주면
추론을 이어 쓸 수 있게 되어 있고, LangChain은 `store` 값 하나로 그것을 켜고 끈다(`4658-4660`).
필수는 아니다. 빼면 400이 나는 것이 아니라 품질·토큰이 달라진다.
반대로 넣으면 1번의 위험을 안는다. **그래서 이건 성능과 안정성의 저울질이고 spec이 골라야 한다.**

기존 checkpoint(ChatLiteLLM 시절의 문자열 content `AIMessage`)는 별도 분기로 안전하게 변환된다
(`base.py:4693-4706`, id 없이 `output_text`로). 마이그레이션은 필요 없다. 코드로만 확인했고 실행은 안 했다.

**4. `parallel_tool_calls=False`와 `bind_tools`**

먹는다. `bind_tools`가 `kwargs["parallel_tool_calls"]`에 넣고(`base.py:2241-2242`),
`_construct_responses_api_payload`(`4275-4331`)가 그 키를 떼지 않으며,
Responses API가 `parallel_tool_calls`를 받는다(`openai/types/responses/response_create_params.py:140`).
도구 스키마는 chat 모양에서 responses 모양으로 자동 변환된다(`base.py:4302-4330`).

## 문제 없는 것

- **`toolCredentials` 경로.** `session.py:135-145`의 `configurable`에 `thread_id`만 있고,
  자격증명은 `context=`로만 흐른다(`session.py:100-105`, `providers/nodes/model.py:41`).
  이 이슈는 모델 생성자만 건드리므로 여기에 안 닿는다
- **노드를 늘릴 때 그래프 빌드를 고치는가.** 모델 교체는 `llm/models.py` 한 곳이고
  `registry.py`가 캐시만 한다. 노드 수와 무관하다
- **스트림 번역기.** `stream/events.py`는 노드 이름도 모델도 모른다. 청크 타입과 블록 모양만 보는데
  둘 다 안 바뀐다
- **스트림이 끊겼을 때.** `context/history.py:61-96`의 `_answered`가 답 없는 `tool_call`을 메운다.
  Responses에서도 `function_call`은 `tool_calls`로 올라오므로 이 보정이 그대로 걸린다.
  다만 그 뒤 이력에 남는 reasoning item id는 위 1번의 대상이다
- **`text_of`가 추론을 사용자에게 흘릴 위험.** 안 흘린다. 위 2번

## 확인 못 한 것

- 실제 API 호출을 한 번도 안 했다. 아래 넷은 코드와 타입 정의로만 추론한 것이다
- `stream_options={"include_usage": True}`를 Responses로 보내면 400이 나는지, 조용히 무시되는지.
  SDK 타입에 그 키가 없다는 것까지만 봤다
- `reasoning_effort`의 우리 값들(`spec.effort.value`)이 Responses에서 전부 받아들여지는지.
  특히 `minimal`을 못 봤다
- 일부 추론 모델이 Responses에서 `parallel_tool_calls`를 거부하는지.
  `disabled_params`라는 탈출구가 있다는 것(`base.py:998-999`)은 그런 사례가 있다는 뜻이지만 확인 못 했다
- `ChatOpenAI`가 api key 없이 생성될 때 그 자리에서 죽는지. `registry.py:25`가 미리 만드는 구조라
  키 없는 개발·테스트 환경에서 기동이 달라질 수 있다
- Langfuse 프롬프트 링크(`llm/prompts.py:91-93`의 `ChatPromptTemplate | model`)가
  블록 리스트 content에서도 그대로 붙는지
- `docs/issues/APP-353-responses-api/spec.md`가 아직 템플릿 상태다. 설계 문장을 못 읽었으므로
  이 글은 코드만 보고 쓴 것이고, spec이 채워지면 범위(분석 경로 포함 여부, `store` 선택)를 다시 봐야 한다
