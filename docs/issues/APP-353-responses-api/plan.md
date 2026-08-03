# Responses API 전환과 gpt-5.6 이관 — 구현 계획

## 순서 <!-- designer -->

```mermaid
flowchart LR
    T1[1 모델 두 갈래] --> T2[2 이력 크기]
    T1 --> T3[3 캐시 쓰기 계측]
    T2 --> T4[4 yml 두 자리와 주석]
    T3 --> T4
    T4 --> T5[5 실물 호출 한 번]
```

1이 먼저인 것은 2와 3이 1이 만든 응답 모양(블록 리스트 content, `cache_creation` 키)을
전제로 하기 때문이다. **2와 3은 서로 안 기댄다.** 4는 5.6을 쓰는 자리를 만드는 것이라
1이 끝난 뒤여야 하고, 5는 전부 올라간 뒤 실물로 한 번 확인하는 것이라 마지막이다.

커밋은 태스크마다 하나다. 배포 뒤 문제가 생겼을 때 무엇 때문인지 가르려면 되돌리는 단위가
태스크와 같아야 한다.

## 태스크 <!-- designer -->

### 1. OpenAI와 Bedrock 두 갈래

- **고칠 것**: `src/heymoa/infrastructure/llm/models.py`,
  `src/heymoa/infrastructure/llm/registry.py`,
  `tests/unit/infrastructure/llm/test_models.py`,
  `tests/unit/infrastructure/llm/test_registry.py`
- **무엇을**: `build()`가 모델 이름이 `bedrock/`으로 시작하면 지금 `ChatLiteLLM`을 그대로
  만들고, 아니면 `ChatOpenAI(use_responses_api=True, output_version="responses/v1",
  store=False, reasoning_effort=..., timeout=..., base_url=..., streaming=True)`를 만든다.
  `stream_options`는 OpenAI 분기에 안 넣는다. 반환 타입과 `registry`의 캐시 dict을
  `BaseChatModel`로 넓힌다. spec 「설계」의 인자 대응표가 이 태스크의 명세다.
  기존 테스트 중 `test_토큰_사용량을_켠다`와 `test_모르는_인자는_조용히_사라진다`는
  Bedrock 분기의 것으로 옮기고, OpenAI 분기에는 반대 성질(모르는 인자가 payload로 새어
  나간다)을 지키는 테스트를 둔다
- **덮는 케이스**: spec 「테스트 케이스」의 1, 2, 3, 4, 5, 6, 12
- **검증**: `uv run pytest tests/unit/infrastructure/llm -q`를 돌려서 두 분기 테스트가
  다 통과하면 됩니다. `uv run mypy`가 `BaseChatModel`로 넓힌 자리에서 아무 것도 안 내야 합니다

### 2. 이력 크기를 텍스트 기준으로

- **고칠 것**: `src/heymoa/infrastructure/agent/context/history.py`,
  `tests/unit/infrastructure/agent/context/test_history.py`
- **무엇을**: `_size`가 `len(str(message.content))` 대신 `text.text_of(message.content)`의
  길이를 세게 한다. Responses 응답의 content가 블록 리스트라, 지금 계산은 JSON 껍데기까지
  세어서 24,000자 예산을 실제 대화보다 훨씬 일찍 넘긴다. 로그에 아무것도 안 남고 답 품질만
  떨어지는 자리다
- **덮는 케이스**: spec 「테스트 케이스」의 7, 8
- **검증**: `uv run pytest tests/unit/infrastructure/agent/context -q`를 돌려서, reasoning
  블록이 섞인 이력이 문자열 이력과 같은 지점에서 접히면 됩니다

### 3. 캐시 쓰기 토큰 계측

- **고칠 것**: `src/heymoa/infrastructure/observability/metrics.py`,
  `tests/unit/infrastructure/observability/test_metrics.py`
- **무엇을**: `record_usage`가 `input_token_details["cache_creation"]`을
  `cache_write_tokens`에 누적하고, 로그 한 줄과 Langfuse score에 `cache_write_ratio`
  (`cache_write_tokens / prefill_tokens`)를 더한다. 프리필이 0이면 score를 안 낸다.
  5.6부터 쓰기가 uncached의 1.25배라 `cache_hit_ratio` 하나로는 요금이 올랐는지 내렸는지
  판정이 안 된다
- **덮는 케이스**: spec 「테스트 케이스」의 9, 10, 11
- **검증**: `uv run pytest tests/unit/infrastructure/observability -q`를 돌려서 세 케이스가
  통과하면 됩니다. `cache_creation`이 없는 usage에서 예외가 안 나는 것을 같이 봅니다

### 4. yml 두 자리 교체와 여덟 자리 주석

- **고칠 것**: `src/heymoa/infrastructure/config/profiles.yml`,
  `src/heymoa/infrastructure/config/sections.yml`
- **무엇을**: `gpt-5-mini`인 두 자리(`profiles.yml`의 note orchestrator, `sections.yml`의
  overview 섹션)를 `gpt-5.6-luna`로 바꾼다. 여덟 자리 전부에 왜 그 모델과 강도인지 한 줄
  주석을 단다. `gpt-5` 여섯 자리는 값을 안 바꾸고 주석만 단다 — 왜 안 바꿨는지(실측 없음,
  Terra가 더 비쌈)를 그 줄에 적는다
- **덮는 케이스**: spec 「테스트 케이스」에 해당 없음. 정책 값 변경이라 단위 테스트가
  판정할 것이 없다. 판정은 태스크 5의 실물 호출과 배포 뒤 Langfuse가 한다
