# 게이트웨이 호출 id 기록과 사용량 결손 구분 — 구현 순서

- 이슈: [APP-521](https://linear.app/minswon/issue/APP-521)
- spec: docs `docs/app-521/cost-observability:projects/PRO-42-OpenRouter-게이트웨이-이관/spec/APP-521/spec.md` @ `e63738f`
- 프로젝트 브랜치: `proj-42` ← `dev`
- APP 브랜치: `feat/app-521/cost-observability` ← `proj-42`
- 병합: APP → `proj-42` 는 squash, `proj-42` → `dev` 는 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

> 프로젝트 브랜치 이름이 레지스트리의 `pro-{n}/{project}` 형식과 다릅니다. PRO-42 는 이미
> `proj-42` 로 서 있고 APP-517·518·520 이 거기 들어가 있어서, 새 이름을 만들면 프로젝트가
> 두 갈래로 갈립니다. 서 있는 것을 씁니다.

## 무엇을 바꾸는가

한 실행이 게이트웨이의 어느 호출이었는지가 지금 어디에도 안 남습니다. 비용과 upstream
provider 는 게이트웨이가 영구 보관하고 `GET /api/v1/generation` 으로 내주는데, **그 호출이
채팅이었는지 분석이었는지는 게이트웨이가 모릅니다.** 자리별 귀속은 우리 쪽에서만 가능하고
그 연결에 필요한 것은 호출 id 하나입니다. 이번에 그 열쇠를 남깁니다.

같이 갈라야 하는 것이 사용량 결손입니다. `usage.normalize` 가 모르는 이름을 0 으로 세서,
캐시 토큰이 진짜 0 인 것과 파서가 이름을 못 찾은 것이 로그에서 같은 모양입니다.

```mermaid
flowchart LR
    응답["게이트웨이 응답"] -->|"호출 id"| 줄["실행 로그 한 줄<br/>feature · run_key"]
    응답 -->|"토큰·캐시"| 줄
    응답 -->|"결손 판정"| 줄
    줄 -->|"id 로 조인"| 후속["후속: 대시보드가<br/>/generation 에서 당김"]
    게이트웨이[("게이트웨이 기록<br/>비용 · provider")] --> 후속
```

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않습니다. `docs` `origin/main` 의 `contracts/openapi3-ai.yml` 에는 사용량·비용 필드가 없고, 이 변경은 로그 줄과 OTel 계수만 건드립니다. `POST /internal/v1/analyses` 콜백 본문도 안 바뀝니다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 이 댄 셋을 라이브러리에서 다시 확인했습니다. 비용 유실은 `langchain_openai/chat_models/base.py:4791-4810` 의 `response_metadata` 허용 목록에 `cost`·`cost_details`·`provider` 가 없어서이고, 호출 id 는 같은 자리 allowlist 의 `id` 와 `AIMessage.id`(base.py:4947) 로 둘 다 옵니다. 스트리밍은 `add_ai_message_chunks`(`langchain_core/messages/ai.py:698-717`) 가 provider 가 준 id 를 `lc_*` 보다 우선해 골라서 병합 뒤에도 남습니다. 훅의 0.77→1.43초 지연은 spec 의 1회 표본이고 다시 재지 않았습니다 — 이 계획이 그 경로를 안 씁니다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `record_usage` 호출은 **세 자리**입니다 (`analysis/section.py:158`, `chatbot/orchestrator/model.py:70`, `chatbot/providers/nodes/model.py:62`). spec 이 넷째로 적었던 `live/classifier.py` 는 `TurnMetrics` 를 안 쓰고 `LiveClassifierObserver` 를 쓰며 `provider_request_id` 를 이미 냅니다 — 이 사실을 spec 에 반영했습니다(`e63738f`). 로그 줄을 문자열로 파싱하는 테스트 더블이 `tests/unit/infrastructure/observability/test_metrics.py:334` 의 `_fields` 라, 새 필드 값에 공백이 없어야 합니다. 임베딩은 `OpenAIEmbeddings.aembed_*` 가 벡터만 돌려주어 호출 id 가 애초에 안 옵니다 |
| 되돌리기 | 복구 비용은 얼마인가 | 커밋 되돌림입니다. 스키마·저장소·계약이 안 바뀌고 데이터가 남는 지점이 없습니다. 각 단계가 독립이라 부분 되돌림도 됩니다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 결손의 정의를 사용자가 골랐습니다 — "usage 부재"가 아니라 **"파서가 못 읽은 자리"**입니다. `service_tier` 접두사는 details 키에만 붙고 `input_tokens` 는 그대로라(`base.py:4194-4208`) 부재로 세면 함정을 못 잡습니다. spec 에 판정 표와 함께 반영했습니다. 나머지 셋(호출 수 분포·Langfuse 부착·대시보드 위치)은 이 이슈 범위 밖으로 남습니다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/llm/usage.py` | 사용량 키를 `GatewayUsage` 로 접습니다. 모르는 이름은 0 | `GatewayUsage` 에 결손 여부를 더합니다. 값이 놓인 자리에 아는 이름이 하나도 없으면 결손입니다 |
| `src/heymoa/infrastructure/observability/metrics/metrics.py` | `record_usage(usage)` 가 토큰만 누적합니다 | 응답 id 를 같이 받아 순서대로 쌓고, 결손 호출 수를 셉니다 |
| `src/heymoa/infrastructure/observability/metrics/report.py` | 실행 로그 한 줄을 냅니다 | 그 줄에 호출 id 목록과 결손 수를 더합니다 |
| `src/heymoa/infrastructure/agent/analysis/section.py` | `record_usage(...usage_metadata)` | 같은 응답의 id 를 같이 넘깁니다 |
| `src/heymoa/infrastructure/agent/chatbot/orchestrator/model.py` | 같음 | 같음 |
| `src/heymoa/infrastructure/agent/chatbot/providers/nodes/model.py` | 같음 | 같음 |
| `src/heymoa/infrastructure/observability/live_classifier.py` | 호출 줄에 `provider_request_id` 를 이미 냅니다 | 같은 줄에 결손 판정을 더합니다. 죽은 `_detail`·`_count`(180·184줄)를 지웁니다 |
| `tests/unit/infrastructure/llm/test_usage.py` | 두 표면의 정규화를 봅니다 | 라이브러리 변환기를 통과시켜 이름 변경을 잡는 검사와 결손 판정 검사를 더합니다 |
| `tests/unit/infrastructure/observability/test_metrics.py` | 실행 로그 줄의 필드를 봅니다 | 호출 id 와 결손 수 필드를 봅니다 |
| `tests/unit/infrastructure/observability/test_live_classifier.py` | 호출 줄을 봅니다 | 결손 판정 필드를 봅니다 |

**결손 판정을 `normalize` 안에 둡니다.** 부르는 쪽이 셋(실행 계측·live 관측·앞으로 늘 것)인데
판정을 밖에 두면 세 벌이 되고, 그중 하나가 낡으면 같은 응답이 자리마다 다르게 읽힙니다.
계층은 그대로 `infrastructure/llm` 입니다 — 라이브러리가 무엇을 어떤 이름으로 주는지를
아는 자리가 여기뿐입니다.

**로그 필드 이름은 live 가 이미 쓰는 어휘를 따릅니다.** 호출 하나를 가리키는 이름이
`provider_request_id` 이므로 실행 줄에서는 `provider_request_ids` 입니다. 두 줄을 같은
말로 조인할 수 있어야 이 설계가 값을 합니다.

## 순서

### 1. 라이브러리 사용량 이름 고정

- 바꾸는 것: `tests/unit/infrastructure/llm/test_usage.py` 에 검사 하나. 게이트웨이가 주는
  모양의 raw usage 를 `langchain_openai` 의 Responses 변환기에 통과시키고, 그 결과를
  `normalize` 가 캐시 읽기·쓰기로 읽는지 봅니다. 라이브러리가 이름을 바꾸거나 그 자리를
  옮기면 이 검사가 빨개집니다 — 지금은 조용히 0 이 됩니다
- 검증: `uv run pytest tests/unit/infrastructure/llm/test_usage.py`
- 되돌리기: 검사만 지우면 됩니다. 코드가 안 바뀝니다

### 2. 결손 판정

- 바꾸는 것: `usage.py` 의 `GatewayUsage` 에 결손 여부를 더하고 `normalize` 가 자리마다
  판정합니다. 자리는 셋입니다 — 최상위(입력·출력), `input_token_details`,
  `output_token_details`. **값이 있는데 아는 이름이 하나도 없으면 결손이고, 자리가 아예
  비어 있으면 결손이 아닙니다** (캐시를 안 쓴 호출입니다). `usage` 자체가 비면 결손입니다.
  토큰 필드는 그대로 `int` 로 둡니다
- 검증: `uv run pytest tests/unit/infrastructure/llm/test_usage.py`
- 되돌리기: 이 커밋만 revert. 읽는 쪽이 아직 없어서 바깥 영향이 없습니다

### 3. 실행 로그 줄에 호출 id 와 결손 수

- 바꾸는 것: `TurnMetrics.record_usage` 가 응답 id 를 같이 받아 순서대로 쌓고 결손 호출
  수를 셉니다. `report._emit` 이 `provider_request_ids` 와 결손 수를 그 줄에 냅니다.
  id 는 접지 않습니다 — 접는 순간 조인 키가 아니게 됩니다. 호출이 없으면 `없음` 입니다.
  세 호출 자리(`section.py` · `orchestrator/model.py` · `providers/nodes/model.py`)가 같은
  응답의 `id` 를 넘깁니다
- 검증: `uv run pytest tests/unit/infrastructure/observability/test_metrics.py tests/unit/infrastructure/agent`
- 되돌리기: 이 커밋만 revert. 로그 줄이 전 모양으로 돌아갑니다

### 4. live 호출 줄에 결손 판정

- 바꾸는 것: `LiveClassifierObserver._emit` 이 같은 줄에 결손 판정을 냅니다. live 는
  `TurnMetrics` 를 안 쓰므로 실행 단위 계수가 안 닿는데, `service_tier` 를 다시 켤 자리가
  바로 live 입니다. 같은 파일의 죽은 `_detail`·`_count` 를 지웁니다
- 검증: `uv run pytest tests/unit/infrastructure/observability/test_live_classifier.py`
- 되돌리기: 이 커밋만 revert

## 마지막 관문

4 까지 올린 뒤 워크트리에서 검증 전문을 한 번 통째로 돌립니다.

```bash
uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

`ruff format --check .` 도 같이 봅니다. PR 을 쓰는 레포라 CI 가 한 번 더 잡지만,
과금되는 eval 이 `addopts` 의 `not eval` 로 걸러지는 것은 여기서만 보장됩니다 —
`-m` 을 직접 주지 않습니다.

## 안 하는 것

- **비용과 upstream provider 를 실행 기록에 담기.** 게이트웨이가 보관하고 `/generation`
  이 내줍니다. 전파가 9.3초 걸려서 실시간 조회는 재시도 루프가 됩니다. 후속 관리자
  대시보드가 저장된 id 로 배치 조회합니다
- **임베딩 경로에 호출 id.** `OpenAIEmbeddings.aembed_*` 가 벡터만 돌려주어 id 가 우리
  코드에 닿지 않습니다. 꺼내려면 전송 계층을 감싸야 하고, 그것은 spec 이 물린 안입니다
- **`cache_hit_ratio` 정의 변경.** 분모가 실행 안 호출의 합계인 채로 둡니다. 바꾸면
  APP-517 기준선과의 비교가 끊깁니다
- **Langfuse trace 에 호출 id 부착.** `_scores` 가 수치만 받는 자리라 다른 경로가
  필요합니다. 로그 줄만으로 조인이 되는지 먼저 봅니다 (spec 의 열린 질문)
- **관리자 대시보드.** 어느 레포에 둘지가 안 정해졌습니다. 별도 이슈입니다
