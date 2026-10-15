# ai DB 프롬프트 버전 구현 순서

- 이슈: [APP-1082](https://linear.app/minswon/issue/APP-1082)
- spec: docs `docs/app-1082/prompt-versions:projects/PRO-59-lab-벤치마크와-프롬프트-API/spec/APP-1082/spec.md` @ `46a9a76`
- 프로젝트 브랜치: `pro-59/lab-벤치마크와-프롬프트-API` ← `dev`
- APP 브랜치: `feat/app-1082/prompt-versions` ← `pro-59/lab-벤치마크와-프롬프트-API`
- 병합: APP → PRO는 검사 넷과 짝 검사를 통과한 뒤 squash(PR 없이 `merge-worktree`). PRO → `dev`는 PRO-59의 이슈가 다 들어온 뒤 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | `openapi3-ai.yml`(docs origin/main)에는 agent-chat 경로 둘만 있다. owner는 heymoa-ai이고 원칙은 "구현 → 계약"(contracts/README.md 1절)이다. 경로 둘을 더하는 것은 호환 변경이라 기존 소비자(server)와 어긋나지 않는다. 오류 봉투는 `presentation/schemas/errors.py`의 `ErrorResponse`와 `internal_router`의 400 문서화를 그대로 쓴다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec에는 수치가 없다. "운영은 `StaticPrompts`로 돈다"는 `build_prompts`(`container/adapters.py`)가 `tracing_enabled`로 고르는 것과 `register_prompts`의 `LANGFUSE_ENABLED=false` 분기로 확인했다. "배포 등록이 서비스 교체 뒤"는 `deploy.yml`의 단계 순서(`Run migrations` → `Update the services` → `Register prompts`)로 확인했다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `PromptSource`를 받는 자리는 실시간·회의 뒤·채팅에 걸쳐 있고 모두 `resolve(name)`만 부른다. 시그니처를 바꾸지 않으므로 그대로 둔다. `StaticPrompts`를 직접 만드는 `benchmarks/assembly.py`·`benchmarks/experiment/workflows/chat.py`와 단위 테스트는 container를 거치지 않아서 영향이 없다. 마이그레이션 마지막 번호는 `0029`라 이번은 `0030`이다. 배포 순서는 `tests/unit/infrastructure/deploy/test_deploy_workflow.py`가 이미 워크플로를 읽어 검사하므로 거기에 순서 테스트를 더한다. `scripts/register_prompts.py`와 그 테스트, `drift` 감시(`_start_prompt_audit`)는 APP-1083이 지우므로 건드리지 않는다 |
| 되돌리기 | 복구 비용은 얼마인가 | 데이터는 새 테이블 둘에만 쌓이고 기존 테이블은 바뀌지 않는다. 1~3단계는 각각 revert로 원상복구된다. 4단계(`deploy.yml`)부터는 배포에 나가므로, 되돌릴 때는 이전 SHA로 다시 배포한다. 이전 버전은 yml로 돈다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 하나 남아 있었다. "기동 직후 DB 실패로 yml로 돈 뒤 DB가 돌아오면 같은 프로세스 안에서 원천이 바뀐다"를 테스트로 고정할지다. 고정한다. 3단계에 테스트 하나로 둔다. 실패를 캐시하지 않는다는 spec 결정이 실제로 지켜지는지를 보는 유일한 검사이기 때문이다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `migrations/versions/0030_prompt_versions.py` | (신규) | 프롬프트 버전 표와 활성화 이력 표 추가. downgrade는 두 표 삭제 |
| `src/heymoa/infrastructure/persistence/prompts/records.py` | (신규) | 두 표의 레코드 |
| `src/heymoa/infrastructure/persistence/prompts/prompt_version_dao.py` | (신규) | `BaseDao` + `@transactional` 관례의 저장소. 등록(같은 본문이면 기존 행), 활성화 줄 덧붙이기, 이름별 마지막 활성화, (이름, 버전) 본문 조회, 전체 이력 조회 |
| `src/heymoa/application/interfaces/prompts.py` | (신규) | 유스케이스가 부르는 port. 위 저장소가 구현한다 |
| `src/heymoa/application/dto/prompts.py` | (신규) | 경계를 넘는 우리 말(버전·출처·이력 줄)과 실행별 지정 `ContextVar`. 관례는 `application/dto/turn_lease.py` |
| `src/heymoa/application/services/prompts/` | (신규) | 후보 등록, yml로 등록·활성화, 목록 조회 유스케이스 |
| `src/heymoa/infrastructure/llm/prompts.py` | `PromptSource`·`StaticPrompts`·`LangfusePrompts`·`ProductionPrompts` | `DbPrompts` 추가. 활성 캐시와 (이름, 버전) 본문 캐시, yml 대체, 지정 버전 우선. 나머지 클래스는 APP-1083까지 둔다 |
| `src/heymoa/infrastructure/observability/` | 영역별 관측 모듈 | 프롬프트 원천 메트릭(원천 DB·yml)과 경고 로그. 이름은 `metrics/names.py` 관례 |
| `src/heymoa/infrastructure/container/adapters.py` | `build_prompts`가 `StaticPrompts`·`LangfusePrompts` 중 하나 | `DbPrompts`를 돌려준다. container에서 `TransactionRunner`가 먼저 만들어지므로 순서는 그대로다 |
| `src/heymoa/infrastructure/config/settings.py` | `RuntimeSettings`에 배포별 스위치들 | lab 경로 스위치 하나 추가. 기본값 닫힘 |
| `src/heymoa/presentation/api/v1/prompt_router.py` | (신규) | `GET /internal/v1/prompts`, 그리고 lab에서만 붙는 `POST /internal/v1/prompts`. 두 라우터로 나눈다 |
| `src/heymoa/presentation/schemas/prompts.py` | (신규) | wire 모양. 필드 이름은 여기서 정해 `openapi3-ai.yml`에 옮긴다 |
| `src/heymoa/presentation/services.py`·`dependencies.py` | `Services`가 chat·turns | 프롬프트 유스케이스 하나 추가 |
| `src/heymoa/presentation/app.py`·`src/heymoa/main.py` | `ROUTERS`를 전부 붙인다 | `create_app`이 lab 여부를 받아 쓰기 라우터를 붙일지 정한다. `main.build`가 설정에서 넘긴다 |
| `scripts/activate_prompts.py` | (신규) | `--commit` 인자를 받아 yml 전체를 등록·활성화. DB는 `scripts/live_reprocess.py`처럼 `create_engine` + `TransactionRunner`로 직접 연다. 실패하면 0이 아닌 코드 |
| `.github/workflows/deploy.yml` | `Register prompts`가 서비스 교체 뒤 | `Activate prompts`를 `Run migrations` 바로 뒤로 옮기고 `--commit ${{ inputs.sha }}`. 옛 `Register prompts` 단계는 지운다(스크립트 파일은 APP-1083) |
| `docs/design/serving.md` | 배포 절의 `register_prompts` 설명 | 활성화 태스크와 새 순서로 고친다. drift 절은 APP-1083 |

## 순서

```mermaid
flowchart LR
    S1["1 저장소<br/>마이그레이션 0030"] --> S2["2 유스케이스"]
    S2 --> S3["3 DbPrompts<br/>실행별 지정"]
    S2 --> S4["4 활성화 태스크<br/>배포 순서"]
    S2 --> S5["5 내부 경로 둘<br/>lab 스위치"]
    S3 & S4 & S5 --> S6["6 짝 검사"]
```

### 1. 프롬프트 버전 저장소

- 바꾸는 것: `0030` 마이그레이션, `persistence/prompts/`, `application/interfaces/prompts.py`, `application/dto/prompts.py`의 이력 DTO
- 검증: `uv run pytest tests/integration/test_prompt_versions.py tests/integration/test_migrations.py` (Postgres 필요. 같은 본문 재등록은 행이 안 늘고, 이미 활성인 버전 재활성화는 줄이 안 늘고, 마지막 활성화가 이름별 활성 버전인지를 본다) · `uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 이 커밋 revert. 아직 아무도 부르지 않는다

### 2. 등록·활성화·조회 유스케이스

- 바꾸는 것: `application/services/prompts/`. 저장소 port만 안다
- 검증: `uv run pytest tests/unit/application/services/prompts -m "not eval and not integration and not e2e and not benchmark"` (메모리 대역으로 멱등·출처·커밋 기록을 본다)
- 되돌리기: 이 커밋 revert

### 3. `DbPrompts`와 실행별 지정

- 바꾸는 것: `infrastructure/llm/prompts.py`의 `DbPrompts`, `application/dto/prompts.py`의 지정 `ContextVar`, 원천 메트릭과 경고 로그, `build_prompts` 교체
- 검증: `uv run pytest tests/unit/infrastructure/llm/test_prompts.py -m "not eval and not integration and not e2e and not benchmark"`. 테스트 여섯을 둔다: 활성 버전 사용 · DB 실패면 yml과 메트릭 · 실패 뒤 DB가 돌아오면 활성으로 넘어감(spec 열린 질문) · 지정 버전 우선 · 지정한 태스크와 안 한 태스크를 동시에 돌려도 섞이지 않음 · 지정 버전이 없으면 실패
- 되돌리기: 이 커밋 revert면 `build_prompts`가 다시 `StaticPrompts`·`LangfusePrompts`를 고른다

### 4. 활성화 태스크와 배포 순서

- 바꾸는 것: `scripts/activate_prompts.py`, `.github/workflows/deploy.yml`, `docs/design/serving.md`
- 검증: `uv run pytest tests/unit/scripts/test_activate_prompts.py tests/unit/infrastructure/deploy/test_deploy_workflow.py -m "not eval and not integration and not e2e and not benchmark"` (실패면 0이 아닌 코드 · `Activate prompts`가 `Run migrations` 뒤, `Update the services` 앞)
- 되돌리기: 이 커밋 revert. 배포에 나간 뒤라면 이전 SHA로 다시 배포한다

### 5. 내부 경로 둘과 lab 스위치

- 바꾸는 것: `prompt_router.py`, `schemas/prompts.py`, `Services`·`dependencies`, `create_app`·`main.build`, `RuntimeSettings`의 스위치
- 검증: `uv run pytest tests/unit/presentation -m "not eval and not integration and not e2e and not benchmark"` (GET 응답 모양 · 스위치 기본값이면 POST가 라우터에 없음 · 켜면 같은 본문 재등록이 "새로 안 만듦")
- 되돌리기: 이 커밋 revert. 경로만 사라지고 읽기는 그대로다

### 6. 짝 검사

- 바꾸는 것: `tests/e2e/pair/`에 한 줄 더한다. 컨테이너 기동 전에 활성화 태스크를 돌리고 `GET /internal/v1/prompts`의 활성 해시가 이 커밋 yml과 같은지 본다. 짝 compose가 마이그레이션을 어디서 돌리는지 확인한 뒤 그 바로 뒤에 둔다
- 검증: `uv run pytest -m "pair and not eval"` (`heymoa-app:local` 이미지 필요. 없으면 실패로 본다)
- 되돌리기: 테스트만 revert

## 마지막 관문

6단계까지 끝난 뒤 APP 워크트리에서 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`를 한 번 통째로 돌리고, 짝 검사 `uv run pytest -m "pair and not eval"`를 돌린다. APP → PRO에는 PR이 없어서 CI가 돌지 않는다. **PRO → dev PR 전에는 이 둘이 유일한 관문이다.**

`openapi3-ai.yml`의 경로 둘과 PRO-59 `docs/contract.md`의 "프롬프트 활성화" 행 수정은 `/moa:finalize APP-1082`가 docs에 반영한다.

## 안 하는 것

- `scripts/register_prompts.py`·`LangfusePrompts`·`ProductionPrompts`·`drift` 삭제: APP-1083
- 배치 실행이 지정 `ContextVar`에 값을 넣는 쪽: APP-1084
- Grafana 패널: APP-1083
- 수신 인증: spec이 선택지 (a)로 뺐다