- **검증**: `uv run pytest -m "not eval and not integration and not e2e" -q`가 1768건
  그대로 통과하면 됩니다 (정책 로딩이 새 모델 이름을 거부하지 않는지 확인하는 것입니다)

### 5. 실물 호출 한 번

- **고칠 것**: `tests/evaluation/` 아래 새 파일 하나
- **무엇을**: `eval` 마커를 단 테스트 하나로 `ChatOpenAI` 분기 실물에 짧은 턴을 흘려서
  (a) `TextDelta`가 두 번 이상 나오는가, (b) `usage_metadata["input_token_details"]`에
  `cache_read` 키가 있는가를 본다. **이 전환이 깨지는 방식이 전부 조용해서** 대본 모델로는
  구조적으로 못 잡는다 — `text_of`는 모르는 블록을 버리고, `stream/events.py`는 빈 텍스트면
  그냥 돌아가고, `metrics`는 없는 값을 0으로 센다. 이 레포가 같은 자리에서 두 번 물렸다
- **덮는 케이스**: spec 「테스트 케이스」의 13
- **검증**: `uv run pytest -m eval -q -k responses`를 **한 번만** 돌려서 통과하면 됩니다.
  과금되므로 반복하지 않고, 결과를 이슈 댓글에 남깁니다

## 반박에 대한 답 <!-- designer -->

| 반박 | 어떻게 했나 |
|---|---|
| 1. 클라이언트를 갈아끼우는데 깨지는 방식을 단위 테스트가 못 잡는다 (치명) | 받아들였다. 태스크 5를 만들어 실물 호출 한 번을 범위에 못 박았고, spec 「어떻게 검증하나」에 "대본은 구조적으로 못 잡는다"를 근거와 함께 적었다. 확인 항목 둘(TextDelta 2회 이상·`input_token_details` 키 존재)도 반박이 제시한 그대로다 |
| 2. `reasoning_effort`·`stream_options`·`api_base`·`request_timeout` 이름이 `ChatOpenAI`에서 안 통한다 | 받아들였다. spec 「설계」에 여덟 줄짜리 인자 대응표를 넣고 근거 줄 번호를 달았다. `stream_options`는 Responses 경로가 안 쓰고 `ChatOpenAI`가 payload로 실어 보내므로 **없앤다**. 빈 `base`(`test_models.py:64-66`)도 케이스 5로 남겼다 |
| 3. `spec.prompt`는 실제 캐시 프리픽스 경계와 다르다 | 받아들였고 더 나아가 **`prompt_cache_key`를 통째로 뺐다.** 반박이 짚은 경계 어긋남(분석 셋은 프리픽스가 같은데 키가 갈리고 채팅은 반대)에 더해, 우리 총 트래픽이 score 299건이라 라우팅 힌트의 값이 안 보인다. 「하지 않는 것」과 「검토한 다른 안」에 적고 후속으로 넘겼다 |
| 4. 요청별 값을 클라이언트 인스턴스에 굽는다. 기존 테스트가 정반대를 못 박아 뒀다 | 받아들였다. 3번을 빼면서 레지스트리 캐시 키를 안 건드린다. `test_registry.py:32-37`("프롬프트는 호출 인자이지 클라이언트의 성질이 아닙니다")이 그대로 산다. 태스크 1에서 넓히는 것은 타입뿐이다 |
| 5. 1,024 토큰을 단위 테스트로 고정해도 프로덕션 프롬프트는 Langfuse에서 온다 | 받아들였다. 프롬프트 증량 자체를 뺐으므로 그 테스트도 안 만든다. **반박의 근거는 옳고 결론보다 세다** — 프롬프트 길이를 단위 테스트로 지키려는 시도는 앞으로도 fallback만 지킨다 |
| 6. "실측 없음"으로 모델·effort는 보류하면서 실측 없이 프롬프트를 열 배로 늘린다 | 받아들였다. 게다가 llmops 계수 결과 `linear.issues` 도구 스키마만 1,443 토큰이라 **프리픽스가 이미 1,024를 넘는다**. 이슈의 전제가 틀렸다. github은 손익분기가 핸드오프당 4.1회라 `tool_roundtrips` 분포를 본 뒤로 미뤘다. `Effort` 값 확대도 쓰는 자리가 0이라 뺐다 |
| 7. 6항목이 한 PR이고 목표 지표에 판정 명령이 없다 | 절반 받아들였다. 범위를 6항목에서 5태스크로 줄이고 태스크마다 커밋을 하나로 갈라 되돌리는 단위를 만들었다. 다만 **PR을 쪼개지는 않는다** — 태스크 2·3은 태스크 1이 만든 응답 모양 때문에 생기는 회귀라 따로 병합하면 그 사이 배포가 깨진다. 판정 명령은 성공 기준에 붙였고, 명령으로 못 가리는 두 줄은 "불가"로 적고 대신 볼 Langfuse 조회를 가리켰다 |
| 8. Bedrock 경로는 안 물린다 (종이호랑이) | 받아들였다. 그래서 Bedrock은 코드를 안 고치고 케이스 3으로 지금 인자가 그대로인지만 지킨다. "`fast`가 어느 파라미터로 내려가는지 적으라"는 지적은 fast mode를 이번에 빼면서 없어졌다 — 뺀 이유는 `service_tier`가 usage 키에 접두사를 붙여 우리 캐시 지표를 0으로 만들기 때문이다 |
