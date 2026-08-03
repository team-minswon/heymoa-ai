# Responses API 전환과 프롬프트 캐시 — 설계 반박

## 무엇을 봤나

`docs/issues/APP-353-responses-api/spec.md`는 **아직 템플릿 그대로다**(107줄, 주석 덩어리와
`<이슈 제목>` 자리표시자가 그대로 있다). 그래서 「지금 어떻게 생겼나」·「성공 기준」·
「되돌리는 조건」 절을 문서와 대조하지 못했고, 반박 대상은 프롬프트로 전달된 설계 6항목이다.
spec이 채워지면 아래 3·5·7번은 그 문서와 다시 대조해야 한다.

읽은 코드는 이렇다.

- 모델 조립: `src/heymoa/infrastructure/llm/models.py`, `registry.py`, `caching.py`, `prompts.py`
- 호출 자리: `src/heymoa/infrastructure/agent/orchestrator/model.py`,
  `.../agent/orchestrator/binding.py`, `.../agent/providers/nodes/model.py`
- 스트림·계측: `src/heymoa/infrastructure/agent/stream/events.py`,
  `src/heymoa/infrastructure/agent/text.py`,
  `src/heymoa/infrastructure/observability/metrics.py`
- 설정: `src/heymoa/infrastructure/config/{profiles,sections,prompts}.yml`,
  `config/settings.py:77`, `container.py:128-149`
- 기존 판정: `tests/unit/infrastructure/llm/test_models.py`, `test_registry.py`
- `docs/decisions/` 열 장의 제목 — litellm 채택이나 모델 클라이언트에 관한 ADR은 없다

안 본 것은 맨 아래에 있다.

## 반박

### 1. 클라이언트를 갈아끼우는데, 그것이 깨지는 방식을 단위 테스트가 못 잡는다

- **갈래**: 호랑이
- **심각도**: 치명
- **무엇이 깨지나**: `ChatOpenAI(use_responses_api=True)`가 토큰 콜백을 안 내거나, 응답
  content 블록의 `type`이 `"text"`가 아니거나, `usage_metadata`에 `input_token_details.cache_read`가
  안 실리는 경우. 셋 다 **예외가 안 나고 조용히 지나간다.** 화면이 빈 채로 턴이 끝나거나,
  이 이슈가 개선하려는 `cache_hit_ratio`가 0으로 찍힌다.
- **근거**: `text.py:13-28`은 `type == "text"`가 아닌 블록을 전부 버리고, `events.py:76-78`은
  빈 텍스트면 그냥 `return`한다. `metrics.py:126-132`는 `_count`(260-265)로 감싸서 없는 값을
  0으로 센다. 그리고 이 레포는 이미 두 번 여기서 물렸다 —
  `test_models.py:31-41`("안 켜면 채팅 답이 사용자에게 한 글자도 안 갑니다 … 실제로 eval을
  돌리고서야 드러났습니다")과 `test_models.py:49-56`("실제로 `stream_usage=True`를 넘기고
  있었고 사용량이 한 번도 안 실렸습니다"). 같은 파일이 스스로 적어 둔 문장이 결정적이다 —
  **"대본 모델은 청크를 직접 내서 이 값과 무관하게 초록입니다."**
- **어떻게 피하나**: 설계의 「어떻게 검증하나」에 실물 호출 한 번을 못 박는다. 대본 없이
  `ChatOpenAI` 인스턴스로 짧은 턴을 흘려서 (a) `TextDelta`가 두 번 이상 나오는가,
  (b) `usage_metadata["input_token_details"]["cache_read"]`가 키로 존재하는가를 본다.
  이 둘이 없으면 이 이슈의 성공 여부 자체가 관측되지 않는다.

### 2. 지금 `build()`가 넘기는 인자 이름 넷이 `ChatOpenAI`에서 그대로 안 통한다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: `models.py:22-35`의 인자를 그대로 옮기면 `reasoning_effort`(모델
  kwargs가 아니라 명시 필드), `stream_options`(Responses API에는 없는 파라미터),
  `api_base`(`base_url`), `request_timeout`(`timeout`)에서 갈린다. 좋게 끝나면 기동 시
  `ValueError`이고, 나쁘게 끝나면 조용히 무시돼서 1번 증상이 된다.
