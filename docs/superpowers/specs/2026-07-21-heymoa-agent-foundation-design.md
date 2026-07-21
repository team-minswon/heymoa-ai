# heymoa-agent 기반 설계 — 레이어 · 툴체인 · 작업 규약

- 날짜: 2026-07-21 · 상태: 승인됨 · 범위: 구현 착수 전 표준화 (코드는 A1 이슈부터)
- 상위: [3-서비스 아키텍처 & 통신 계약 설계](../../../../docs/superpowers/specs/2026-07-21-heymoa-service-contracts-design.md)

툴 선택마다 근거를 한 줄씩 남긴다. 6개월 뒤 "왜 이거지?"에 다시 답하지 않기 위해서다.

---

## 1. 레이어

```
src/heymoa_ai/
├── domain/         entities + ports(Protocol). 외부 의존 0
├── application/    use_cases: RunAnalysis, StreamAgentChat  ← 계약 엔드포인트 2개와 1:1
├── infrastructure/ LangGraph 그래프, LLM, Postgres, Linear/GitHub
└── presentation/   FastAPI 라우터 + 계약 pydantic 스키마 + DI
```

출처: [Clean Architecture in FastAPI](https://medium.com/@bhagyasithumini/how-to-implement-clean-architecture-in-fastapi-a-step-by-step-guide-8b73a75c650b)

**use case는 2개뿐.** 셋째가 생기려 하면 계약이 먼저 바뀌었어야 한다.

**유일하게 값비싼 결정 — LangGraph를 infrastructure로 민다.** `StreamAgentChat`은 `LLMPort`·`ToolPort`만 알고
그래프 구성·실행은 infrastructure가 한다. 비용은 어댑터 한 겹, 이득은 그래프를 갈아엎어도 use case와 그 테스트가
안 바뀐다는 것. **이 한 겹을 포기하면 나머지 레이어 구분은 장식이 된다.**

**경로 규칙** (A1에서 `.claude/rules/domain.md`로 분리):
> `domain/**`·`application/**` 편집 시 `fastapi`·`langgraph`·`langchain*`·`sqlalchemy`·`httpx`·`psycopg` import 금지.
> 외부 세계가 필요하면 `domain/ports/`에 Protocol을 추가한다.

## 2. SOLID = 장치

| 원칙 | 장치 |
|---|---|
| DIP | import-linter `forbidden` — CI가 실패시킨다 |
| ISP | 좁은 `Protocol` 포트. 만능 `Repository` 금지 |
| SRP | LangGraph 노드 = 상태 변환 하나. 파일이 커지면 경계가 틀렸다는 신호 |
| OCP·LSP | 도구 추가 = `ToolPort` 구현 1개. use case 무수정 |

CI가 강제하는 건 DIP 하나뿐. 나머지 셋은 **SDD의 태스크별 리뷰 게이트**가 지킨다.

---

## 3. 툴체인

```toml
[dependency-groups]
dev = ["pytest", "httpx", "respx", "testcontainers[postgres]", "schemathesis",
       "jsonschema", "ruff", "mypy", "import-linter", "pre-commit"]
```

| 영역 | 선택 | 근거 / 함정 |
|---|---|---|
| async 테스트 | **anyio 플러그인** | starlette가 이미 끌고 온다 (새 의존성 0). 클라이언트는 `AsyncClient(transport=ASGITransport(app))`. **pytest-asyncio와 동시 사용 금지**(충돌) |
| 계약 검증 | **schemathesis** | OpenAPI 3.1 주력. contract-first의 단일 최고 ROI 잡. **반드시 LLM 스텁 모드 앱에만** — 실모델 퍼징은 비용 폭발. 202+callback의 발신 측은 검증 못 함 |
| SSE 검증 | **Pydantic 모델 + `model_validate`** | OpenAPI에 스트림 이벤트 스키마 자리가 없다 → §3.7. 서버도 같은 결론(`asyncapi.yml` 수기 + 자작 검증기) |
| 외부 HTTP | **respx** + 손으로 쓴 fixture | contract-first니 "기대하는 형태"를 명시적으로 적는다. vcrpy는 최초 응답 수집 1회용, 상시 카세트는 유지비가 이득을 넘는다 |
| LLM 스텁 | **`GenericFakeChatModel`** (langchain_core) | respx로 SDK HTTP를 모킹하면 내부 형식에 커플링된다. **모델 인스턴스가 주입 가능해야 성립** — §1과 같은 결정의 다른 얼굴 |
| Postgres | **testcontainers** (`pgvector/pgvector:pg17`) | 컨테이너 수명이 fixture 수명에 묶인다. `TEST_DATABASE_URL`이 있으면 그걸 쓰는 4줄 분기로 CI 서비스 컨테이너와 공존 |
| 그래프 테스트 | **테스트마다 새 compile + `InMemorySaver`** | checkpointer 상태 누수가 실패 1순위. 노드는 `graph.nodes`로 단독 테스트 — **노드를 얇게 유지하는 게 최선의 투자** |
| 마이그레이션 | **Alembic (자체 스키마만)** | LangGraph는 자체 `checkpoint_migrations`를 갖는다. 이중 관리는 충돌원이고 `--autogenerate`가 DROP을 제안한다 |
| 의존성 방향 | **import-linter** | ast 자작은 grimp 재구현이 된다(순환·동적 import·재export). 계약 정의 10분 vs 며칠 |
| 린트·타입 | **ruff + mypy strict** | 신규라 부채 0이니 처음부터 조인다. ty는 mypy 플러그인 생태계(SQLAlchemy·Pydantic) 대체 불가 → 로컬 LSP만, **CI 게이트 제외** |
| eval | **넣는다 — 층을 갈라서** | 초안에서 "넣지 않는다"로 적었다가 뒤집었다. 결정론적 groundedness·trajectory match는 LLM 콜이 0이라 unit 층에 그냥 들어간다. LLM judge만 `eval` 마커로 분리 → [LLMOps 표준 §8](2026-07-21-langgraph-llmops-standard.md) |

### 설정 블록 (A1이 그대로 옮긴다)

```toml
[tool.ruff]
target-version = "py312"
line-length = 100

[tool.ruff.lint]
select = ["E4", "E7", "E9", "F", "I", "B", "UP", "C4", "N", "S", "ASYNC"]  # ASYNC = 블로킹 호출 탐지
ignore = ["E501"]                        # ruff format이 처리

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101"]

[tool.importlinter]
root_package = "heymoa_ai"

[[tool.importlinter.contracts]]
name = "Layered architecture"
type = "layers"
layers = ["heymoa_ai.presentation", "heymoa_ai.infrastructure",
          "heymoa_ai.application", "heymoa_ai.domain"]

[[tool.importlinter.contracts]]
name = "Inner layers are framework-free"          # ← 이 계약이 가장 값이 나간다
type = "forbidden"
source_modules = ["heymoa_ai.domain", "heymoa_ai.application"]
forbidden_modules = ["fastapi", "langgraph", "langchain_core", "sqlalchemy", "httpx", "psycopg"]
```

pre-commit 훅: `ruff check --fix` / `ruff format` / 공백·EOF·YAML.
**pytest와 mypy는 훅에 넣지 않는다** — 커밋이 느려지면 사람이 `--no-verify`를 쓴다. 둘은 CI에서.

**CI 6잡:** `ruff check` · `ruff format --check` · `mypy` · `lint-imports` · `pytest` · `schemathesis`(스텁 앱)

## 3.5 테스트 3층 — heymoa-server 규약 이식

유닛·통합·E2E **전부 가능하다.** 서버가 실제로 셋 다 돌린다(IT 15개 · E2E 8개 · DocsTest 9개, 전부 CI에서).

| 층 | 디렉토리 | 뜨는 것 | 서버 대응 |
|---|---|---|---|
| unit | `tests/unit/` | 없음. 포트는 fake 구현 | `*Test` (Kotest + MockK) |
| integration | `tests/integration/` | 앱 + testcontainers Postgres | `*IT` (`AbstractIntegrationTest`) |
| e2e | `tests/e2e/` | 백그라운드 uvicorn 실제 포트 + Postgres. 외부 API·LLM만 스텁 | `*E2eTest` (`AbstractE2eTest` + RestAssured) |

계약 준수는 테스트 층이 아니라 **CI 잡 하나**로 본다(§3.6). 서버의 `*DocsTest`에 대응하는 층은 만들지 않는다.

- `conftest.py`의 `pytest_collection_modifyitems`가 경로로 마커를 자동 부착 → `pytest tests/unit`과 `-m "not e2e"` 둘 다 된다. `--strict-markers` 필수(오타 마커가 조용히 무시되는 걸 막는다)
- 격리는 서버와 동일: **testcontainers 싱글톤 + 매 테스트 TRUNCATE**(서버 `PostgresDataCleanupExtension`). 트랜잭션 롤백 안 쓴다
- 테스트명은 한글. 게터·보일러플레이트 테스트 금지(YAGNI). 우선순위는 서버와 동일하게 **동시성 · 분기 흐름(멱등성·에러) · 핵심 E2E 흐름**

**서버에서 베끼지 않는 것 3개** — 서버의 실제 구멍이다:
1. gradle `test` 하나가 유닛부터 컨테이너까지 전부 돌려 "빠른 유닛만" 경로가 없다 → 우리는 마커로 가른다
2. `openapi3`·`asyncapi validate`가 CI에 없어 **계약 검증이 CI에서 안 돈다**(로컬 실행에 의존) → 우리는 계약 잡을 CI에 넣는다
3. 싱글톤 컨테이너 + TRUNCATE 조합이 병렬 실행과 양립 불가 → 켤 때 다시 본다

## 3.6 스펙 문서를 테스트에 붙이지 않는다

heymoa-server는 테스트가 스펙을 생성한다(restdocs-api-spec, 미문서화 필드 = 실패). **우리는 이 방향을 따라가지 않는다.**

- Python에 대응 도구가 없다(유일한 근사치 `pytest-api`는 2022-05 이후 사망). 자작하면 그게 곧 프로젝트가 된다
- 필요도 없다 — 계약이 이미 손으로 쓰인 진실의 원본이다. 생성할 게 아니라 지키기만 하면 된다

**계약 준수는 CI의 `schemathesis` 잡 하나로 본다.** 스텁 모드 앱에 스펙을 물려 돌리면
"500 안 남 / 응답이 문서화된 스키마와 일치 / 문서화 안 된 상태코드 없음"이 검증된다. 여기까지가 값이 나가는 구간이다.

Spectral 룰셋 · oasdiff 드리프트 검사 · example 정합 테스트 · 계약에 `additionalProperties: false` 추가는
**전부 restdocs 흉내이고 넣지 않는다.** 계약은 사람이 쓰고 사람이 리뷰한다. 실제로 드리프트가 사람을 물면 그때 본다.

## 3.7 SSE 테스트 — 계약화는 포기, 함정 4개

OpenAPI가 스트림 페이로드를 표현하지 못한다(FastAPI가 붙이는 `itemSchema`는 비표준, 일반 `StreamingResponse`는 추론 불가).
**6개 이벤트를 Pydantic 모델로 정의하고 테스트에서 `model_validate`** 하는 것이 유일한 실효 수단이다.
서버도 같은 결론에 도달했다 — `asyncapi.yml`은 수기이고 `AsyncApiContract`라는 자작 미니 검증기로 DTO 직렬화 결과를 대조한다.

1. **`TestClient`(동기)는 스트리밍에 부적합** — 전체를 모으거나 데드락. `httpx.AsyncClient.stream()` + `aiter_lines()`
2. **무한 제너레이터 + 타임아웃 없음 = 영구 행.** N개 수신 후 break + `pytest-timeout`
3. **keep-alive `: ping` 주석 라인** — 파서가 이벤트로 세면 어서션이 깨진다
4. **`await request.is_disconnected()` 누락 시 커넥션 누수** — 클라이언트를 중도 종료하고 풀이 회수되는지 E2E로 봐야 잡힌다

### 배포 순서

`alembic upgrade head` → `python -m heymoa_ai.setup_checkpointer`
(Alembic `env.py`의 `include_object`에서 `checkpoint*` 배제. 첫 마이그레이션에 `CREATE EXTENSION IF NOT EXISTS vector`)

### A1에서 실측할 것 (조사 시 미확인)

1. **`httpx ASGITransport`가 SSE를 스트리밍하는가, 앱 완주 후 감싸는가.** 후자면 무한 제너레이터 테스트가 영구 행에 걸린다 → 유한 제너레이터 또는 백그라운드 uvicorn
2. import-linter 설정 키 이름 (공식 문서 fetch 실패)
3. schemathesis v4 Python API 시그니처 (v3와 다름)
4. `GenericFakeChatModel`의 tool_calls 지원 여부. 없으면 `BaseChatModel` 서브클래스 20줄

### Postgres checkpointer 테스트 함정

`await checkpointer.setup()` 필수(안 부르면 테이블 없음) · 직접 커넥션은 `autocommit=True`, `row_factory=dict_row`
(빠뜨리면 조용히 깨진다) · 격리는 truncate 말고 **테스트마다 새 `thread_id`**

---

## 4. 작업 규약

```
Linear 이슈 루프              ← 병렬 단위는 "이슈"
  └ 이슈 1 = worktree 1 = 브랜치 1 = PR 1
      └ (필요시 brainstorming) → writing-plans → SDD 순차 + 태스크별 리뷰 게이트
```

**SDD는 구현 서브에이전트의 병렬 dispatch를 금지한다**("Dispatch multiple implementation subagents in parallel (conflicts)").
"병렬 가능한 건 worktree로"와 모순 아니다 — 한 계획의 태스크는 인터페이스·파일을 공유하지만 다른 이슈는 worktree로 갈라진다.

병렬을 쓰는 자리 셋: ①조사·리서치 ②서로 다른 근본 원인의 독립 실패(`dispatching-parallel-agents`) ③서로 다른 이슈.

**이슈 선택** — label `heymoa-ai` + **status `Todo`**. Linear 관계(blocked-by)는 쓰지 않는다 —
실제 운용은 상태 전이로 블록 해제를 표현한다(APP-66 완료 07:04:31 → APP-69 Backlog→Todo 07:04:41).
`Backlog`는 아직 막힌 것, `Todo`가 착수 가능. 스펙 §12 의존 그래프와 어긋나면 **Linear가 진실**.

**brainstorming 판정** — 이슈가 "무엇"만 말하고 "어떻게"가 스펙에 없으면 brainstorm, 있으면 writing-plans 직행.
직행: A1·A3 / brainstorm: A2·A4·A5.

**브랜치·커밋·PR** — heymoa-server 규약에 맞춘다. 단 서버는 커밋 스타일이 혼재(`feat(x):`와 `[APP-51]`)하므로
**Conventional Commits로 통일**하고 Linear 키는 브랜치·PR 제목에서만 쓴다.

- 기본 브랜치 `dev`, feature → dev PR, dev → main은 배포 시점
- 브랜치명 `<type>/<이슈번호>/<slug>` (예 `feat/69/fastapi-scaffold`).
  **식별자는 전부 영어** — Linear가 주는 이름(`feature/app-69-heymoa-ai-프로젝트-스캐폴드-...`)은 한글이라 쓰지 않는다.
  같은 이유로 `.harness/` 파일명 슬러그도 ASCII만 남긴다(한글 경로는 git 출력에서 8진수 escape로 깨진다)
- 커밋 `feat(chat): SSE 이벤트 직렬화 추가` — 태스크당 최소 1커밋(리뷰 diff가 태스크 경계와 일치해야 판정 가능)
- worktree `.worktrees/<이슈번호>/`, PR은 draft로 열고 CI 6잡 통과 후 ready
- `.github/` 템플릿(이슈 2종·PR)은 heymoa-server에서 이식. PR 템플릿의 Verification은 우리 CI 6잡,
  Checklist에 레이어 규칙과 `toolCredentials` 항목 추가

**superpowers 핸드오프는 파일로** — 붙여넣은 것과 출력된 것은 세션 끝까지 컨텍스트에 남고 매 턴 다시 읽힌다.
dispatch에는 5요소만(위치·brief 경로·이전 인터페이스·해소한 모호성·리포트 경로), **정확한 값은 brief 파일에만**.
응답은 15줄 미만. **이전 태스크 요약을 누적 붙여넣지 않는다**(실사례 42k자 중 99%가 붙여넣은 이력).

---

## 5. 이력 추적

### 구멍

`sdd-workspace` 스크립트가 **매 실행마다** `printf '*\n' > .superpowers/sdd/.gitignore`를 재작성한다 —
고쳐도 되돌아간다. 그래서 brief·report·diff·progress가 git에 안 남는다.
더 나쁜 건 **리뷰어 판정은 애초에 파일이 없다**(`task-reviewer-prompt.md`에 저장 경로 규약 없음) — 텍스트로 반환되고 턴과 함께 소멸.

남는 건 계획서와 최종 커밋뿐. **"리뷰어가 뭘 지적해서 이렇게 바뀌었나"가 증발한다.**

### 보완 2겹 (순서 있음)

1. **리뷰 판정을 파일로 강제** — dispatch 시 `.superpowers/sdd/task-N-review.md`에 판정 전문을 쓰게 지시.
   구현자의 `task-N-report.md`와 대칭. **이게 없으면 2가 복사할 대상이 없다**
2. **Stop 훅이 수거** — `.claude/hooks/harness_log.py`가 턴 종료 시 `.superpowers/sdd/*.md`를
   `.harness/sessions/<user>/<date>/NN-slug.sdd/`로 복사. `review-*.diff`는 제외(리포트의 BASE..HEAD SHA로 재생성).
   SDD 한 런 = 한 턴이므로 Stop 1회로 전부 수거된다 — `SubagentStop`보다 단순하고 커버리지가 넓다

### 세 겹

| 겹 | 어디 | 커밋 |
|---|---|---|
| 결정 | `docs/superpowers/{specs,plans}/` | ✅ |
| 코드 | 커밋 히스토리 + PR | ✅ |
| 과정 | `.harness/sessions/<user>/<date>/` — 대화 `NN-slug.md` + `NN-slug.sdd/` | ✅ |
| 하네스 자체 | `.harness/` — `CHANGELOG.md`(버전) · `README.md`(지도) · `discipline.md`(깎는 규율) | ✅ |

**세팅 원본은 `.claude/`에 둔다** — Claude Code가 거기서만 읽는다. `.harness/`로 옮기면 심볼릭/동기화 레이어가 생기고
드리프트한다. 대신 각 세션 기록 헤더에 `하네스 vX.Y.Z · <git SHA>`를 찍어 그 턴이 어떤 하네스로 실행됐는지 남긴다.
버전의 단일 출처는 `CHANGELOG.md`의 첫 `## v` 줄이고 훅이 거기서 읽는다.

**`.harness/`는 GitHub에 올라간다.** 리포가 public이 되면 설계 논의 전문이 공개된다는 뜻이다 — private 유지가 전제.

### 기각한 대안

`.gitignore` 수정(매 실행 덮어씀) · `SubagentStop` 훅(기록 시점 보장 없음, 더 복잡) ·
git notes(기본 push 안 됨) · PR 본문 첨부(gh 인증 후 별도 검토)

---

## 6. 연기·불채택

| 항목 | 사유 | 재개 시점 |
|---|---|---|
| 동시 worktree 상한 | A1이 전부를 블록 | A1 머지 |
| Linear 접근 수단 (MCP vs API key) | 인증 전, 자동 루프 스킬도 없음 | 이슈 조회 자동화 시 |
| PreToolUse 차단 훅 | 코드 0줄이라 차단 대상 없음 | 첫 규약 위반 발생 시 |
| `.claude/skills/next-issue/` | 쿼리 검증 불가. 검증 못 한 스킬은 쓰레기 | Linear 인증 후 |
| ~~eval 도구~~ | **해소됨** — 층을 갈라 채택 | [LLMOps 표준 §8](2026-07-21-langgraph-llmops-standard.md) |
| `pyproject.toml` 실제 파일 | 가리킬 패키지가 없어 `lint-imports` 검증 불가 | A1 첫 태스크 |

**서브에이전트 3개를 만든다** (`.claude/agents/`) — 초안에서 "자작 0개"로 적었다가 뒤집었다.
superpowers의 프롬프트는 범용이라 **이 프로젝트가 뭘 틀리는지 모른다**: 계약 6개 이벤트, 레이어 경계,
`toolCredentials` 취급, SSE 함정. 그걸 매번 계획서 `Global Constraints`로 실어 나르는 것보다
역할에 박아두는 편이 싸다. superpowers 흐름(brainstorming → writing-plans → SDD)은 골자 그대로 두고 그 위에 얹는다.

| 에이전트 | 도구 | 하는 일 |
|---|---|---|
| `planner` | 읽기 + Write | 이슈 → 계획서. Global Constraints를 매번 박는다. 코드는 안 쓴다 |
| `implementer` | 편집 + Bash | 태스크 하나를 TDD로. 이 프로젝트가 자주 틀리는 5가지를 명시 |
| `verifier` | 읽기 + Bash + Write | 계약·레이어·토큰·테스트 검증. 판정을 `task-N-review.md`에 남긴다 |

**만들지 않는다:** 오케스트레이터(SDD가 그 역할) · ast 의존성 검사(import-linter) ·
`docs/prd.md`(상위 스펙 §8·§12·§13이 PRD) · `docs/development.md`(CLAUDE.md와 중복) · Makefile(`cp` 한 줄)

## 7. 착수 전 블로커 (사람이 해야 한다)

GitHub remote 없음 → `git remote add origin` · gh 미인증 → `gh auth login` ·
Linear 미인증 → 대화형 세션 `/mcp` 또는 `LINEAR_API_KEY`
