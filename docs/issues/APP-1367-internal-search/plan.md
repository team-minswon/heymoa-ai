# 에이전트 검색 내부 경로와 내부 요청 인증 — 구현 순서

- 이슈: [APP-1367](https://linear.app/minswon/issue/APP-1367)
- spec: docs `docs/app-1367/internal-search:projects/PRO-68-에이전트-검색과-할-일-데스크톱-CLI/spec/APP-1367/spec.md` @ `6539403`
- 프로젝트 브랜치: `pro-68/에이전트-검색과-할-일-데스크톱-CLI` ← `dev`
- APP 브랜치: `feat/app-1367/internal-search` ← `pro-68/에이전트-검색과-할-일-데스크톱-CLI`
- 병합: APP → PRO 는 squash(PR 리뷰·검사 넷 통과 뒤), PRO → `dev` 는 PRO-68 의 APP 이 다 들어온 뒤 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | `openapi3-ai.yml`(origin/main)에 새 경로가 없다. `test_contract.py` 는 계약에 없는 경로를 건너뛰므로(`test_계약의_모든_경로가_구현에_있다` 는 계약→구현 방향만 본다) 미러 전에도 깨지지 않는다. 기존 경로 응답 목록에 401 을 더하면 `test_계약에_없는_응답을_내보내지_않는다` 가 main 과 어긋나므로, **401 은 새 경로 넷에만 적고 기존 경로는 검사를 켜는 이슈에서 적는다**(사용자 확인). 미러(`openapi3-ai.yml` 경로 넷·보안 스키마, `server-ai.md` §4)는 `/moa:finalize` 가 docs 에 반영한다. pydantic 모델 이름을 spec 제안(`docs/openapi.yaml`)의 스키마 이름과 같게 지어 `ALIASES` 를 늘리지 않는다 |
| 계약 | 오류 코드 | spec 이 정한 424 `SEARCH_UNAVAILABLE` 은 HTTP 표면에서만 옮긴다. `policies/failures.py` 의 `code_of` 표는 SSE·callback 과 공용이라 `SearchUnavailableError` 를 거기 더하면 채팅 error 프레임 어휘가 바뀐다. 그래서 `CapacityError` 처럼 `exception_handlers.py` 에서 유형으로 따로 잡는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 에 실측 수치가 없다. `limit` 기본값·상한은 정책 값이고 값은 이 이슈가 정한다(챗봇 렌더 상한 `RenderingLimits` 규모에 맞춤). Service Connect 5xx 축출 근거는 `exception_handlers.py` `_DOMAIN_STATUS` docstring 의 운영 기록이다 |
| 경계 | 호출자·마이그레이션·테스트 더블 | 검색 포트 넷은 이미 `container.assemble` 이 챗봇용으로 조립한다(`build_search`, `build_proposal_search`, `build_knowledge_index`, `AgendaIndexDao`). 새 포트·마이그레이션은 없다. `NoteScopeVo(` 생성 자리는 src 6곳·테스트와 벤치마크 14곳이고, `workspace_id` 를 읽는 곳은 0곳이다(`git grep`). `ProjectKnowledgeRepository.find_scores` 는 부르는 곳이 없어 이번이 첫 호출자다. presentation 은 infrastructure 를 import 할 수 없어(import-linter "웹 표면은 조립을 모른다") 지표 콜백은 `main.py` 가 `Services` 로 넣는다 |
| 되돌리기 | 복구 비용 | 읽기 전용이라 데이터가 남지 않는다. 기존 경로 검사는 기본 꺼짐이라 배포만으로는 동작이 바뀌지 않는다. 각 단계는 커밋 revert 로 원상복구된다 |
| 사람에게 물은 것 | spec 의 열린 질문 | "server·lab 의 헤더 추가를 어디서 하나"는 열어 둔 채 진행한다(사용자 확인). 기존 경로 검사가 기본 꺼짐이라 ai 구현 순서에 영향이 없다. 아래 "안 하는 것"에 둔다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `domain/value_objects/search.py` | `NoteScopeVo(workspace_id, note_ids)`. `workspace_id` 는 아무도 안 읽는다 | `note_ids` 만 남긴다. docstring 을 "허용된 노트 목록"으로 |
| `application/services/chat/search/scoped_search.py`, `infrastructure/tools/{agendas,proposals,transcripts}.py`, 테스트·벤치마크 14곳 | `NoteScopeVo(turn.workspace_id, …)` | 첫 인자 제거. 워크스페이스 밖 노트를 거르는 `allowed.allows` 는 그대로 둔다 |
| `application/services/rank_fusion.py` | `ranks_of` · `fused_score` · `fuse_lists` | 축 여럿의 점수 표를 받아 RRF 로 한 순서를 내는 함수 하나를 더한다 |
| `application/services/project_analysis/project_candidate_service.py` | `_candidates_of` 가 두 축 합치기를 직접 한다 | 위 함수를 부른다. 같은 규칙이 두 벌이 되지 않게 한다 |
| `application/policies/retrieval.py` | 전사 검색 정책 | 검색 경로의 `limit` 기본값·상한 정책 모델을 더한다 |
| `infrastructure/policies/heymoa.yml`, `infrastructure/policies/loading.py` | 정책 manifest | 위 정책 값과 로딩 |
| `application/services/internal_search_service.py` | (신규) | 대상별 검색 유스케이스. 포트 넷을 받아 범위 그대로 부르고, `limit` 을 정책으로 검증하고, 지식은 프로젝트마다 `find_scores` 로 재서 모은 뒤 두 축을 합친다(`semantic` 이 None·NaN 이면 그 축에서 뺀다). 결과는 순위순 목록 |
| `domain/exceptions.py` | `SearchUnavailableError` 있음 | `limit` 상한 초과 오류를 더한다(400) |
| `infrastructure/container/__init__.py` | `Container` 에 `chat` 등 | `internal_search` 필드. 챗봇과 같은 포트 인스턴스로 만든다 |
| `presentation/internal_auth.py` | (신규) | 토큰 설정·검사 켬 여부·거절 보고 콜백을 담는 값과, FastAPI 의존 둘 — 항상 검사하는 것(검색), 설정이 켜졌을 때만 막고 꺼져 있으면 보고만 하는 것(기존). `hmac.compare_digest`. 설정된 토큰이 비면 항상 실패 |
| `presentation/api/v1/router.py` | `internal_router(tags)` | 라우터 의존을 받는다 |
| `presentation/api/v1/agent_chat_router.py`, `prompt_router.py`(lab 포함) | 의존 없음 | 기존 경로용 검사 의존. 응답 목록에 401 을 더하지 않는다 |
| `presentation/api/v1/search_router.py` | (신규) | `POST /internal/v1/{transcripts,proposals,agendas,knowledge}/search`. 항상 검사 의존, 응답 400·401·424 문서화 |
| `presentation/schemas/search.py` | (신규) | 요청·응답 pydantic. 이름은 spec 제안과 같게, 범위 `min_length=1` |
| `presentation/services.py`, `dependencies.py` | `chat`·`turns`·`prompts` | `internal_search`, `auth` 와 의존 별칭 |
| `presentation/exception_handlers.py` | `CapacityError` 만 유형으로 따로 잡는다 | `SearchUnavailableError` 를 424 `SEARCH_UNAVAILABLE`, 상한 초과를 400 `INVALID_REQUEST`, 토큰 실패를 401 `UNAUTHORIZED` 로 |
| `presentation/api/v1/__init__.py` | `ROUTERS` 둘 | 검색 라우터 추가 |
| `infrastructure/config/settings.py` | `RuntimeSettings.lab_routes_enabled` 등 | 기존 경로 검사 켬 설정(`INTERNAL_AUTH_ENFORCED`, 기본 꺼짐). 토큰은 기존 `ServerSettings.internal_token` 을 그대로 쓴다 |
| `infrastructure/observability/internal_auth.py` | (신규) | 거절 카운터. 속성은 경로·이유(없음·틀림)·막았는지 |
| `main.py` | `Services(chat, turns, prompts, …)` | `internal_search`, `auth`(설정 + 관측 콜백)를 채운다 |

## 순서

### 1. `NoteScopeVo` 의 워크스페이스 필드 제거

- 바꾸는 것: `domain/value_objects/search.py` 와 생성 자리 20곳. 동작 변화 없음
- 검증: `uv run mypy && uv run pytest -m "not eval and not integration and not e2e and not benchmark" && uv run pytest -m "benchmark and not eval"`
- 되돌리기: 이 커밋 revert 로 원상복구

### 2. 두 축 순위 합치기 공유

- 바꾸는 것: `rank_fusion.py` 에 함수 하나, `project_candidate_service._candidates_of` 가 그것을 부른다. 동작 변화 없음
- 검증: `uv run pytest tests/unit/application/project_analysis -m "not eval"` 와 rank fusion 단위 테스트
- 되돌리기: 이 커밋 revert

### 3. 검색 유스케이스와 `limit` 정책

- 바꾸는 것: 정책 모델·manifest·로딩, `internal_search_service.py`, 상한 초과 오류, `Container.internal_search`. 아직 HTTP 표면이 없다
- 검증: 유스케이스 단위 테스트(포트 대역으로 범위 그대로 전달·넓히지 않음·상한 초과·지식 두 축 합치기) + `uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 이 커밋 revert. 부르는 곳이 없어 영향 없음

### 4. 내부 토큰 검사

- 바꾸는 것: `internal_auth.py`, `internal_router` 의 의존 인자, 기존 라우터에 검사 의존, 설정, 관측, `Services.auth`, 401 처리. 기본 설정에서 기존 경로 동작은 그대로이고 거절 지표만 쌓인다
- 검증: `uv run pytest tests/unit/presentation -m "not eval"` — 설정 꺼짐이면 토큰 없이 202·지표 1건, 켜짐이면 401, 올바른 토큰이면 202, `/health` 는 토큰 없이 200
- 되돌리기: 이 커밋 revert. 설정이 꺼진 채 배포되므로 운영 영향 없음

### 5. 검색 경로 넷

- 바꾸는 것: `search_router.py`, `schemas/search.py`, 의존·라우터 목록, 424·400 처리. 4단계의 항상 검사 의존을 처음부터 단다 — 인증 없는 검색 경로가 존재하는 커밋을 만들지 않는다
- 검증: `uv run pytest tests/unit/presentation -m "not eval"` — 토큰 없으면 401, 빈 범위 400, 상한 초과 400, 포트가 `SearchUnavailableError` 면 424, 정상 200 순위순. `test_contract.py` 가 그대로 통과
- 되돌리기: 이 커밋 revert

### 6. 실패 경로 테스트 (tester)

- 바꾸는 것: spec 성공 기준 중 DB 가 필요한 것 — 노트 A 범위로 노트 B 고유 단어를 찾으면 0건, 같은 질의·같은 노트 범위에서 챗봇 `transcripts.search`·`proposals.search` 와 새 경로의 전사·명제 상위 결과가 같은 순서
- 검증: `uv run pytest -m "integration and not eval"`
- 되돌리기: 테스트만 더한다

## 마지막 관문

6단계가 끝나고 PR 을 열기 전에 검증 전문을 한 번 돌린다.

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

기존 경로에 검사 의존이 붙었으므로 짝 검사도 돌린다 — server 는 아직 헤더를 안 보내고, 설정이 꺼진 상태에서 채팅이 끝까지 도는지 본다. `heymoa-app:local` 이미지가 없으면 실패로 본다.

`uv run pytest -m "pair and not eval"`

PR 은 `pro-68/에이전트-검색과-할-일-데스크톱-CLI` 로 올린다. 피어 리뷰는 `code-review` skill 프로토콜을 따른다.

## 안 하는 것

- 계약 미러(`openapi3-ai.yml`, `server-ai.md` §4). `/moa:finalize` 가 docs 에 반영한다
- 기존 경로 응답 목록의 401 문서화와 운영에서 검사를 켜는 일. server·lab 이 헤더를 싣는 작업과 함께 한다 — 그 작업을 APP-1368, [APP-500](https://linear.app/minswon/issue/APP-500), 새 이슈 중 어디서 할지는 열려 있다
- 검색 품질 조정, 챗봇 검색 범위 변경
- `TRANSCRIPT_SEARCH` 같은 기존 검색 상수를 manifest 로 옮기는 일