- **근거**: `models.py:27,28,34`가 넷을 전부 쓴다. 설계 1항은 "아니면 `ChatOpenAI(...)`"
  한 줄뿐이라 이 매핑을 누가 정하는지가 안 적혀 있다. `test_models.py`의 여섯 단언이
  전부 `ChatLiteLLM` 필드 이름에 붙어 있어서 분기가 생기면 그대로 못 쓴다.
  **`langchain_openai` 쪽 동작은 설치본을 못 열어 확인 못 했다**(사유는 아래 「안 본 것」).
- **어떻게 피하나**: 설계에 두 분기의 인자 대응표를 적고, `test_models.py`를 분기마다
  한 벌씩 두는 것을 범위에 넣는다. `.env.example`의 빈 문자열 `base`
  (`test_models.py:64-66`)가 새 분기에서도 기본 엔드포인트로 떨어지는지도 같이 짚는다.

### 3. `spec.prompt`는 실제 캐시 프리픽스의 경계와 다르다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 프리픽스는 `[도구 스키마] → 지시 → 근거 → 이력` 순이다. 이 중
  **도구는 사용자의 연동 상태로 갈리고**(`binding.py:30-32`, `profile.connected(credentials)`),
  **근거 블록은 노트마다 다르다**(`orchestrator/model.py:39-42`, `retriever.block`).
  `chat/note` 하나에 전 사용자·전 노트가 들어가므로, 같은 키를 공유하는 요청 대부분은
  시스템 지시 네 줄(1,024 토큰 미만)까지만 프리픽스가 같다. 정작 캐시가 아까운 큰 덩어리
  (whole_note 근거 + 최대 24,000자 이력)는 **같은 대화 안에서만** 반복되는데, 키가
  프롬프트 이름이라 그 대화의 연속된 턴이 서로 붙는 보장이 없다.
- **근거**: `binding.py:1-6`의 docstring이 이미 "프롬프트 캐시는 **대화 단위**로 유지됩니다"라고
  적어 뒀다. 설계가 고른 키의 단위는 대화가 아니라 프롬프트 이름이다. `profiles.yml`은
  프로필 셋뿐이라 채팅 트래픽 전부가 키 세 개로 몰린다 — OpenAI가 키당 트래픽이 몰릴 때
  접미사로 쪼개라고 안내하는 바로 그 모양이다(안내 문구 자체는 확인 못 함, 추측).
- **어떻게 피하나**: 키의 단위를 프리픽스가 실제로 같은 단위(대화 또는 노트)로 잡고,
  프롬프트 이름은 접두사로만 쓴다. "새 설정이 없다"는 것이 이 항목의 근거인데,
  `chatId`도 새 설정이 아니라 이미 요청에 들어 있다.

### 4. 요청마다 다른 값을 클라이언트 인스턴스에 굽는다 — 기존 테스트가 정반대를 못 박아 뒀다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: `ModelRegistry` 키를 `(model, effort, prompt)`로 넓히면
  `prompt_cache_key`가 생성 시점 값으로 굳는다. 3번대로 키 단위를 대화로 바꾸고 싶어지는
  순간 레지스트리가 대화 수만큼 클라이언트를 만들게 되거나, 설계를 되돌려야 한다.
  즉 이 선택은 3번의 수정 경로를 스스로 막는다.
- **근거**: `test_registry.py:32-37`의 이름과 docstring이 그대로다 —
  `test_프롬프트가_달라도_같은_인스턴스다`, **"프롬프트는 호출 인자이지 클라이언트의
  성질이 아닙니다."** 설계 2항은 이 테스트를 뒤집는데, 왜 뒤집는지가 없다. 뒤집힌 원칙을
  근거 없이 갈아엎는 것이 이 레포가 ADR을 요구하는 자리다.
