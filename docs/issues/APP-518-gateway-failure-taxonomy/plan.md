# 설정을 manifest 하나로 모으고, 실패를 값 하나로 번역하는 순서

- 이슈: [APP-518](https://linear.app/minswon/issue/APP-518)
- spec: docs `docs/app-518/gateway-failure-taxonomy:projects/PRO-42-OpenRouter-게이트웨이-이관/spec/APP-518/spec.md` @ `67d84e8`
  — **spec PR [docs#42](https://github.com/team-minswon/docs/pull/42) 미머지.** 구현 완료 시점에 머지하고 브랜치를 지운다
- 프로젝트 브랜치: `proj-42` ← `proj-33`
- APP 브랜치: `fix/app-518/gateway-failure-taxonomy` ← `proj-42`
- 병합: APP → `proj-42`는 squash, `proj-42` → `proj-33`은 rebase
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 합의된 구현 방식 (grill 3라운드 확정)

**가르는 규칙 하나.** 바꾸면 동작이 바뀌는 값은 전부 manifest yml로 가고, env에는
접속 정보·시크릿·환경 토글만 남는다. `settings.py`의 docstring이 이미 이 규칙을 적어
뒀는데 지키지 않는 자리가 여럿이었다 — 예외를 없앤다.

- **최상단 manifest 하나가 정본이다.** 영역별 블록을 갖고, 자리별 정책 파일을 가리킨다.
  이 파일 하나를 열면 무엇이 어떻게 도는지가 보여야 한다
- **자리별 모델 설정은 있던 파일에 둔다.** 통일하는 것은 파일이 아니라 모양이다.
  `profiles.yml`·`sections.yml`의 역할 정의는 그대로 두고, 코드와 env에 흩어져 있던
  것만 끌어온다
- **dev/prod 분기를 안 만든다.** 지금 갈릴 값이 없다. 로더 서명을 manifest 경로 한
  인자로 둬서, 나중에 다른 파일을 가리키는 것만으로 열린다
- **공통 인터페이스를 `model` 하나로 내린다.** `NodeSpec`이 그 위에 `effort`·`prompt`를
  얹는다. 임베딩은 둘 다 안 쓰므로 `NodeSpec`을 상속하지 않는다 — 안 쓰는 필드를
  물려받는 것이 LSP·ISP 위반이다
- **자리마다 서브클래스가 자기 요구 능력을 선언한다.** `required_capabilities()`는
  **인스턴스 메서드**다 — `effort=NONE`인 자리가 요구를 비울 수 있어야 한다
- **실패는 값 하나로 번역한다.** 술어 넷을 그 값을 읽는 것으로 교체하고 호출자 둘을
  같이 고친다. 안 고치면 새 갈래가 로그에서만 참이고 동작에서는 거짓이 된다
- **번역의 1차 근거는 `APIError.body`다.** `status_code`는 `APIStatusError`일 때만
  곁들인다 — 스트림 중 오류는 `status_code`가 아예 없다
- **잔액 소진은 lane을 세우지 않는다.** 세우면 되살릴 장치가 따라붙고 그것이 범위 밖이다

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 발행한 약속과 어긋나나 | 어긋나지 않는다. heymoa 내부 계약 무관이고 OpenRouter 응답 소비만이다. 밖으로 나가는 오류 코드는 갈래가 늘어도 `application/policies/failures.py`의 `LLM_PROVIDER_ERROR` 하나 그대로다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 게이트웨이 쪽은 전부 실호출로 쟀다 — `/responses`가 anthropic·google에도 동작, 허용 목록 불일치는 404, 잔액은 `/credits`(`/key`의 `limit_remaining`은 무제한 키에서 null), `service_tier: priority`와 `text.format.json_schema` 통과, `provider.only`가 **Responses 표면에서도 강제**된다(목록 밖 provider·빈 목록 둘 다 404), 토큰 상한은 **표면마다 이름이 다르다**(Responses는 `max_output_tokens`만 받고 `max_tokens`는 500 — `/models`의 `supported_parameters` 통계는 chat/completions 어휘라 이 표면에 적용되지 않는다), 임베딩은 `/models`에 0개. SDK 쪽은 코드로 확인했다 — `openai/_streaming.py:87`이 청크의 `error` 키에 `APIError(body=...)`를 올리고 `APIError`에는 `status_code`가 없다. **실시간 lane의 전환 후 지연은 안 쟀다** — `service_tier` 제거의 대가라 전환(APP-520) 뒤에 잰다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 술어 호출자는 `agent/live/classifier.py:94,96`과 `agent/analysis/timeouts.py:14` 둘뿐이다. `EMBEDDING_MODEL`을 읽는 자리가 `container/lanes.py:112`에 하나 더 있다. `POOL_CAPACITY`는 `persistence/engine.py:26`이 정의하고 `container/lanes.py:125,149`가 읽는다. 마이그레이션 없다 — DB 스키마를 안 건드린다 |
| 되돌리기 | 복구 비용은 얼마인가 | 커밋 다섯으로 자른다. ②③이 ①에 의존하고 ④⑤는 독립이라 단독 revert가 된다. 데이터가 없어서 되돌림에 정리할 상태가 없다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 허용 provider 목록의 초기값은 여전히 미정이고 구현을 안 막는다 — 빈 목록이 기동을 막는 구조만 만들고 값은 전환 전에 채운다. 나머지는 grill 3라운드로 닫혔다 |

## 무엇이 어디로 가나

**manifest로 옮기는 것.** 전부 "바꾸면 동작이 바뀌는" 값이다.

| 지금 | 어디 | 왜 지금 자리가 틀렸나 |
|---|---|---|
| `POOL_CAPACITY` | `persistence/engine.py:26` 코드 상수 | 실시간 동시 실행 상한이 여기서 파생되는데 올리려면 배포해야 한다 |
| `SAFE_LIVE_CONCURRENCY` | `container/lanes.py:125` 코드 상수 | 주석이 스스로 "정확히 3분의 1이어야 할 이유는 없다, 모자라면 내리고 밀리면 올린다"고 적어 뒀다 |
| `REQUEST_TIMEOUT_SECONDS` | `llm/models.py` 코드 상수 | 호출 상한이다 |
| `EMBEDDING_TIMEOUT_SECONDS` | `llm/embeddings.py` 코드 상수 | 같음 |
| `FETCH_TIMEOUT_SECONDS`·`MAX_RETRIES` | `llm/prompts.py` 코드 상수 | Langfuse 조회 상한이다 |
| `MAX_CONTEXT_SEGMENTS` | `policies/live.py` 코드 상수 | 역할 정의인데 파이썬에 있다 |
| `LIVE_CONTEXT_NODE`·`LIVE_MAX_COMPLETION_TOKENS` | `policies/live.py` 코드 상수 | 같음 |
| `EMBEDDING_MODEL` | env | 모델 이름이다. `settings.py`가 "모델 이름은 yml이 정한다"고 적고도 갖고 있었다 |
| `MAX_CHUNK_SIZE` | env | 임베딩 모델과 짝인 값이다 |
| `LIVE_CONTEXT_TOKEN_THRESHOLD`·`_TIME_THRESHOLD_SECONDS`·`_POLL_INTERVAL_SECONDS`·`_MAX_CONCURRENCY` | env | 배치 정책의 튜닝 값이다. 환경이 아니라 실측이 정한다 |

**env에 남는 것.** 접속·시크릿·환경 토글뿐이다.

| 남는 것 | 왜 |
|---|---|
| `GATEWAY_BASE_URL`(신설, 옛 `LLM_BASE_URL`·`EMBEDDING_BASE_URL` 둘을 대체) | 접속 주소 |
| `LLM_API_KEY`·`DATABASE_URL`·`SERVER_BASE_URL`·공유 시크릿·관측 엔드포인트 | 접속·시크릿 |
| `APP_ENV`·`LOG_LEVEL`·`LOG_DIR`·`DB_ECHO` | 환경 토글 |
| `LIVE_CONTEXT_ENABLED` | 환경 토글. 배포마다 켜고 끄는 것이라 값이 아니라 스위치다 |

## 무엇을 건드리나

| 파일 | 바뀌는 것 |
|---|---|
| `infrastructure/policies/heymoa.yml` | **신설.** 최상단 manifest. `gateway`·`runtime`·`database`·`live`·`prompts` 블록과 자리별 정책 파일 포인터 |
| `infrastructure/policies/live.yml` | **신설.** `live.py` 상수가 옮겨 온다 |
| `infrastructure/policies/live.py` | 상수가 사라진다. `configured_model_version`만 남는다 |
| `infrastructure/policies/loading.py` | manifest 로더가 생기고, 정책과 env 설정을 합성한다 |
| `application/policies/nodes.py` | 공통 인터페이스를 `model`만 든 것으로 내리고 `NodeSpec`이 얹는다. `required_capabilities()` 추가 |
| `application/policies/gateway.py`·`runtime.py` | **신설.** 게이트웨이·운영 값의 정책 타입 |
| `infrastructure/config/settings.py` | 접속·시크릿·토글만 남는다. `LlmSettings`에서 모델 이름이 빠지고 주소가 하나로 |
| `infrastructure/persistence/engine.py` | 풀 크기를 설정에서 받는다 |
| `infrastructure/llm/models.py` | provider 분기·`_bedrock`·`BEDROCK_PREFIX`·`service_tier`가 사라지고 게이트웨이 클라이언트 하나만 만든다 |
| `infrastructure/llm/registry.py` | 캐시 키가 spec 기준으로 줄어든다 |
| `infrastructure/llm/embeddings.py` | `DUMMY_KEY`·base_url 분기 제거 |
| `infrastructure/llm/failures.py` | 술어 넷 → 값 하나로 번역 |
| `infrastructure/llm/usage.py` | **신설.** 두 표면의 사용량 키를 우리 모양 하나로 |
| `infrastructure/llm/startup.py` | **신설.** 기동 검증 |
| `infrastructure/observability/metrics/units.py` | `cache_tokens`의 꼬리 탐색 제거 |
| `agent/live/classifier.py`·`agent/analysis/timeouts.py` | 번역된 값을 읽는다 |
| `infrastructure/container/` | manifest 주입, 기동 검증 호출, `SAFE_LIVE_CONCURRENCY` 제거 |
| `pyproject.toml`·`.env.example` | `langchain-litellm` 제거, 환경변수 정리 |

## 순서

```mermaid
flowchart LR
    C1["① manifest 스키마·로더<br/>공통 인터페이스·기동 검증"] --> C2["② LLM 자리 이관<br/>vendor 인자 제거"]
    C1 --> C3["③ 앱 전역 값 이관<br/>코드 상수·운영 env"]
    C4["④ 실패 번역<br/>호출자 교체·사용량 정규화"]
    C5["⑤ Bedrock 제거"]
    C1 -.독립.- C4
    C1 -.독립.- C5
```

### 1. manifest 스키마 · 로더 · 공통 인터페이스 · 기동 검증

manifest 타입과 로더를 만들고, `NodeSpec` 위아래를 가른다. 서브클래스가
`required_capabilities()`를 선언하고 기동 검증이 그것을 게이트웨이 모델 목록과 대조한다.
빈 허용 목록은 여기서 기동을 막는다.

- 검증: 로더·검증기 단위 테스트 + 검사 넷
- 되돌리기: 이 커밋만. 아직 아무 자리도 이걸 안 읽는다

### 2. LLM 자리 이관과 vendor 인자 제거

`live.py` 상수와 `EMBEDDING_MODEL`을 정책 YAML로 옮기고, `service_tier`·
`stream_options`·주소 둘을 걷어낸다. 모델 이름을 slug로 바꾼다.

토큰 상한은 **설정에 우리 이름 하나를 두고 어댑터가 표면 이름으로 번역한다.** 표면
이름을 설정에 노출하면 표면을 바꿀 때 설정을 고쳐야 한다 — 지금 표면(Responses)이
받는 것은 `max_output_tokens`다.

- 검증: 기동이 실제로 뜨는지 + `grep -rn "EMBEDDING_MODEL\|service_tier" src/` 0줄 + 검사 넷
- 되돌리기: ①과 짝으로

### 3. 앱 전역 값 이관

`POOL_CAPACITY`·`SAFE_LIVE_CONCURRENCY`·타임아웃 상수 넷·`MAX_CHUNK_SIZE`·
`LIVE_CONTEXT_*` 넷을 manifest로 옮긴다. `SAFE_LIVE_CONCURRENCY`의 파생(`// 3`)은
명시값으로 바꾸되, **설정이 풀보다 크면 잘라내는 가드는 남긴다** — 그게 없으면 상한이
아무것도 안 막는다.

- 검증: 통합 테스트(풀·lane 상한이 실제로 걸리는지) + `grep -rn "POOL_CAPACITY\|SAFE_LIVE_CONCURRENCY" src/` 0줄 + 검사 넷
- 되돌리기: ①과 짝으로

### 4. 실패 번역 · 호출자 교체 · 사용량 정규화

`APIError.body`를 1차 근거로 읽고, `previous_errors`를 가장 무거운 갈래로 접고, `raw`와
입력 조각을 지운다. 술어 호출자 둘을 고치고, 사용량 정규화로 `cache_tokens`의 꼬리
탐색을 지운다.

- 검증: 갈래별 단위 테스트(스트림 오류 포함) + `agent/live`·`agent/analysis` 기존 테스트 + 검사 넷
- 되돌리기: 이 커밋만

### 5. Bedrock 제거

- 검증: `grep -rn "bedrock\|litellm" src/ pyproject.toml` 0줄 + 검사 넷
- 되돌리기: 이 커밋만

## 마지막 관문

검사 넷을 통째로 한 번. `pair`는 안 돈다 — 호출 목적지가 안 바뀌어서 짝 검사가 새로 볼
것이 없다. eval도 무관하다(외부 호출이 전부 대역).

## 실패 경로 — tester 표적

- **스트림 오류가 갈래에 걸리는가.** `status_code` 없는 `APIError`에 `body={"code":402,…}`
  를 넣어 올렸을 때 잔액으로 식별되는가. 이번 변경의 핵심 구멍이라 정면으로 덮는다
- **`previous_errors`가 있는 실패에서 갈래를 잘못 잡지 않는가.** 마지막이 503이고 앞선
  것이 402일 때 무엇으로 판정하는가
- **`raw`와 입력 조각이 정말 안 남는가.** 로그·예외 문자열·trace 어디에도. moderation
  403뿐 아니라 **아무 갈래에서나** provider가 입력을 되비춘 경우까지
- **빈 허용 목록·없는 slug·능력 미달 모델이 각각 다른 이유로 기동을 막는가.** 하나가
  나머지를 가리지 않는가
- **`effort=NONE`인 자리가 `reasoning_effort`를 요구하지 않는가**
- **임베딩이 `NodeSpec`을 상속하지 않는데 조립이 도는가**
- **풀보다 큰 lane 상한을 설정하면 잘리는가.** 이관하면서 가드가 사라지면 회의들이
  커넥션을 다 먹고 채팅·분석까지 굶는다 — 이관 전에 있던 보호다
- **정규화된 사용량이 두 표면에서 같은 모양인가.** 캐시 토큰이 0으로 조용히 떨어지지 않는가
- **번역이 못 알아본 실패의 기본값이 옛 동작 쪽인가**

## 안 하는 것

- 호출 목적지 교체(APP-520), 사용량 지표 재연결(APP-521)
- 자리마다 쓰는 모델의 변경 — 이름 표기만 slug로 바뀐다
- dev/prod 설정 분기 — 지금 갈릴 값이 없다. 로더가 경로를 받는 모양으로만 열어 둔다
- 허용 provider 목록의 초기값 — 구조만 만들고 값은 전환 전에 사람이 정한다
- 접속 정보·시크릿·환경 토글의 yml 이관 — env가 맞는 자리다
- moderation 차단의 사용자 노출 문구 — 미정
