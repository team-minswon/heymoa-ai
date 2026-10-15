# Langfuse 제거와 호출 계측 구현 순서

- 이슈: [APP-1083](https://linear.app/minswon/issue/APP-1083)
- spec: docs `docs/app-1083/remove-langfuse:projects/PRO-59-lab-벤치마크와-프롬프트-API/spec/APP-1083/spec.md` @ `c2aae1a`
- 프로젝트 브랜치: `pro-59/lab-벤치마크와-프롬프트-API` ← `dev`
- APP 브랜치: `feat/app-1083/remove-langfuse` ← `pro-59/lab-벤치마크와-프롬프트-API`
- 병합: APP → PRO는 검사 넷과 짝 검사를 통과한 뒤 squash(PR 없이 `merge-worktree`). PRO → `dev`는 PRO-59의 이슈가 다 들어온 뒤 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 계약 변경은 없다. `openapi3-ai.yml` 은 Langfuse를 말하지 않는다. 지우는 설정 키(`LANGFUSE_*`)는 `test_settings.py` 의 배포가 아는 이름 목록과 `.env.example` 에서 같이 뺀다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec에 숫자가 없다. "LangChain이 `usage.cost` 를 버린다"는 설치된 `langchain_openai/chat_models/base.py` 의 `_construct_lc_result_from_responses_api` 로 확인했다. 응답 metadata에 정해진 칸(`id`·`model`·`status` 등)만 남기고 사용량은 `usage_metadata` 의 표준 칸으로만 옮긴다. 우리 클라이언트는 `use_responses_api=True`(`llm/models.py`)다. 그래서 spec 열린 질문 1의 답은 **게이트웨이 httpx 쪽에서 받는다**이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 모델 클라이언트를 만드는 자리는 `llm/models.build` 하나이고 `ModelRegistry` 만 부른다. 기록기를 거기 붙이면 콜백을 넘기지 않는 호출(판정·안건 확정 등)까지 빠짐없이 덮는다. `tracing`(Langfuse 콜백 팩토리)은 `src` 7개 파일·51곳을 지나간다. Langfuse만을 위해 있으므로 통째로 걷는다. lane 토큰 카운터는 `observability/live_classifier.py`·`meeting_analysis.py` 두 곳이다. 마이그레이션은 없다 |
| 되돌리기 | 복구 비용은 얼마인가 | 데이터 변경이 없다. 단계마다 revert로 돌아간다. 운영 대시보드 패널 변경만 코드 밖이다. 이 브랜치가 운영에 나가기 전에는 새 메트릭이 비어 있으므로 PRO-59 배포 때 적용한다(마지막 관문 참고) |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 1(실비 수집 자리)은 위 실측으로 답이 났다. 2(시계열 증가분)는 배포 뒤에 재는 것이라 이번 plan에서 닫지 않는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/infrastructure/llm/call_recorder.py` | (신규) | LangChain 콜백. 시작에서 run id별 프롬프트 metadata를 받아 두고 끝·오류에서 관측에 넘긴다. 콜백 예외는 LangChain이 삼킨다 |
| `src/heymoa/infrastructure/observability/model_calls.py` | (신규) | LangChain을 모르는 관측 객체. `heymoa.model.call`·`tokens`·`cost` 를 그린다. 계측 계층은 그래프 프레임워크를 import하지 못한다(import-linter 계약) |
| `src/heymoa/infrastructure/llm/cost_tap.py` | (신규) | 게이트웨이 httpx transport 래퍼. 응답 바이트를 그대로 흘리며 마지막 사용량의 `id`·`usage.cost` 를 읽어 상한 있는 맵에 둔다. 기록기가 응답 id로 꺼낸다. 본문 해석은 `benchmarks/budget/reading.py` 와 같은 규칙인데, 제품이 벤치마크를 import할 수 없으므로 제품 쪽에 두고 벤치마크가 이것을 쓰게 바꾼다 |
| `src/heymoa/infrastructure/llm/models.py`·`registry.py` | 클라이언트마다 SDK 기본 httpx를 쓴다 | `ModelRegistry` 가 cost tap을 단 httpx 클라이언트 하나와 기록기 하나를 만들어 `build` 에 넘긴다. 닫는 것은 registry의 수명이다 |
| `src/heymoa/infrastructure/llm/prompts.py` | `ResolvedPrompt(text, langfuse_prompt)` | `ResolvedPrompt(name, text)`. `call_linked` 는 `config.metadata` 에 이름·버전을 싣는다. `LangfusePrompts`·`ProductionPrompts` 삭제 |
| `src/heymoa/infrastructure/agent/live/model_io/invoke.py` | Langfuse 템플릿 링크 | 위와 같은 metadata |
| `src/heymoa/infrastructure/observability/live_classifier.py`·`meeting_analysis.py` | lane 토큰 카운터 | 토큰 카운터만 지운다. 지연·호출 결과 지표는 둔다 |
| `src/heymoa/infrastructure/observability/tracing.py`·`metrics/metrics.py`·`metrics/report.py`, `container/*`·`agent/chatbot/runner.py` 등 `tracing` 이 지나가는 자리 | Langfuse 콜백·세션 id·점수 | 걷는다 |
| `src/heymoa/infrastructure/llm/drift.py`, `container/__init__.py` 의 `_start_prompt_audit`, `application/policies/runtime.py` 의 `PromptFetchPolicy`, `policies/*.yml` 의 `prompt_fetch` | Langfuse 대조·조회 상한 | 삭제 |
| `src/heymoa/infrastructure/config/settings.py`·`aws_secrets.py` | `langfuse_*`·`tracing_enabled` | 삭제 |
| `scripts/register_prompts.py`·`register_datasets.py`·`run_chatbot_eval.py`·`analyze_tool_loops.py` 와 테스트 | Langfuse 전용 | 삭제. `infra/Dockerfile` 의 `register_prompts.py` 복사도 뺀다 |
| `tests/evaluation/chatbot/deployed.py`·`tests/evaluation/conftest.py` | Langfuse 분기·flush | yml 원천만 |
| `benchmarks/chat/*`·`benchmarks/experiment/manifest.py` | Langfuse 언급 주석 | 지금 이유로 고치거나 지운다 |
| `deploy/ecs/task-definition.json`·`derive-task-definitions.sh` | `LANGFUSE_*`·샘플링 비율 | 삭제 |
| `pyproject.toml`·`uv.lock`·`.env.example` | `langfuse` 패키지·import-linter 계약 이름·키 예시 | 패키지 제거, 계약은 container 금지만 |
| `docs/design/*`·`docs/llmops/*`·`tests/evaluation/README.md` | Langfuse 설명 | 지금 구조로 |

배치를 정한 이유: 콜백은 LangChain을 알아야 해서 `llm/` 에, 메트릭은 `observability/` 에 둔다(계측 계층은 그래프 프레임워크를 import하지 못한다). cost tap은 게이트웨이 전송을 감싸는 것이라 `llm/` 에 둔다. 콜백과 cost tap은 응답 id 하나로만 만난다.

## 순서

```mermaid
flowchart LR
    S1["1 기록기·프롬프트 metadata"] --> S2["2 cost tap"]
    S1 --> S3["3 lane 토큰 카운터 정리"]
    S2 & S3 --> S4["4 서비스에서 Langfuse 걷기"]
    S4 --> S5["5 스크립트·평가·벤치마크·CD"]
    S5 --> S6["6 문서"]
    S6 --> S7["7 짝 검사"]
```

### 1. 모델 호출 기록기와 프롬프트 metadata

- 바꾸는 것: `observability/model_calls.py`, `ResolvedPrompt.name`, `call_linked`·`invoke.py` 의 metadata, `models.build` 가 기록기를 받는다. Langfuse는 아직 그대로 둔다
- 검증: `uv run pytest tests/unit/infrastructure/observability tests/unit/infrastructure/llm -m "not eval and not integration and not e2e and not benchmark"` (호출 끝에 라벨 붙은 카운터, 캐시 읽기 따로, 프롬프트 없는 호출은 `none`, 기록기 예외에도 호출 결과가 돌아옴)
- 되돌리기: 이 커밋 revert

### 2. 실비 수집

- 바꾸는 것: `llm/cost_tap.py`, `ModelRegistry` 의 httpx 클라이언트, 기록기가 응답 id로 비용을 꺼냄. `benchmarks/budget/reading.py` 가 제품 해석을 쓴다
- 검증: 가짜 게이트웨이 응답(비스트리밍·SSE)으로 `usage.cost` 가 있으면 그만큼, 없으면 0이 아니라 미기록인지. `uv run pytest tests/unit/infrastructure/llm tests/unit/benchmarks -m "benchmark and not eval"` 도 같이
- 되돌리기: 이 커밋 revert. 클라이언트는 SDK 기본으로 돌아간다

### 3. lane 토큰 카운터 정리

- 바꾸는 것: `heymoa.live_context.model.token`·`heymoa.meeting_analysis.call.tokens` 삭제
- 검증: 해당 관측 테스트 정리 후 단위 전체
- 되돌리기: 이 커밋 revert

### 4. 서비스에서 Langfuse 걷기

- 바꾸는 것: `tracing` 팩토리와 그 인자, Langfuse 프롬프트 클래스, drift·감사, 점수, 세션 id, 설정·비밀 매핑, `PromptFetchPolicy`, 패키지, import-linter 계약
- 검증: 검사 넷 중 ruff·mypy·lint-imports, 단위 전체, `grep -rni langfuse src`
- 되돌리기: 이 커밋 revert

### 5. 스크립트·평가·벤치마크·CD

- 바꾸는 것: 스크립트 넷과 테스트, 평가 경로, 벤치마크 주석, 태스크 정의·파생 스크립트, Dockerfile, `.env.example`
- 검증: `grep -rni langfuse src benchmarks tests scripts pyproject.toml .github deploy infra .env.example` 0건, `tests/unit/infrastructure/deploy`·`tests/unit/scripts`
- 되돌리기: 이 커밋 revert

### 6. 문서

- 바꾸는 것: `docs/design`·`docs/llmops`·`tests/evaluation/README.md`
- 검증: 사람이 읽는다. 지난 기록(`docs/archive`·`reports`·`issues`)은 손대지 않는다
- 되돌리기: 이 커밋 revert

### 7. 짝 검사

- 바꾸는 것: 없다. 짝에는 메트릭 수집기가 없어(`OTEL_METRICS_EXPORTER=none`) 라벨을 보려면 기록기에 테스트만을 위한 로그를 넣어야 한다. 라벨·실비는 단위 테스트가 실제 LangChain 콜백 경로로 본다. 짝에서는 모든 모델 호출이 새 transport와 기록기를 지나도 기존 시나리오가 그대로 통과하는지를 판정한다
- 검증: AI 이미지를 이 워크트리에서 다시 빌드한 뒤 `uv run pytest -m "pair and not eval"`
- 되돌리기: 테스트만 revert

## 마지막 관문

7단계까지 끝난 뒤 APP 워크트리에서 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번 통째로 돌리고, 짝 검사를 돌린다. APP → PRO에는 PR이 없어서 이 둘이 PRO → dev PR 전까지 유일한 관문이다.

Grafana 패널 넷·경고와 "live context 토큰" 패널 이전은 코드 밖 변경이다. 새 메트릭은 운영 배포 뒤에 생기므로 **PRO-59를 배포할 때 적용한다.** 마감 댓글에 그 체크리스트를 남긴다.

## 안 하는 것

- 하네스 문서의 Langfuse 언급: 별도 하네스 PR
- AWS Secrets Manager의 Langfuse 키 값 삭제: 운영자 손 작업
- 채팅 평가 결과 lab 보고서: APP-1085