- **어떻게 피하나**: 호출 자리에서 넘긴다(`call_linked`에 이미 `config` 통로가 있고,
  `orchestrator/model.py:45`가 `bind_tools`로 이미 바인딩을 만들고 있다). 레지스트리와
  그 테스트를 안 건드리는 쪽이 diff도 작다.

### 5. 1,024 토큰을 단위 테스트로 고정해도 프로덕션 프롬프트는 그 파일이 아니다

- **갈래**: 호랑이
- **심각도**: 높음
- **무엇이 깨지나**: 운영에서 실제로 쓰는 프롬프트는 Langfuse의 `label="production"`
  버전이다. `prompts.yml`은 **fetch 실패 시의 fallback**일 뿐이다. tiktoken 테스트는
  fallback의 길이만 고정하므로, 누가 Langfuse에서 프롬프트를 줄이면 캐시 최소 길이가
  조용히 깨지고 CI는 초록이다. 검사가 지키지 않는 것을 지킨다고 믿게 된다.
- **근거**: `prompts.py:52-64`(`get_prompt(..., label="production", fallback=...)`),
  `container.py:137`이 `_prompts(settings.observability)`로 Langfuse 소스를 고른다.
- **어떻게 피하나**: 이 보장을 테스트로 주장하지 않거나(길이는 프롬프트 관리 쪽 규약으로
  옮긴다), 실측 지표(`cache_hit_ratio`)를 판정 수단으로 삼는다. 지금 형태의 단위 테스트는
  안심만 준다.

### 6. "실측이 없어서" 여섯 자리는 안 건드리면서, 실측 없이 프롬프트를 열 배로 늘린다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: 4·6항의 보류 근거는 "실측이 없음"이다. 그런데 5항은 실측 없이
  provider 프롬프트를 4줄에서 1,024 토큰 위로 늘린다. 방향이 반대인 데다 셋이 겹친다.
  ① provider 호출은 근거가 비어 있고(`providers/nodes/model.py:49-52`) 이력도 `task`
  하나뿐이라 총 프리필이 원래 작다 — 늘린 1,000 토큰이 오히려 호출당 프리필의 대부분이
  된다. ② 캐시 쓰기가 uncached의 1.25배라면, handoff가 드물어 TTL 안에 재사용이 안 되는
  구간에서는 순손실이다. ③ 지시를 "안정적으로" 늘리는 것은 프롬프트 품질 변경이고,
  `providers/*` 프롬프트는 도구를 부르는 자리라 회귀가 사용자에게 바로 보인다.
  게다가 토큰 하한 테스트는 **앞으로 프롬프트를 다듬어 줄이는 것을 CI가 막는다.**
- **근거**: `prompts.yml:34-44`(4줄), `sections.yml`·`profiles.yml`의 자리 여덟,
  설계 4·6항의 보류 사유.
- **어떻게 피하나**: 순서를 뒤집는다. 1·2번을 먼저 넣어 `cache_hit_ratio`를 관측 가능하게
  만들고, 프롬프트 증량은 그 수치가 "프리픽스가 짧아서 못 먹는다"를 보여준 다음에 한다.
  같은 이유로 `Effort`에 `none`·`xhigh`·`max`를 더하는 4항은 이번에 **쓰는 자리가 하나도
  없다.** 값을 늘리면 yml에 모델이 안 받는 값을 적을 수 있게 되고(`nodes.py:11`이 그러면
  호출이 터진다고 적어 뒀다), 모델별 유효성을 보는 곳은 어디에도 없다.

### 7. 무엇이 되면 성공인지 판정할 명령이 없다 — 이 이슈는 구현보다 실측이 먼저다

- **갈래**: 코끼리
- **심각도**: 높음
- **무엇이 깨지나**: 6항목이 한 PR에 들어간다 — 클라이언트 교체, 캐시 키, fast 플래그,
  effort 값 확대, 프롬프트 증량, 모델 두 자리 교체. 배포 뒤 지연이나 품질이 나빠졌을 때
  **어느 것 때문인지 가를 방법이 없다.** revert는 되지만 원인 규명이 안 되므로 사실상
  되돌린 뒤 다시 못 온다. 그리고 목표 지표인 `cache_hit_ratio`·`ttft_seconds`는 Langfuse
  score라 `uv run pytest` 같은 명령으로 판정할 수 없다(`metrics.py:232-239`).
