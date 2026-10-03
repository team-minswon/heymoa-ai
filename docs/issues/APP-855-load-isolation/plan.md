# 부하 격리 — 구현 순서

- 이슈: [APP-855](https://linear.app/minswon/issue/APP-855)
- spec: docs `origin/docs/app-855/load-isolation:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-855/spec.md` @ `a168b03`
- 프로젝트 브랜치: 없음. `dev`로 바로 올린다
- APP 브랜치: `feat/app-855/load-isolation` ← `dev`
- 병합: APP → `dev`, PR 하나를 squash. 검사 넷·짝 검사·피어 리뷰 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 서버 계약을 건드리지 않고, 채팅은 Service Connect `heymoa-ai` 이름 그대로 기존 서비스로 간다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | CPU 98%·85%, 평소 2~4%는 CloudWatch로 확인했다. "동시 30개"는 사용자 팀 측정이고 태스크당인지 전체인지 모른다(spec 열린 질문). 콜백 직렬화 비용은 이 plan의 1단계에서 잰다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 바뀌는 곳: `deploy.yml`, `deploy/ecs/`(스크립트 신규), `AnalysisQueueConsumer`(받기 전 문턱), `container/__init__.py`(감시 태스크), `RuntimeSettings`(문턱), `heymoa.yml`(`live.max_concurrency`), `infra/policies/pair.yml`(짝 manifest가 배포 정책과 같은 모양을 지키는 테스트가 있다). 마이그레이션 없음 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드는 revert. 인프라는 분석 서비스를 0으로 줄이고 이전 SHA를 배포하면 한 서비스 구조로 돌아간다. 오토스케일링은 정책을 지우면 고정 수 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | "30개"의 범위는 배포 뒤 재측정으로 닫는다. 콜백 비용은 1단계 측정으로 닫는다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `deploy/ecs/derive-task-definitions.sh` | (신규) | 원본 `task-definition.json`과 모드(`single`·`split`)를 받아 `heymoa-ai`·`heymoa-ai-analysis` 정의 JSON을 쓴다. 스위치와 `LANGFUSE_SAMPLE_RATE`만 바꾼다 |
| `deploy/ecs/analysis-service.sh` | (신규) | 분석 서비스 생성·오토스케일링 등록 명령. 기본은 출력만, `--apply`일 때 실행 |
| `.github/workflows/deploy.yml` | `heymoa-ai` 하나를 등록·갱신 | 분석 서비스가 `ACTIVE`이고 도는 태스크가 1개 이상이면 `split`으로 두 정의를 등록하고, 분석 서비스를 먼저 갱신·안정 확인한 뒤 기존 서비스를 갱신한다. 아니면 `single` |
| `src/heymoa/infrastructure/workers/loop_lag.py` | (신규) | 이벤트 루프 지연을 짧은 주기로 재고 보고하며, 문턱 안인지(`has_room`) 답하는 감시. 기다리는 반복은 일꾼이 돌며 멈춤을 함께 본다 |
| `src/heymoa/infrastructure/observability/loop_lag.py` | (신규) | 지연 보고를 `heymoa.event_loop.lag` 지표로 바꾸는 observer(관측 규칙의 보고→observer 모양) |
| `src/heymoa/infrastructure/workers/queue_consumer.py` | 일꾼이 곧바로 받는다 | `AnalysisQueueConsumer`가 받기 전에 감시의 문턱을 기다린다(감시가 없으면 지금 그대로) |
| `src/heymoa/infrastructure/config/settings.py` | `ANALYSIS_WORKERS` | `ANALYSIS_INTAKE_MAX_LOOP_LAG_SECONDS` |
| `src/heymoa/infrastructure/container/__init__.py`·`analysis_lanes.py` | 분석 큐 일꾼 조립 | 감시 태스크를 띄우고 두 분석 큐 일꾼에 넘긴다 |
| `src/heymoa/infrastructure/policies/heymoa.yml`·`infra/policies/pair.yml` | `live.max_concurrency: 32` | 16. 근거와 되돌리는 조건을 주석으로 |
| `src/heymoa/infrastructure/observability/tracing.py` | `Langfuse(...)` | 1단계 측정이 크면 `mask`로 그래프 state 입출력을 요약. 작으면 바꾸지 않는다 |

## 테스트

운영 인프라를 바꾸지 않고, 운영과 같은 모양의 로컬 구성과 대역으로 본다.

| # | 막는 것 | 자리 | 판정 |
|---|---|---|---|
| T1 | 분석 서비스 유무에 따라 스위치를 잘못 만드는 것 | `tests/unit/infrastructure/deploy/` | 실제 `task-definition.json`으로 스크립트를 돌려 두 모드의 환경 변수·family를 본다 |
| T2 | 분석용 환경으로 띄웠는데 실시간·노트 삭제 큐가 도는 것 | 조립 테스트(기존 `tests/unit/infrastructure/container/` 방식) | 분석 스위치만 켠 설정으로 띄울 워커 목록 |
| T3 | 루프가 막힌 동안 새 메시지를 받는 것 | 단위, `AnalysisQueueConsumer` 대역 SQS | 감시의 지연이 문턱 위면 `receive_message`가 불리지 않고, 내려가면 불린다 |
| T4 | 인프라 스크립트가 기본으로 AWS를 바꾸는 것 | `tests/unit/infrastructure/deploy/` | `PATH`의 가짜 `aws`가 불리지 않고, 출력에 서비스 생성·스케일 명령이 있으며 Service Connect 게시가 없다 |

## 순서

```mermaid
flowchart LR
    S1[1 콜백 비용 측정] --> S5[5 Langfuse mask 여부]
    S2[2 정의 변환·배포] --> G[마지막 관문]
    S3[3 루프 지연 감시·수신 문턱] --> G
    S4[4 실시간 상한] --> G
    S5 --> G
```

### 1. Langfuse 콜백 직렬화 측정

- 바꾸는 것: 제품 코드는 바꾸지 않는다. 운영 크기의 채팅 state(긴 대화의 messages)로 `CallbackHandler`의 체인 시작·끝 콜백을 직접 돌려 시간을 재는 스크래치 스크립트. 내보내기는 로컬 더미 주소로 둔다.
- 남기는 것: `docs/issues/APP-855-load-isolation/docs/measure.md`. 턴당 노드 수를 곱해 턴 지연에 보이는지(수십 ms 이상) 판정한다.
- 검증: 스크립트 출력이 문서에 있다.

### 2. 태스크 정의 변환과 배포

- 바꾸는 것: `derive-task-definitions.sh`, `analysis-service.sh`, `deploy.yml`.
- 검증: T1·T4. `uv run pytest tests/unit/infrastructure/deploy -q -m "not eval and not integration and not e2e and not benchmark"`.
- 되돌리기: 이 커밋만 revert. 분석 서비스가 없으면 배포는 지금과 같은 `single`.

### 3. 루프 지연 감시와 수신 문턱

- 바꾸는 것: `loop_lag.py`, `AnalysisQueueConsumer`, 설정, 조립.
- 검증: T2·T3, 단위 전체.
- 되돌리기: 이 커밋만 revert.

### 4. 실시간 동시 상한

- 바꾸는 것: `heymoa.yml`·`pair.yml`의 `live.max_concurrency`.
- 검증: 정책 manifest 테스트(`tests/unit/infrastructure/policies/test_manifest.py`).
- 되돌리기: 값 하나.

### 5. Langfuse `mask` (1단계 결과가 클 때만)

- 바꾸는 것: `tracing.py`. 작으면 이 단계를 건너뛰고 그 사실을 `measure.md`와 PR에 적는다.
- 검증: 단위 테스트로 그래프 state 입력이 요약으로 바뀌고 모델 호출 입출력은 그대로인지.

## 마지막 관문

- 검사 넷 전체(`TEST_DATABASE_URL`로 통합 포함)와 `uv run ruff format --check .`
- `uv run pytest -m "pair and not eval"` — 이 브랜치로 `heymoa-ai:local`을 다시 빌드한 뒤
- 로컬 확인: 같은 이미지를 분석용 환경 변수로 `docker run`해 기동 로그에 분석 큐 둘만 뜨는지 본다
- 운영 적용(사람): `analysis-service.sh` 출력을 확인하고 `--apply`, 그 뒤 배포. 적용 뒤 관측은 spec 성공 기준 마지막 줄

## 안 하는 것

- 채팅 체크포인트 정리, RELATIONS 구조(APP-856), 서버 변경.
