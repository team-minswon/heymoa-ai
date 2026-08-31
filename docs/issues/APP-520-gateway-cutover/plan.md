# 게이트웨이 정합과 접두사 안정화 — 무엇을 어떤 순서로 고치나

- 이슈: [APP-520](https://linear.app/minswon/issue/APP-520)
- spec: docs `docs/app-520/gateway-cutover:projects/PRO-42-OpenRouter-게이트웨이-이관/spec/APP-520/spec.md` @ `b6e829a`
- 프로젝트 브랜치: `proj-42` ← `dev`
- APP 브랜치: `feat/app-520/gateway-cutover` ← `proj-42`
- 병합: APP → `proj-42` 는 squash, `proj-42` → `dev` 는 rebase. 둘 다 검사 넷을 통과한 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

APP-518이 게이트웨이 클라이언트와 자리별 능력 분류를 이미 들여서 목적지는 옮겨져 있다.
남은 것은 셋이다 — **분류가 아는 것을 게이트웨이에 실어 보내고, 채팅의 캐시 접두사가
턴 사이에 살아남게 하고, 운영이 코드 없이 바꿔야 할 값을 manifest로 올린다.**
지금은 `heymoa.yml` 의 `gateway.allowed_providers` 가 비어 있어 기동 자체가 막혀 있다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | docs `origin/main @ ec85a4b` 의 `contracts/specs/openapi3-ai.yml` 과 대조했다. 어긋나지 않는다. 다만 **한 줄이 걸린다** — 26행이 keepalive 간격을 15초 이하로 못박는다. `presentation/sse.py` 의 `KEEPALIVE_INTERVAL_SECONDS` 를 manifest로 올릴 때 상한을 검증에 박는다. `evidence` 의 `maxItems: 3`, id 의 `maxLength: 32`, 범위 목록의 `maxItems: 20` 을 들고 있는 `domain/entities/` 와 `presentation/schemas/base.py` 는 코드에 남는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 게이트웨이의 `/models/openai~gpt-5.6-luna/endpoints` 와 `/providers` 를 직접 뽑았고, spec 을 세 군데 정정했다(정정본이 위 SHA다). ① 지연으로 후보를 거를 재료가 카탈로그에 없다 — 지연·처리량 필드가 우리 모델의 엔드포인트 전부 null이고 다른 모델도 그렇다. ② `supports_implicit_caching` 이 `openai`·`azure` 전부 거짓인데 캐시 실측은 그쪽에서 나왔다 — 후보 조건에서 뺐다. ③ `require_parameters` 를 켜면 live 에서 `azure` 가 빠진다 — 출력 토큰 상한 파라미터 이름이 `azure` 와 `openai` 계열에서 배타적이다. 그리고 허용 목록의 초기값은 게이트웨이가 404 본문으로 답한 실제 라우팅 집합에서 골랐다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 마이그레이션은 없다. `call_linked` 호출부는 셋(`analysis/section.py`·`orchestrator/model.py`·`providers/nodes/model.py`)이고 live 는 `live/contract/invoke.py` 로 따로 간다. `ModelRegistry` 를 만드는 자리는 조립 하나와 테스트 넷(`tests/evaluation/conftest.py`·`chatbot/harness.py`·`live_context/test_public_smoke.py`·`tests/replay/cli.py`)이다. `parallel_tool_calls` 를 명시하는 자리는 둘뿐이다. **`tests/e2e/pair/test_concurrency_clamp.py` 가 지금 깨져 있다** — `LIVE_CONTEXT_MAX_CONCURRENCY` 를 읽는 자리가 APP-518 뒤 사라졌고 manifest 값이 풀 몫보다 작아 경고 줄이 아예 안 난다 |
| 되돌리기 | 복구 비용은 얼마인가 | 못 되돌리는 지점이 없다. 스키마도 checkpoint 모양도 안 바꾼다 — `fold` 를 상태 없이 고치기로 한 것이 그 때문이다. 커밋 단위 revert 로 되돌아가고, 가장 비싼 되돌림은 8번(슬롯 교체)이다. 되돌릴 계정에 잔액이 남아 있어야 성립한다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 넷 중 셋이 났다. 허용 목록 초기값은 **`openai`·`azure`**, 짝 검사 정책 주입은 **manifest 경로 환경변수**로 사용자가 정했고 spec 에 반영했다. `fold` 경계는 아래 8·9번이 정한다. 재시도 판단 둘의 충돌은 **이번 범위에서 뺀다**(맨 아래) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `infrastructure/llm/models.py` | `provider_routing` 이 `only` 만 싣고 `require_parameters` 를 안 싣는다 | 허용 목록 정규화 함수를 옆에 두고, `required_capabilities()` 를 받아 도구가 없는 자리에서만 `require_parameters` 를 켠다 |
| `infrastructure/llm/startup.py` | 허용 목록을 `provider_name` 과 그대로 비교한다 | 같은 정규화를 거쳐 비교하고, 자리별 목록이 있으면 그것으로 좁혀 본다 |
| `infrastructure/llm/registry.py` | 캐시 키가 모델·강도·재시도·출력 상한 | 자리별 provider 목록을 키에 더한다 |
| `application/policies/nodes.py` | `ModelSpec` 에 모델 slug 만 | 선택적 `providers` 를 더한다. 비면 전역 목록을 쓴다 |
| `application/policies/gateway.py` | `GatewayPolicy` 가 전역 허용 목록을 갖는다 | 그대로. 전역이 기본값이라는 것을 docstring 이 말한다 |
| `application/policies/runtime.py` | 풀·lane·색인·프롬프트 조회 정책 | 이관하는 상수를 받을 절이 늘어난다 |
| `infrastructure/policies/heymoa.yml` | 허용 목록이 비어 있다 | `openai`·`azure` 와 이관한 상수 절 |
| `infrastructure/policies/profiles.yml` | `limits.history` 가 `demote_after`·`max_chars` | 강등 기준이 개수에서 턴으로 바뀐다. 유지 턴 수와 렌더링 예산 |
| `infrastructure/policies/sections.yml`·`live.yml` | 모델 선택 근거 주석이 없다 | `profiles.yml` 과 같은 형식의 후보·축 주석 |
| `infrastructure/agent/chatbot/context/history.py` | `_demote` 가 뒤에서 도구 결과 개수를 센다. 강등·예산 상수를 코드가 따로 갖는다 | 마지막 사용자 발화를 경계로 스냅한다. 상수는 지운다 |
| `infrastructure/agent/chatbot/orchestrator/model.py` | 검색 블록이 근거 슬롯, 이력이 이력 슬롯 | 검색 블록이 맨 뒤로 간다 |
| `infrastructure/llm/prompts.py` | 슬롯 이름이 `Instructions`·`Grounding` | 변하는 정도를 가리키는 이름으로 바꾸고 docstring 이 그 축을 말한다 |
| `infrastructure/agent/analysis/section.py` | `with_structured_output(schema, include_raw=True)` | 방식과 엄격 여부를 명시한다 |
| `infrastructure/config/settings.py` | `RuntimeSettings` 에 lane 토글과 피드 주기 | manifest 경로를 받는다 |
| `infrastructure/container/__init__.py` | `load_policies()` 를 인자 없이 부른다 | 설정이 준 경로로 부른다 |
| `application/services/live_dispatch/*`·`services/candidate_feed.py`·`services/transcript_analysis.py`·`infrastructure/llm/drift.py`·`external/http.py`·`presentation/sse.py`·`container/lanes.py`·`chatbot/runner.py`·`rendering/`·`tools/` | 시간 예산·재시도 한도·페이지 크기·렌더링 예산이 모듈 상수 | 정책으로 받는다 |
| `infra/compose.pair.yml` | 정책을 주입할 통로가 없다 | 시험용 manifest 를 마운트하고 경로를 넘긴다 |
| `docs/issues/APP-520-gateway-cutover/report.md` | (신규) | 전환 뒤 실측을 APP-517 기준선과 나란히 놓는다 |

배치 판정 둘을 여기서 정한다. **허용 목록 정규화는 `infrastructure/llm/models.py` 에 둔다** —
게이트웨이 어휘를 아는 것이 그 파일의 일이고, `startup.py` 가 그것을 가져다 쓴다.
**자리별 provider 는 `application/policies/nodes.py` 의 `ModelSpec` 에 둔다** — 어느 자리가
어디로 나가도 되는지는 정책이지 어댑터가 아니고, `EmbeddingSpec` 이 이미 그것을 상속한다.

## 순서

```mermaid
flowchart LR
    subgraph 설정["① 설정 표준화"]
        S1["1 허용 목록<br/>정규화와 초기값"] --> S2["2 정본이 둘인<br/>설정 정리"]
        S2 --> S3["3 manifest 경로<br/>주입과 짝 검사 복구"]
        S3 --> S4["4 나머지 상수<br/>이관"]
        S4 --> S5["5 자리별<br/>provider"]
        S5 --> S6["6 후보와 축<br/>주석"]
    end
    subgraph 정합["② 게이트웨이 정합"]
        S6 --> G1["7 require_parameters<br/>파생"]
        G1 --> G2["8 구조화 출력<br/>통일"]
    end
    subgraph 접두사["③ 접두사 안정화"]
        G2 --> P1["9 슬롯 이름과<br/>채팅 슬롯 교체"]
        P1 --> P2["10 fold 를<br/>턴 경계로"]
    end
    P2 --> J["11 전환 판정<br/>골든셋·검색·live"]
```

**1번이 먼저인 이유가 하나다.** 허용 목록이 비어 있는 동안은 기동이 막혀서, 뒤 단계를
실측으로 확인할 방법이 없다.

### 1. 허용 provider 어휘 정규화와 초기값

- 바꾸는 것: `llm/models.py` 에 정규화 함수(소문자로 내리고 공백을 하이픈으로)를 더하고
  `provider_routing` 과 `startup._verify_spec` 이 같은 것을 쓴다. `heymoa.yml` 의
  `gateway.allowed_providers` 를 `openai`·`azure` 로 채운다
- 검증: `uv run pytest tests/unit/infrastructure/llm/test_startup.py tests/unit/infrastructure/policies/test_manifest.py`
  와, 두 조각 이름을 적어도 기동 검증이 통과하는 새 단위 테스트
- 되돌리기: 목록을 다시 비우면 기동이 막힌다. 커밋 revert 로 원상복구

### 2. 정본이 둘인 설정 정리

- 바꾸는 것: `context/history.py` 의 강등·예산 상수를 지우고 `profiles.yml` 의
  `limits.history` 만 남긴다. `policies/live_batching.py` 의 문턱 상수와
  `services/live_dispatch/service.py` 의 같은 기본 인자를 지우고 manifest 의 `live` 절만
  남긴다 — **여기는 정본이 셋이다.** 배치 줄 천장은 출력 스키마의 `line` enum 과 같아야
  하므로 코드에 남기고, 그 이유를 한 줄로 적는다
- 검증: `uv run pytest -m "not eval and not integration and not e2e"`
- 되돌리기: 커밋 revert

### 3. manifest 경로 주입과 짝 검사 복구

- 바꾸는 것: `RuntimeSettings` 에 manifest 경로를 더하고 `container()` 가 그것으로
  `load_policies` 를 부른다. `infra/compose.pair.yml` 이 시험용 manifest 를 마운트하고 경로를
  넘긴다. `tests/e2e/pair/test_concurrency_clamp.py` 가 환경변수 대신 그 manifest 로 값을 민다
- 검증: `uv run pytest -m "pair and not eval"` — 이 단계 전에는 이 검사가 실패한다
- 되돌리기: 커밋 revert. 경로를 안 주면 패키지에 담긴 manifest 로 도는 지금 동작 그대로다

### 4. 나머지 상수 manifest 이관

- 바꾸는 것: spec ① 의 "올린다" 칸을 실행한다 — live 의 시간 예산과 재시도 한도, 색인
  타임아웃, 프롬프트 대조 주기, 외부 도구 HTTP 상한, SSE keepalive 간격, 커넥션 풀 몫,
  유지하는 턴 수, 후보 피드의 페이지·배치 크기, 렌더링 예산, 되살리기 배치 수.
  **keepalive 간격에는 계약이 정한 상한을 `Field` 검증으로 박는다.** "남긴다" 칸은 손대지
  않는다. 되살리기 배치 수는 지금 모듈 상수가 SQL 문자열에 f-string 으로 박혀 있으므로
  `LIMIT` 을 바인드 파라미터로 바꿔 옮긴다
- 검증: `uv run pytest -m "not eval and not integration and not e2e"` 와,
  이관한 이름을 `src/` 에서 찾으면 0줄인 것
- 되돌리기: 커밋 revert

### 5. 자리별 provider 목록

- 바꾸는 것: `ModelSpec` 에 선택적 목록을 더하고, 비면 `GatewayPolicy` 의 전역을 쓴다.
  `ModelRegistry` 캐시 키에 그 목록을 더하고, `models.build` 와 `llm/embeddings.py` 가
  자리의 목록을 받는다. `startup._verify_spec` 이 자리별 목록으로 좁혀 본다.
  **값은 이 단계에서 채우지 않는다** — 무엇으로 좁힐지는 11번이 정한다
- 검증: `uv run pytest tests/unit/infrastructure/llm/ tests/unit/application/test_model_specs.py`
  와, 좁힌 자리와 안 좁힌 자리가 다른 인스턴스를 받는 새 단위 테스트
- 되돌리기: 커밋 revert. 목록을 안 채운 상태가 지금과 같은 동작이다

### 6. 자리별 모델 후보와 축 주석

- 바꾸는 것: `sections.yml` 과 `live.yml` 에 `profiles.yml` 과 같은 형식으로 후보와 고르는
  축을 주석으로 적는다. **수치는 안 적고 뽑는 방법을 적는다.** 값은 안 바꾼다
- 검증: `uv run ruff format --check .` 와 `uv run pytest tests/unit/infrastructure/policies/`
- 되돌리기: 커밋 revert. 동작이 안 바뀐다

### 7. `require_parameters` 파생

- 바꾸는 것: `provider_routing` 이 자리의 `required_capabilities()` 를 받아 **요구가 있고 그
  안에 도구가 없으면** 켠다. 켜지는 자리는 analysis 섹션과 live 분류다. **요구가 아예 비어
  있는 임베딩 자리는 안 켠다** — 보장할 기능이 없는데 켜면 색인이 통째로 멎는다. **live 는 그 대가로 `azure` 가 빠진다** —
  출력 토큰 상한 파라미터를 `azure` 가 다른 이름으로 신고한다
- 검증: `uv run pytest tests/unit/infrastructure/llm/` 로 요청 본문에 인자가 실리는지 보고,
  `uv run pytest -m eval tests/evaluation/live_context` 로 live 가 404 를 안 내는지 본다
- 되돌리기: 커밋 revert. 404 가 나면 그 자리만 끈다

### 8. 구조화 출력 통일

- 바꾸는 것: `analysis/section.py` 가 방식과 엄격 여부를 명시한다. `include_raw` 는 지금 그대로
  둔다 — 끄면 토큰 사용량이 사라진다고 그 자리가 이미 적어 두었다
- 검증: `uv run pytest -m eval tests/evaluation/analysis`
- 되돌리기: 커밋 revert. 엄격 모드가 스키마를 거절하면 그 자리에서 400 이라 첫 실행에 드러난다

### 9. 슬롯 이름과 채팅 슬롯 교체

- 바꾸는 것: `llm/prompts.py` 의 두 슬롯 이름을 변하는 정도로 다시 붙이고, docstring 이 축을
  말한다. `orchestrator/model.py` 가 검색 블록을 근거 슬롯이 아니라 이력 뒤에 붙인다.
  `live/contract/invoke.py` 의 docstring 이 가리키는 옛 이름도 같이 고친다
- 검증: `uv run pytest -m "not eval and not integration and not e2e"` 와
  `uv run pytest -m eval tests/evaluation/chatbot` — **이 단계가 이번 범위에서 가장 큰
  위험이다.** 근거가 도구 결과 뒤로 가면 답 품질이 떨어질 수 있고, 그것을 보는 것이
  eval 의 근거 인용과 언급 적용률이다
- 되돌리기: 커밋 revert 하나로 돌아간다. 상태를 안 건드린다

### 10. `fold` 를 턴 경계로

- 바꾸는 것: `_demote` 가 도구 결과를 뒤에서 세는 대신 **마지막 사용자 발화를 경계로
  스냅한다.** 지난 턴의 도구 결과는 전부 한 줄이고 이번 턴의 것만 온전하다. 그러면 매 턴
  프리필이 갈리는 지점이 접두사 중간에서 꼬리로 옮겨 가고, 이미 강등된 구간은 턴이 바뀌어도
  글자 그대로 같다. **상태를 안 쓴다** — checkpoint 에 워터마크를 얹으면 되돌릴 때 저장된
  값이 남고 langgraph 의 상태 리듀서까지 열어야 한다. 몇 턴을 온전히 둘지는 `profiles.yml`
  의 `limits.history` 가 갖고 1로 시작한다. `_summarize` 는 안 건드린다
- 검증: `uv run pytest tests/unit/infrastructure/agent/chatbot/` 로 같은 이력에 대해 두 턴의
  강등 구간이 글자 그대로 같은 것을 보고, `uv run pytest -m eval tests/evaluation/chatbot`
  으로 품질을 본다
- 되돌리기: 커밋 revert. 검색 결과를 다음 턴에 못 봐서 답이 나빠지면 유지 턴 수를 올린다 —
  설정 한 줄이다

### 11. 전환 판정

- 바꾸는 것: 5번이 만든 자리별 목록에 실측으로 고른 값을 채우고,
  `docs/issues/APP-520-gateway-cutover/report.md` 에 결과를 적는다. APP-517 의
  `docs/issues/APP-517-transition-baseline/report.md` 가 대조 대상이고, 그 보고서가 정한
  판정은 "미리 실패하던 두 건을 뺀 나머지가 그대로 통과하고 그 둘이 더 나빠지지 않는다"이다
- 검증: `uv run pytest -m eval tests/evaluation/analysis tests/evaluation/retrieval -q` 와
  live 의 cycle 지연·캐시 읽기 비율을 기준선과 같은 방법으로 재는 것
- 되돌리기: 값을 비우면 전역 목록으로 돌아간다

## 마지막 관문

11번을 마친 뒤 검사 넷을 통째로 한 번 돌린다.

```
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

여기에 없는 것이 둘이라 따로 돈다 — 과금되는 eval 과, `heymoa-app:local` 이미지가 필요한
짝 검사다.

```
uv run pytest -m "pair and not eval"
uv run pytest -m eval tests/evaluation/analysis tests/evaluation/retrieval tests/evaluation/chatbot
```

PR 은 `proj-42` 로 올린다. CI 가 검사 넷을 다시 돌지만 **eval 과 짝 검사는 안 돈다** —
전환의 성패를 판정하는 것이 그 둘이므로 PR 전에 손으로 돌린 결과를 본문에 적는다.

## 안 하는 것

- **재시도 판단 둘을 합치는 것.** `persistence/search/context_index.py` 는 상태 코드가 없는
  실패를 재시도로 보고, `llm/failures.py` 는 못 알아본 실패를 재시도 안 함으로 본다.
  순진하게 합치면 포기 판정이 참이 되어 되살릴 수 있는 행을 영구히 버린다. 이번 이슈의 어느
  성공 기준도 이것을 요구하지 않는다. 별도 이슈로 판다
- **모델 교체와 재색인.** 후보와 축은 주석으로 남기지만 값은 안 바꾼다
- **비용·토큰 관측 재연결.** [APP-521](https://linear.app/minswon/issue/APP-521) 이다
- **`langchain_openai` 제거.** 대체 통합의 Responses API 지원이 미확인이라 성격이 다르다.
  별도 이슈로 판다
- **오케스트레이터의 병렬 도구 호출 되돌리기.** `docs/decisions/2026-08-06-parallel-direct-tool-calls.md`
  가 갖는다. 그것 때문에 채팅에는 `require_parameters` 를 못 켠다
- **임베딩 자리를 기동 검증에 넣는 것.** 게이트웨이의 모델 목록에는 임베딩이 없지만
  엔드포인트 조회는 그 slug 를 풀어 준다 — 능력을 대조할 길이 생겼다는 뜻이다. spec 에 없는
  범위라 여기서 하지 않고 별도로 판다