- **근거**: `metrics.py:236-238`은 두 값을 trace score로만 낸다. 로그에는
  `prefill_tokens`·`cache_read_tokens`가 나가지만(`metrics.py:168-186`) CI가 읽는 자리는
  아니다. spec의 「성공 기준」 절이 아직 비어 있어 판정 명령을 대조할 수도 없었다.
- **어떻게 피하나**: 성공 기준의 각 줄에 판정 명령을 붙이고, 명령으로 못 가리는 줄은
  "불가"라고 적은 뒤 대신 볼 Langfuse 대시보드와 기간을 적는다. 그리고 클라이언트 교체
  (1·2)와 나머지를 분리한다 — 앞의 것은 관측 기반이고, 뒤의 것은 관측 결과를 받아야 한다.

### 8. Bedrock 경로는 안 물린다

- **갈래**: 종이호랑이
- **심각도**: 낮음
- **무엇이 깨지나**: 사실상 아무것도. `models.py:21`이 이미 "이름이 곧 provider"로 서 있고,
  `bedrock/` 분기가 지금 코드를 그대로 유지하면 인자도 스트리밍도 안 바뀐다. 레지스트리
  키가 셋으로 늘어나 인스턴스가 최대 여덟 개가 되지만, 프로필 자리가 여덟뿐이라
  커넥션 풀 걱정(`test_registry.py:12`)에 닿지 않는다. 반환 타입이 `BaseChatModel`로
  넓어지는 것도 호출 자리 둘이 이미 `BaseChatModel`을 받고 있어서
  (`orchestrator/model.py:29`, `providers/nodes/model.py:27`) 파급이 없다.
- **근거**: 위 네 파일. 남는 것 하나는 `fast`와 새 `Effort` 값이 OpenAI 전용 손잡이인데
  `NodeSpec`(`application/policies/nodes.py`)에 놓여서, Bedrock 자리에도 적을 수 있고
  적어도 아무 일이 안 일어난다는 점이다. `effort`가 이미 같은 성질이라 새로 생기는 문제는
  아니다.
- **어떻게 피하나**: 안 고쳐도 된다. `fast`가 실제로 무슨 요청 파라미터로 내려가는지만
  설계에 한 줄 적으면 된다 — 지금 설계에는 이름만 있고 매핑이 없다.

## 안 본 것

- `langchain_openai`의 설치본 소스. `ChatOpenAI`가 `model_kwargs`의 명시 필드 중복을
  어떻게 처리하는지, Responses API에서 `usage_metadata`와 content 블록 `type`이 어떤
  모양인지 확인하려 했으나 `.venv` 경로 탐색이 막혀 못 열었다. 2번의 인자 이름 넷과
  1번의 블록 `type`은 **읽어서 확인한 것이 아니라 미확인 위험**이다.
- OpenAI의 `prompt_cache_key` 문서(키당 트래픽 상한, 캐시 쓰기 과금 1.25배, 1,024 토큰
  하한). 3·6번은 프롬프트로 받은 전제를 그대로 썼다.
- `tests/evaluation/`의 실제 판정 내용. 모델 교체(6항)와 프롬프트 증량(5항)의 품질 회귀를
  eval이 잡아 주는지, eval이 과금되어 기본 실행에서 빠지는지(`addopts`의 `not eval`)만
  알고 지나갔다.
- `retriever.block`의 실제 산출물 크기와 안정성. 3번에서 "노트마다 다르다"까지는
  `orchestrator/model.py`로 확인했지만, 같은 노트에서 턴마다 바이트가 동일한지는
  `retrievers/`를 안 열었다.
- `gpt-5.6-luna`의 존재와 fast mode의 파라미터 이름. 설계가 준 이름을 그대로 뒀다.
