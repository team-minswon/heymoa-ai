# 회의 뒤 분석의 AI 판정 — 구현 순서

- 이슈: [APP-569](https://linear.app/minswon/issue/APP-569)
- spec: docs `origin/docs/app-569/post-meeting-judgment:projects/PRO-34-회의-결과-확정과-프로젝트-연결/spec/APP-569/spec.md` @ `a549e0f` (계약 제안 `docs/openapi.yaml` 같은 SHA)
- 프로젝트 브랜치: `pro-34/meeting-results-project-links` ← `dev`
  - 레지스트리 형식대로면 docs 폴더 이름(`pro-34/회의-결과-확정과-프로젝트-연결`)이지만, 이 레포의 PRO-34 브랜치는 APP-565·APP-577 이 이미 합쳐진 영어 이름 하나다. 새로 만들지 않는다
- APP 브랜치: `feat/app-569/post-meeting-judgment` ← `pro-34/meeting-results-project-links` (워크트리 `.worktrees/app-569`)
- 병합: APP → PRO 는 PR 없이 `merge-worktree.sh` 로 squash. PRO → dev 는 PRO-34 마감 때 heymoa-server·heymoa-web 의 `pro-34` 와 함께 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | `openapi3-ai.yml` 은 heymoa-ai 소유 수기 원본이고 구현이 먼저다(`contracts/README.md` 2.1). 제안 필드 이름은 서버 spec `2aec254` 와 서버 세션이 같은 이름으로 받기로 했다(2-5 담당·기한 구조화, 2-7 리더·요청 입력). 서버는 이미 COMPARISON 수신을 지웠고(`dc58baf3`) 회의 분석을 새 입력 없이 자동 요청한다(`e9345ba2`, 서버 세션 보고). AI 가 새 필드를 required 로 받으면 서버 2-7 전까지 두 브랜치를 함께 띄운 환경에서는 422 가 난다. 세 레포 `pro-34` 를 함께 병합하므로 계약 위반이 아니고, 함께 띄워 확인하는 것은 서버 2-7 뒤다. AI `tests/unit/presentation/test_contract.py` 는 docs 계약과 wire 를 대조하므로 정본이 갱신되기 전 단계들에서는 실패가 정상이다 — 「마지막 관문」 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 의 숫자는 파일 수뿐이고 `2ad48e56` 에서 grep 으로 셌다: COMPARISON src 13·tests 28(fixture 제외), 승인 참조 의존 src 30·tests 43. 발화 창·후보 수·확장 깊이·호출 시간 초과는 잰 적이 없어 정책 파일에 "한계선, 골든 셋으로 조인다"로 두고 10단계에서 잰다. 실시간 lane 이 전사를 다 덮지 못하는 노트 수는 모른다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 구형 lane 은 `container/__init__.py`(`Container.analyze`)·`presentation/dependencies.py`·`presentation/services.py`·`api/v1/router.py` 가 부르고, `tests/doubles/assembly.py`·`ports.py`·`models.py`·`app.py`, `tests/factories/policies.py`·`transcripts.py` 가 대역이다. 보조 전사 색인(`TranscriptIndexingService`)을 부르는 곳은 `transcript_analysis.py` 하나라 2단계에서 옮긴다. `infrastructure/agent/analysis/runtime.py`·`domain/entities/analysis.py`·`ledger.py` 는 구형 lane 만 쓴다(구현 때 grep 으로 다시 확인). 출력 스키마 가드 `tests/unit/infrastructure/agent/test_output_schemas.py` 가 모든 구조화 출력의 `$ref` 옆 키워드를 막는다. 다음 마이그레이션 번호는 `0016` 이다. `TaskStatus` 는 `application/dto/project_analysis/input.py` 에 있어 domain 규칙이 참조하지 못한다 |
| 되돌리기 | 복구 비용은 얼마인가 | 단계마다 커밋 하나라 revert 로 돌아간다. 데이터를 만드는 것은 7단계의 AI DB 색인 표 하나이고 파생 데이터라 downgrade 로 지워도 원본을 잃지 않는다. 구형 lane 의 DB 표는 지우지 않는다. heymoa `heymoa` DB 는 건드리지 않는다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 설계 결정은 모두 사용자가 답했다(spec 「검토한 다른 안」). 남은 둘: 정책 값은 10단계 골든 셋으로 정한다. "프로젝트 대비 실패 = RELATIONS 실패"는 서버 세션 사용자의 확인 대기이고, 뒤집히면 8단계의 실패 처리만 바뀐다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `presentation/schemas/meeting_input.py`·`meeting_analysis.py` | 회의 분석 요청 wire | 발화 `startedAtMs`, `analysisDate`·`approvalVersion`·`participants`·`agendas`, 최상위 `workspaceId`·`requestedBy` |
| `application/dto/meeting_analysis/input.py` | `MeetingInput`·`MeetingUtterance` | 네 값과 발화 시작 시각, `MeetingParticipant`·`MeetingAgenda`, `to_transcript()` |
| `application/dto/meeting_analysis/job.py` | 요청·작업 값 | 지식 조회 주체(`KnowledgeReader`, `application/dto/project_knowledge.py` 재사용) |
| `infrastructure/persistence/meeting_archive.py` | 입력 해시·보관 | 새 입력이 `input_version` 에 들어가고 결과 보관이 새 목록을 싣는다 |
| `application/services/meeting_execution.py` | 실행·보관 | 보조 전사 색인을 분석과 나란히 걸고 회수한다 |
| `application/services/transcript_analysis.py` 외 구형 lane 파일 | 구형 3섹션 분석 | 삭제(3단계 목록) |
| `domain/entities/analysis.py`·`ledger.py` | 구형 결과 타입·원장 | 삭제. 쓰는 곳이 구형 lane 뿐이다 |
| `application/dto/project_analysis/*`·`services/project_generation.py`·`project_references.py`·`agent/analysis/project.py`·`project_output.py`·`server/schemas/project_*`·`presentation/schemas/project_*` | COMPARISON·CONCEPT_SUMMARY | COMPARISON 부분 삭제, 할 일 담당·기한 구조화 |
| `domain/value_objects/task.py` | (신규) | `TaskStatus` 를 domain 으로 옮긴다 |
| `application/dto/assignee.py` | (신규) | 담당 참조: 화자·참여자(분석 결과), 사람·회의 라벨(프로젝트 항목) |
| `application/dto/meeting_analysis/result.py`·`assignment.py` | `RelationResult` | `assignments`·`project_relations`·`task_changes`. 담당·기한 값은 `assignment.py` 에 따로 둔다 |
| `application/interfaces/meeting_analysis.py` | `MeetingGenerator` | 담당·기한, 프로젝트 대비 생성 메서드 |
| `application/services/meeting_generation.py` | RELATIONS·EVALUATION·SUMMARY 순서 | RELATIONS 안에서 ①→②→③ 차례, 하나라도 실패하면 영역 실패 |
| `application/services/meeting_assignments.py` | (신규) | 발화 창 선택, 담당·기한 선별 |
| `application/services/meeting_project_relations.py` | (신규) | 프로젝트 관계·할 일 변경 선별, 끝낼 표시·상태 붙이기 |
| `application/services/project_candidates.py` | (신규) | 색인 따라잡기, 후보 검색과 Graph Retriever 확장 |
| `application/interfaces/project_knowledge_index.py` | (신규) | 색인 port |
| `domain/value_objects/project_relation.py` | 관계 종류와 라벨 | 정의에 끝낼 표시·할 일 상태 규칙 |
| `infrastructure/agent/analysis/assignment_output.py`·`project_relation_output.py` | (신규) | 모델 출력 스키마. `meeting_output.py` 가 266줄이라 따로 둔다 |
| `infrastructure/agent/analysis/meeting.py`·`infrastructure/rendering/meeting.py`·`meeting_assignments.py` | 생성기·렌더 | 두 호출의 렌더와 파싱. 담당·기한 창 렌더는 요약 렌더처럼 파일을 따로 둔다 |
| `infrastructure/persistence/search/project_knowledge_index.py`·`migrations/versions/0016_project_knowledge_index.py` | (신규) | `PgProjectKnowledgeIndex` 와 표. 행 모델 없이 SQL 문으로 읽고 쓴다(구현 때 확인: ORM 행을 쓰는 곳이 없다) |
| `application/services/rank_fusion.py` | (신규) | `live/retrieval.py` 의 순위 합(RRF)을 옮겨 두 검색이 같은 규칙을 쓴다 |
| `infrastructure/server/schemas/meeting_results.py` | RELATIONS 결과 wire | 세 목록 |
| `infrastructure/server/schemas/project_knowledge.py`·`infrastructure/tools/project_knowledge.py`·`rendering/project*.py` | 서버 응답의 `assigneeText`·`dueText` | 서버 2-5 계약의 구조화 담당·기한 |
| `application/policies/meeting_analysis.py`·`infrastructure/policies/meeting-analysis.yml`·`prompts.yml` | 세 영역 호출·그래프 상한 | 두 호출, 발화 창, 후보 수·확장 깊이. `meeting/assignments`·`meeting/project-relations` 프롬프트 |
| `infrastructure/container/lanes.py`·`__init__.py` | 분석·회의·프로젝트 lane 조립 | 구형 lane 제거, 회의 lane 에 색인·지식 조회·Graph Retriever 조립 |
| `tests/evaluation/meeting_analysis/` | 관계·요약 smoke | 담당·기한·충돌 골든 셋. 구형 `tests/evaluation/analysis/cases/` 전사를 옮겨 온다 |

## 순서

단계 검증의 pytest 에는 `not eval` 을 반드시 붙인다. 계약 대조(`tests/unit/presentation/test_contract.py`)는 1·3·4·5·6·8단계에서 docs 정본과 어긋나 실패하는 것이 정상이라 단계 검증에서 뺀다.

### 1. 회의 분석 요청 입력 확장

- 바꾸는 것: 요청 wire 에 발화 `startedAtMs`·`analysisDate`·`approvalVersion`·`participants`·`agendas`·`workspaceId`·`requestedBy` 를 더하고 `MeetingInput`·작업 값으로 옮긴다. 참여자 종류·id·이름, 사전 안건 id·내용, 음수 아닌 판·시각의 불변식은 값을 만들 때 검사한다. 네 값과 발화 시각은 `input_version` 에 들어가고 요청자는 들어가지 않는다. `tests/fixtures/meeting_analysis/request.json`·`cases.json`·`smoke/*.json` 을 새 필드로 고친다
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/presentation/meeting_analysis tests/unit/infrastructure/persistence/test_meeting_archive.py -m "not eval and not integration and not e2e" && uv run mypy` — 넷 중 하나만 달라도 `input_version` 이 다른 테스트, 요청자는 해시에 안 들어가는 테스트 포함
- 되돌리기: 이 커밋 revert

### 2. 보조 전사 색인을 회의 분석 실행으로 이전

- 바꾸는 것: `MeetingInput.to_transcript()` 가 발화 id·내용·시작 시각·화자로 전사를 만든다(끝 시각이 없어 시작 시각을 같이 쓴다. 조각 레코드는 시작 시각만 저장한다). `MeetingExecution.execute` 가 `transcript_analysis.py` 의 "분석과 나란히 걸고 끝나면 회수" 방식으로 `TranscriptIndexingService.index_transcript` 를 부르고, 색인 실패·시간 초과는 로그만 남긴다. 시간 초과는 기존 `policies.indexing.timeout_seconds` 를 쓴다. `build_meeting_analysis` 가 `PgTranscriptIndex` 를 받는다
- 검증: `uv run pytest tests/unit/application/meeting_analysis -m "not eval and not integration and not e2e" && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter` — 실시간 단위가 덮으면 다시 자르지 않음, 색인 실패가 결과를 안 바꿈, 분석이 끝나면 색인 작업 회수. `tests/unit/application/analysis/test_transcript_analysis.py` 의 색인 사례를 옮겨 온다
- 되돌리기: 이 커밋 revert. 구형 lane 이 아직 있어 색인이 두 번 걸릴 수 있지만 `covered_by_live`·`reindex` 잠금으로 결과는 같다

### 3. 구형 3섹션 분석 lane 제거

- 바꾸는 것: 아래를 지운다
  - src: `presentation/api/v1/analyses.py`(와 `router.py` 등록), `presentation/schemas/analysis.py`·`analysis_ledger.py`, `presentation/dependencies.py`·`services.py` 의 `analyze`, `Container.analyze` 와 `build_analysis`, `application/services/transcript_analysis.py`, `application/interfaces/analyzer.py`·`analysis_archive.py` 와 `notifier.py` 의 구형 통지, `application/dto/analysis_job.py`, `application/policies/sections.py`, `infrastructure/policies/sections.yml` 과 `heymoa.yml`·`loading.py` 의 `analysis`, `infrastructure/agent/analysis/analyzer.py`·`section.py`·`state.py`·`timeouts.py` 와 `__init__.py` 공개면, `infrastructure/persistence/analysis_archive.py`, `infrastructure/server/notifier.py`·`schemas/callback.py`, `infrastructure/rendering/ledgers.py`, `prompts.yml` 의 `analysis/*`, `infrastructure/agent/analysis/runtime.py`, `domain/entities/analysis.py`·`ledger.py`(`SourceCandidate`·원장 포함 — 구현 때 grep 하니 쓰는 곳이 구형 lane 뿐이라 옮기지 않고 지운다), `infra/policies/pair.yml` 의 `analysis`
  - scripts·docs: 구형 분석기만 부르는 `scripts/run_analysis_eval.py`·`verify_live_context.py` 와 `register_datasets.py` 의 `analysis-golden`, `docs/design/analysis-sequence.md` 와 `architecture.md`·`agent-graphs.md`·`erd.md`·`llmops/eval.md`·`README.md`·`tests/evaluation/README.md` 의 구형 서술
  - tests: `tests/e2e/test_analyses.py`, `tests/e2e/pair/test_analysis_lane.py`, `tests/integration/test_analyses_idempotency.py`·`test_analysis_graph.py`·`test_analysis_result_store.py`, `tests/unit/application/analysis/` 의 `test_sections_policy.py`·`test_transcript_analysis.py`(콜백 출처·색인 검사는 살아 있는 코드라 남긴다), `tests/unit/infrastructure/agent/analysis/`, `tests/unit/infrastructure/server/test_notifier.py`, `tests/unit/presentation/analysis/`·`test_analysis_ledger.py`, `tests/unit/domain/test_analysis.py`·`test_ledger.py`, `tests/unit/infrastructure/rendering/test_ledgers.py`, `test_contract.py`·`test_output_schemas.py`·`test_policies.py`·`test_manifest.py`·`test_dependencies.py`·`test_server_contract.py` 의 구형 항목, `tests/evaluation/analysis/test_quality.py`·`rules.py`·`loading.py` 와 `test_summary_smoke.py` 의 구형 overview 기록, 대역·팩토리의 구형 부분(`tests/doubles/models.py` 포함). `tests/integration/test_embeddings.py` 는 색인 검사면 남기고 구형 참조만 고친다
  - `tests/evaluation/analysis/cases/` 전사는 `tests/evaluation/meeting_analysis/transcripts/` 로 옮긴다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest -m "not eval and not integration and not e2e"` 와 `grep -rn "internal/v1/analyses\b\|sections.yml\|TranscriptAnalysisService" src tests` 가 0 건
- 되돌리기: 이 커밋 revert. DB 표는 그대로라 잃는 데이터가 없다

### 4. COMPARISON 목적 제거

- 바꾸는 것: `ProjectPurpose.COMPARISON`, `application/dto/project_analysis/comparison.py`, `ProjectInput.meeting`, `ProjectGenerator.compare` 와 `project_generation.py`·`project_references.py` 의 비교 분기·검증, `agent/analysis/project.py`·`project_output.py` 의 비교 출력, `persistence/project_archive.py`·`server/schemas/project_callback.py`·`project_result_archive.py`·`project_results.py`·`presentation/schemas/project_analysis.py`·`project_input.py` 의 비교 모양, `project-analysis.yml`·`application/policies/project_analysis.py` 의 `comparison`, `prompts.yml` 의 `project/comparison` 을 지운다. CONCEPT_SUMMARY 실행·보관 뼈대는 남긴다. 테스트는 「spec 검토 결과」의 COMPARISON 테스트 목록과 `tests/fixtures/project_analysis/*comparison_exchange/` 를 지우거나 CONCEPT_SUMMARY 만 남긴다
- 검증: `uv run pytest tests/unit/application/project_analysis tests/unit/infrastructure/agent/project_analysis tests/unit/infrastructure/server tests/unit/presentation -m "not eval and not integration and not e2e" && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`, `grep -rn "COMPARISON\|ComparisonOutput" src tests` 가 0 건
- 되돌리기: 이 커밋 revert

### 5. 할 일 담당·기한 구조화

- 선행: 서버 2-5 가 지식 조회 응답의 담당·기한 모양을 `openapi3-server.yml` 로 낸 뒤. 없으면 이 단계는 6단계 뒤로 미룬다
- 바꾸는 것: `TaskStatus` 를 `domain/value_objects/task.py` 로 옮긴다. `application/dto/assignee.py` 에 담당 참조 값을 둔다. `ApprovedItem` 의 `assignee`·`due` 를 문자열에서 구조화 값과 날짜로 바꾸고, CONCEPT_SUMMARY 입력 wire(`presentation/schemas/project_input.py`), 서버 응답 리더(`server/schemas/project_knowledge.py`), 채팅 지식 도구·렌더(`tools/project_knowledge.py`·`rendering/project.py`·`project_knowledge.py`)를 함께 고친다. 값 검사(`input.py` 의 "할 일에만 담당·기한")는 유지한다
- 검증: `uv run pytest tests/unit/application/project_analysis tests/unit/infrastructure/server tests/unit/infrastructure/tools tests/unit/infrastructure/rendering -m "not eval and not integration and not e2e" && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 이 커밋 revert
- 구현 때 정한 것(사용자 지시 "이 이슈에서 처리"): docs 정본이 아직 옛 모양이라 서버 코드 `34b3ab87` 과 서버 계약 미러(docs `docs/app-563/post-meeting-flow` @ `cc9e2e3`)를 기준으로 한다. 지식 조회의 담당은 `type` 만 필수인 한 객체(USER·GUEST 는 id·name, SPEAKER_LABEL 은 noteId·label)이고 `assigneeText`·`dueText` 는 없어졌다. CONCEPT_SUMMARY 입력은 AI spec 제안(oneOf)대로 받고 빠진 키를 null 로 읽는다. 할 일이 아닌 항목의 담당·기한은 값이 거절한다. 모델에게는 id 없이 이름·라벨만 보인다. 색인은 담당을 종류·참조 id·이름 세 칸과 날짜 기한으로 둔다(`0016` 을 고친다, 미적용). action-context 리더는 이미 지웠다

### 6. 담당·기한 판정

- 바꾸는 것: `RelationResult.assignments` 와 값, `MeetingGenerator` 의 담당·기한 생성, `meeting_assignments.py`(할 일 명제의 인용 발화 앞뒤 창 선택, spec 「규칙을 어긴 판정」 첫 줄의 선별), `assignment_output.py` 와 `meeting.py` 파싱, `rendering/meeting.py` 의 창 렌더, 정책 `assignments` 호출·발화 창 크기, `prompts.yml` 의 `meeting/assignments`, `meeting_generation.py` 가 관계 호출 뒤 차례로 부르고 실패하면 영역 실패, `server/schemas/meeting_results.py` 의 `assignments`. 새 출력을 `test_output_schemas.py` 가드에 넣는다
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/infrastructure/agent tests/unit/infrastructure/server -m "not eval and not integration and not e2e" && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter` — 모든 할 일 명제에 상태가 있음, 할 일 아닌 명제는 없음, 요청 밖 참조·확정 값과 함께 온 후보는 미정으로, 말한 사람은 화자 참조
- 되돌리기: 이 커밋 revert

### 7. 프로젝트 지식 색인과 따라잡기

- 바꾸는 것: `0016` 마이그레이션과 행, `ProjectKnowledgeIndex` port 와 `PgProjectKnowledgeIndex`(판 읽기, 판 단위 교체, 표면형·의미 축 측정), `project_candidates.py` 의 따라잡기(요청 판 ≠ 색인 판이면 `ProjectKnowledge.read_items` 를 요청 판으로 끝까지 읽고 사라진 행 삭제·바뀐 행만 임베딩, 프로젝트 단위 잠금)와 후보 검색(`live/retrieval.py` 와 같은 순위 합). 후보 수는 정책 값이다. 아직 생성기에 잇지 않는다
- 검증: `uv run pytest tests/unit/application -k "project_candidates" -m "not eval and not integration and not e2e" && TEST_POSTGRES_PORT=<로컬 포트> uv run pytest tests/integration/test_project_knowledge_index.py -m "integration and not eval"` — 판이 같으면 서버를 읽지 않음, 사라진 항목 삭제, 바뀐 revision 만 임베딩. 통합 테스트는 공유 DB 라 `-n` 없이 돈다
- 되돌리기: 이 커밋 revert 와 `alembic downgrade -1`. 파생 표만 지워진다

### 8. 프로젝트 대비 판정과 끝낼 표시·할 일 상태

- 바꾸는 것: `ProjectRelationKind` 정의에 끝낼 표시(대체·보강)·할 일 상태(완료·취소) 규칙, `RelationResult.project_relations`·`task_changes` 와 값, `MeetingGenerator` 의 프로젝트 대비 생성, `meeting_project_relations.py`(도착이 요청 판의 현재 노드·할 일인지·종류 정의 대조 선별, 끝낼 표시·상태를 코드가 붙임), `project_relation_output.py` 와 `meeting.py`, 후보 렌더, 정책 `project_relations` 호출·확장 깊이, `prompts.yml` 의 `meeting/project-relations`. `meeting_generation.py` 가 담당·기한 뒤 따라잡기 → 후보 → Graph Retriever 확장 → 호출을 차례로 부르고, 지식 조회 409·따라잡기·호출 실패는 영역 실패다. `build_meeting_analysis` 에 `HttpProjectKnowledge`·`GraphRetriever(HttpKnowledgeGraph)`·색인을 조립하고 작업의 `KnowledgeReader` 를 쓴다. `server/schemas/meeting_results.py` 에 `projectRelations`(`endsTarget`)·`taskChanges`(`status`)
- 구현 때 정한 것
  - 5단계가 서버 계약을 기다려 밀려서 `TaskStatus` 의 domain 이관(`domain/value_objects/task.py`)을 이 단계에서 한다. 관계 종류 정의가 할 일 상태를 참조해야 해서다
  - 후보 자체의 내용·할 일 상태·담당·기한·근거는 Graph Retriever 가 돌려주지 않는다(관계가 닿은 항목만 온다). 그래서 7단계 색인 표에 그 열을 더하고(`0016` 을 고친다, 아직 어디에도 적용되지 않았다) port 에 `load_items` 를 둔다. 따라잡기는 현재 항목만 싣는다
  - `approvedEvidence` 는 모델이 고르지 않고 도착 항목의 근거를 코드가 옮긴다. 모델은 근거 본문을 보지 않는다
  - 완료·취소 관계의 상태 변경 제안: 모델이 같은 출발·도착의 담당·기한 변경을 냈으면 거기에 상태를 싣고, 없으면 관계의 이유·근거로 새로 만든다. 같은 출발·도착에 완료와 취소가 함께 오면 뒤의 관계를 버린다
  - 빈 `conditions` 는 없음으로 바꾼다(서버 `CONDITIONS_BLANK` 400). 할 일 변경의 요청 밖 담당은 그 필드만 미변경으로 둔다
  - 작업 값(`MeetingAnalysisJob`)에 `reader` 를 둔다. 보관·입력 버전에는 넣지 않는다. `MeetingGeneration` 의 `projects` 는 선택 인자이고 운영 조립(`build_project_candidates`)만 넣는다
  - 영역 생성의 예상 밖 예외(지식 조회 실패 포함)를 로그 한 줄로 남긴다. 전에는 `GENERATION_FAILED` 로만 끝나 원인이 안 보였다
- 코드 스멜 정리(사용자 지시 "전부 고쳐줘", 8단계 커밋 뒤 한 커밋)
  - 색인 버전 기록: 교체 트랜잭션(잠금 안)에서 `replacing_version` 을 적고 승인 버전을 비운다. 임베딩을 다 채운 뒤 `replacing_version` 이 그대로일 때만 승인 버전을 기록한다. 사이에 다른 교체가 끼면 앞 교체의 기록은 아무것도 안 한다 (`0016` 의 `project_knowledge_versions` 에 열 추가)
  - 후보 문턱: 표면형(`trigram_threshold`, 실시간 전사 검색과 같은 이름)과 의미(`semantic_threshold`) 중 하나라도 넘은 항목만 순위에 올린다. 값은 한계선이고 충돌 골든 셋으로 조인다. 후보 정책은 `meeting_analysis.project_candidates` 한 묶음으로 둔다
  - 서버 동기화(`catch_up`)를 `ProjectIndexSync` 로 떼고, 순위 합은 `ProjectCandidates` 안 비공개로 둔다
  - `MeetingGeneration` 은 port `ProjectRelationTargets` 에 기대고 필수로 받는다. 테스트는 도착 항목 없는 대역을 넣어 성공 경로를 늘 지난다. RELATIONS 의 세 호출 초안은 튜플 대신 값 하나로 묶고, 호출·선별은 `meeting_relations_generation.py` 로 옮긴다
  - 선별: 가변 리스트를 넘기지 않고 판정마다 (값, 사유) 를 돌려준다. 관계·할 일 변경이 같은 방식(규칙 위반은 사유, 해석 실패만 예외)으로 판정한다. 라벨·번호표는 선별 한 번에 한 번 만든다. `ProjectRelationKind.task_status` 로 정의 사슬을 줄인다
  - `MeetingProjectRelation` 은 `InitVar` 대신 `target_kind` 필드를 두어 `replace()` 가 동작하게 한다. wire 변환이 그 필드를 뺀다
  - 보관 본문 → wire 변환을 `meeting_result_archive.py` 로 옮기고(프로젝트 쪽 `project_result_archive.py` 와 같은 자리), 새 목록은 snake·camel 섞인 dict 대신 camelCase 로 명시해 옮긴다
  - 발화·화자·참여자 렌더를 `rendering/meeting_transcript.py` 한 곳에 둔다. 모양이 같은 곳만 쓴다(`meeting.py` 발화는 `sequence` 를 더 싣고, 요약 발화는 번호가 없어 그대로 둔다)
  - 보관 본문의 빈 목록 키 삭제는 유지한다. `test_기존_두_영역의_보관_본문은_바이트_단위로_같습니다` 가 요약 영역 이전 digest 를 고정하기 때문이다. 키 목록만 이름 붙인 상수로 둔다
  - 색인의 `assignee`·`due` 텍스트 열은 5단계(서버 2-5 계약) 때 모양을 정한다. 지금 바꿀 근거가 없다
- action-context 조회 제거(사용자 지시 "코드에서도 지워"): 서버 `ae01b7f0` 이 내부 조회를 지워, AI 의 소비 코드·테스트·교환 fixture 를 지운다. 조립에서 부르는 곳은 없었다
- 승인 버전 충돌(서버와 B안 합의, 사용자 지시 "이 이슈에서 처리"): 색인 버전이 요청 approvalVersion 과 같으면 목록을 읽지 않는다. 다르면 목록 첫 페이지를 버전 없이 읽고 응답 버전으로 이어 읽기·관계 확장을 고정한다. 모으는 도중 CONFLICT 면 `project_candidates.max_recollections`(초기 2)까지 현재 버전으로 다시 모으고, 넘으면 RELATIONS 실패다. 도착은 요청보다 새 버전의 것일 수 있고 서버는 대조하지 않는다. 계약 변경 없음
- 사전 안건을 관계 입력에 싣는다(사용자 지시 "이 이슈에서 처리"): spec 「① 관계 = 회의 입력 전체와 사전 안건」인데 1단계는 입력 값에만 넣었다. 번호 없이 본문만 싣고, 없으면 키를 두지 않아 기존 입력 바이트가 그대로다. 관계 프롬프트에 맥락으로만 읽으라는 문장을 더한다. Langfuse 운영 프롬프트는 PRO-34 마감 때 같이 올린다
- 색인 측정은 질의 수와 무관하게 한 SQL 로 잰다(rules-lint·`persistence.md` 「한 작업 단위의 질의 수는 상수」): 질의 문장·임베딩을 `unnest ... WITH ORDINALITY` 로 펼쳐 그 프로젝트 항목과 한 번에 곱한다. 전에는 이번 회의 명제 수만큼 질의를 보냈다
- 교차 리뷰 회차 1 수용([review.md](review.md)): 색인은 이미 더 새 승인 버전이 행을 바꿨으면 늦게 온 옛 교체를 받지 않는다(`replacing_version` 이 같거나 작을 때만 표시). 후보를 다 읽은 뒤 색인 버전이 모은 버전과 다르면 CONFLICT 와 같게 다시 모은다 — 후보가 비어 서버를 안 읽는 경로도 교체 중인 색인을 잰 결과를 쓰지 않는다. 임베딩 제공자가 짧게 답하면 받은 만큼 적고 실패해 RELATIONS 가 실패한다
- 리뷰 뒤 코드 스멜 정리(사용자 지시 "코드 펼쳐서 필요한거 전부 고쳐줘"): 색인 행 ↔ 승인 항목 변환을 `search/rows/project_knowledge_item.py` 로 옮긴다(색인 파일이 250줄을 넘었다). 임베딩 벡터 수가 본문 수와 다르면 어느 벡터가 어느 본문 것인지 모르므로 하나도 적지 않고 실패한다(위 줄의 「받은 만큼 적고」를 대체, `measure_axes` 와 같은 규칙). 서버 지식 조회의 담당은 손으로 필드를 확인하던 한 모델 대신 입력 스키마와 같은 `type` 판별 합집합으로 받는다. 다시 모으기 설명에 「다른 분석이 색인을 옮김」을 더한다
- 규칙 감사(사용자 지시 "코드를 전부 펼쳐서 룰에 맞는지 검증", `2ad48e56...b4b49346` 의 src 를 `harness/current/rules/` 로 대조)
  - 고친 것: 30줄 넘는 새 함수 쪼개기(`screen_assignments`, 프로젝트 대비 렌더), 가져가는 곳 없는 공개 이름 정리와 빠진 공개 이름 더하기, 판정 메서드 `is_ending`·순수 계산 `ranks_of`·목적어 있는 비공개 메서드 이름, 보조 전사 색인의 `asyncio.gather` 를 anyio task group 으로(묶인 예외를 푸는 규칙은 `services/task_groups.py` 하나로 live_dispatch 와 같이 쓴다), 생성자가 구현 클래스 대신 port 를 받게(`TranscriptIndexer`, 색인 따라잡기 port), 색인 I/O 계측과 후보 판정(문턱·상한·다시 모으기) 보고·observer, 회의 결과의 도착 참조 wire 중복 제거, 영역 실패 로그의 `error_type`, 할 일 담당 발화 창을 필수 값으로(운영이 넘기지 않는 `None` 분기 삭제), 판정 함수에 불변 스냅숏만 넘기기, 이미 30줄을 넘던 렌더·조립 함수와 클래스가 여럿인 새 파일에 사유 한 줄
  - 안 고친 것: application 서비스의 로그(`writing-code.md` 기준선은 회의 뒤 분석 lane 이 아직 옮기지 않은 것으로 본다), 모델 출력 스키마 클래스 이름의 `_`(클래스 이름이 모델에게 가는 `$defs` 이름이고 `meeting_output.py` 와 같은 관례다), `project_relation_output.py` 의 `$ref` 옆 설명 금지 문장(어기면 모델 호출이 400 인 함정 경고다), `MeetingProjectRelation` 의 파생 필드(생성 당시 정의로 고정하는 것이 목적이고 클래스 docstring 에 적혀 있다), `application/services/` 폴더 재배치(「안 하는 것」)
- 검증: `uv run pytest tests/unit/domain tests/unit/application/meeting_analysis tests/unit/infrastructure/agent tests/unit/infrastructure/server -m "not eval and not integration and not e2e" && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter` — 대체·보강에 끝낼 표시, 완료·취소에 상태 변경 제안이 반드시 있음, 사전 안건 참조가 결과에 없음, 지식 조회 실패 시 RELATIONS·SUMMARY 실패
- 되돌리기: 이 커밋 revert

### 9. 계약 정본과 구현 대조

- 바꾸는 것: 코드 변경 없음. docs `contracts/specs/openapi3-ai.yml` 을 구현과 같게 고친 ref 를 준비한다. 이 하네스는 `projects/` 밖을 쓰지 못하므로(`docs-commit.sh` exit 6) 사람이 docs PRO 브랜치에 올리거나 `/moa:finalize` 의 계약 반영으로 올린다
- 구현 때 정한 것(사용자 지시 "9~10 실행")
  - 하네스 레지스트리가 `openapi3-ai.yml` 을 heymoa-ai 의 `contractMirrors` 로 두어 docs 이슈 브랜치(`docs/app-569/post-meeting-judgment`)에 직접 올린다. 위 줄의 exit 6 은 그 예외가 생기기 전 판단이다. PRO docs 브랜치로의 반영은 마감 때 spec 과 함께 간다
  - 정본은 제안(`docs/openapi.yaml`)이 아니라 구현을 따른다. 제안과 달라진 곳: 날짜는 `CalendarDate` 별칭 없이 인라인 `format: date`, 담당 합집합은 판별자 없는 anyOf(`MeetingAssigneeBody`), 결과 참조는 원장·검토 참조 둘 다, `kind` 는 대문자 식별자 pattern, 프로젝트 항목의 `assignee`·`due` 는 빠진 키가 null 인 선택 필드, 참여자 이름·안건 내용에 minLength 없음
  - `test_contract.py` 의 `ALIASES` 에 새 계약 이름 14개를 더한다. 회의 결과의 도착 참조는 프로젝트 결과와 같은 `ApprovedReferenceBody` 를 써서, 입력 스키마 `_ApprovedReferenceBody` 와 이름이 겹쳐 대조가 엇갈리던 것도 없앤다
- 검증: `DOCS_CONTRACT_REF=<갱신된 ref> uv run pytest tests/unit/presentation/test_contract.py -m "not eval"`
- 되돌리기: docs 쪽 커밋 revert

### 10. 담당·기한과 충돌 골든 셋

- 바꾸는 것: `tests/evaluation/meeting_analysis/` 에 담당·기한 사례와 충돌 사례, 각 eval 모듈. 전사는 3단계에서 옮긴 것을 쓴다. 첫 측정값(틀린 확정 담당 비율, 충돌·대체 정밀도·재현율)을 모듈에 기준선으로 남기고, 발화 창·후보 수·확장 깊이를 이 결과로 정책 파일에 조인다
- 검증: `LANGFUSE_PUBLIC_KEY= LANGFUSE_SECRET_KEY= uv run pytest tests/evaluation/meeting_analysis -m eval` — 과금되므로 손으로 한 번 돌린다. Langfuse 키가 있으면 운영 프롬프트로 돌아 브랜치 프롬프트를 못 잰다
- 되돌리기: 이 커밋 revert. 정책 값만 이전으로 돌아간다
- 구현 때 정한 것(사용자 지시 "9~10 실행")
  - 입력은 옮겨 온 전사가 아니라 같은 합성 회의의 smoke fixture(실시간 lane 이 만든 명제·인용)다. 담당·기한과 프로젝트 대비는 명제와 인용이 있어야 돈다. 담당이 불분명한 할 일과 말하지 않은 참여자는 smoke 에 없어 합성 회의 하나(`cases/onboarding-weak-ownership.json`)를 더한다
  - 분석 기준 날짜는 2026-09-07(월)로 고정해 요일 표현을 날짜로 채점한다. 전사가 날짜를 정하지 않은 할 일은 기한을 채점하지 않는다
  - 프로젝트 대비는 후보 검색을 건너뛰고 판정만 잰다(모든 명제에 프로젝트 항목 전부를 후보로). 판정이 갈릴 수 있는 쌍은 `required: false` 로 재현율에서 빼고 오답으로도 치지 않는다. 후보 검색은 pgvector·진짜 임베딩으로 따로 잰다(`test_project_candidates.py`, 무관 항목 12개를 섞는다)
  - 첫 측정(2026-09-12, Langfuse 키 비움): 틀린 확정 담당 0/19, 미정 유지 2/2, 기한 일치 18/18, 재실행 일치 21/21, 충돌·대체 정밀도 13/13·재현율 9/9. 문턱은 이 값 그대로다. 발화 창 3 에서 틀린 것이 없어 창을 조일 근거가 없고 그대로 둔다 — 골든 셋이 작아 포화된 것이지 한계선이 맞다는 증거는 아니다
  - 후보 검색 첫 측정(같은 날, 진짜 임베딩 + pgvector, 프로젝트마다 무관 항목 12개): 기대 쌍 20/20 이 후보에 들었다. 명제당 후보는 1~5개라 후보 상한 5 에 걸린 명제가 있다. 후보 수·문턱·확장 깊이도 틀린 것이 없어 그대로 둔다

## 마지막 관문

10단계 뒤, APP → PRO squash 전에 한 번 통째로 돈다.

1. `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` — `DOCS_CONTRACT_REF` 는 9단계에서 갱신된 ref
2. `TEST_POSTGRES_PORT=<로컬 포트> uv run pytest -m "integration and not eval"` — 7단계 색인과 3단계 삭제 뒤 남은 저장소 검사
3. 피어 리뷰는 `code-review` skill 의 프로토콜을 따른다

APP → PRO 는 PR 이 없어 이 관문이 병합 전 유일한 확인이다. 세 서비스를 함께 띄운 왕복(서버 2-5·2-7 뒤)은 PRO-34 마감의 통합 확인에서 본다.

## 안 하는 것

- 구형 lane 이 쓰던 AI DB 표를 지우는 마이그레이션 — 데이터를 지우는 되돌릴 수 없는 일이라 spec 에 없다
- 커뮤니티, 실시간 입력의 사전 안건, 확정 뒤 재점검 — spec 「범위 밖」
- 새 프롬프트의 Langfuse 등록과 구형·비교 프롬프트 정리 — PRO-34 마감
- `infrastructure/agent/analysis/`·`application/interfaces/` 폴더 재배치 — 직속 파일이 여덟을 넘지만 이 이슈의 일이 아니다
- `application/services/` 폴더 재배치(직속 28개, `meeting_` 접두사 9개) — 이 이슈 전에 이미 24개였고, 옮기면 회의 분석 lane 전체의 import 가 바뀌어 따로 한다
- `application/dto/meeting_analysis/` 폴더 재배치(직속 10개) — 이 이슈 전에 이미 여덟을 넘었고 같은 이유로 따로 한다
- APP-569 Linear 본문의 옛 줄 정리 — 설계 확정 댓글이 spec 을 가리킨다
