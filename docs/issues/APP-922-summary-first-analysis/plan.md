# APP-922 구현 순서 — 요약 먼저 · 서버 관계 원장 · 화자 분리 뒤 담당 · 계약 정리

- 이슈: [APP-922](https://linear.app/minswon/issue/APP-922)
- spec: docs `docs/app-922/summary-first-analysis:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-922/spec.md` @ `38e9eb4`
- 짝 spec: docs `docs/app-921/summary-first-analysis` 최신 checkpoint(APP-921, heymoa-server)
- 프로젝트 브랜치: `pro-48/명제-관계-온톨로지-재정립` ← `dev`
- APP 브랜치: `feat/app-922/summary-first-analysis` ← `pro-48/명제-관계-온톨로지-재정립`
- 병합: APP → PRO 는 squash(`merge-worktree.sh`, 검사 넷 · 짝 검사 통과 뒤), PRO → `dev` 는 rebase. 서버 APP-921 과 같은 날 짝 검사로 맞춘 뒤 내린다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | `openapi3-ai.yml` 은 owner 가 heymoa-ai 라 이 이슈가 고친다. 계약 대조 테스트(`tests/unit/presentation/test_contract.py`)는 `DOCS_CONTRACT_REF`(기본 `origin/main`)로 docs 를 읽으므로, 계약 문장은 docs 브랜치 `docs/app-922/ai-contract` 에서 고치고 단계마다 `DOCS_CONTRACT_REF=origin/docs/app-922/ai-contract` 로 맞댄다. docs `main` 반영은 마감 때 사람이 여는 docs PR 이다(`docs-commit.sh` 는 `projects/` 밖을 막는다). 서버 쪽 `openapi3-server.yml` · `asyncapi.yml` 은 APP-921 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 다듬기 41호출/4 변경(note `0RTVKAGG0EFCE`), 프로젝트 대비 준비 117초 · 35만 쌍, 요약 60초 → 11초 추정(note `0RV1F3BQZSH5K`)은 10-06 운영 로그로 잰 것. 11초는 짧은 회의 하나 기준이라 완료 판정은 재생으로 다시 잰다(단계 14). 같은 쌍 중복 30%는 APP-823 재생 3회의 |
| 경계 | 영향받는 호출자 · 마이그레이션 · 테스트 더블을 모두 확인했나 | 코드 조사로 셌다(아래 표). heymoa-ai 마이그레이션은 0028 하나다(관계 판정 대기 표시, 단계 10) — `relation_events` 표는 남기고 쓰기만 멈춘다. 테스트 더블: `RelationEventRepository` 대역(`tests/…/test_stage.py` 계열), 서버 원장 HTTP 대역(`test_relation_ledger.py`), 콜백 수신 대역(`test_meeting_notifier.py`), 짝 검사 서버 이미지 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드는 revert. 서버 원장으로 바꾼 뒤 생긴 회의 관계는 heymoa-ai DB 에 없어 되돌리면 그 회의만 비어 보인다 — 서버 플래그를 끄고 진행 중 요청이 끝난 뒤 되돌리면 서버는 자기 원장을 읽는다(spec 실패 표). 배포 관문(진행 중 실시간 회의 0) 을 어기면 한 회의의 관계가 두 원장으로 나뉜다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 넷 다 구현 중 재생으로 닫는 것이라 막지 않는다: 다듬기 손실의 쓸모(단계 14 재생 판독), 프로젝트 대비 상한(단계 10 재생), 긴 회의 요약 병목(단계 14 영역 시간), 실시간 관계 품질은 APP-753 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/dto/meeting_analysis/result.py` | `AnalysisRegion` 셋 · 영역 결과 DTO | `ITEM_ENRICHMENT` 추가, 평가 · `contexts` · 회의 안 관계 DTO 삭제 |
| `src/heymoa/application/dto/meeting_analysis/summary.py` | 클러스터 · 단락 · 관계 키 | 안건 섹션 모양(`headline` · `decisions` · `sections`) |
| `src/heymoa/application/dto/meeting_analysis/run.py` | `restart` 가 결과를 비움 | 재시작은 저장된 영역을 남김, 보낸 `RUNNING` 표시 |
| `src/heymoa/application/services/meeting_analysis/meeting_generation_service.py` | gate · `close_summary` · 평가 · 관계 생성 | 영역 독립, 평가 · 다듬기 · gate 삭제, 이미 있는 영역 건너뜀 |
| `src/heymoa/application/services/meeting_analysis/meeting_execution_service.py` | 끝에 콜백 한 번 | 영역 저장 뒤 `RUNNING` 한 번, 끝에 `TERMINAL` |
| `src/heymoa/application/services/meeting_analysis/agenda/` (`agendas.py` · `skeleton.py` · `agenda_summary.py` · `agenda_readings.py`) | 안건 결과를 클러스터 모양으로 다시 끼움 · 관계 키 | 안건 결과를 섹션으로 그대로, `skeleton.py` 삭제 |
| `src/heymoa/application/services/meeting_analysis/relations/` (`refinement.py` · `ranking.py` · `assembly.py` · `generation.py` · `assignments.py`) | 다듬기 · 조립 · 담당 | 다듬기 · 회의 안 관계 조립 삭제, 담당은 ITEM_ENRICHMENT 생성으로 |
| `src/heymoa/application/services/meeting_analysis/evaluation.py` · `references.py` 의 평가 선별 | 평가 | 삭제 |
| `src/heymoa/application/services/meeting_analysis/meeting_readiness_service.py` | `read` 완전 · 일관 검사 | 그 분기 삭제, `schemaVersion` 으로 입력 모양 |
| `src/heymoa/application/services/project_analysis/project_candidate_service.py` | 전부 점수 · CONFLICT 재수집 | 출발 명제 좁힘, 재수집 삭제 |
| `src/heymoa/application/services/project_analysis/project_index_sync_service.py` | `replace_all` | 변경분 upsert · 삭제, 판 단조 증가 |
| `src/heymoa/application/services/project_analysis/project_generation_service.py` | 완전 · 일관 검사 | 그 분기 삭제 |
| `src/heymoa/application/services/relations/stage.py` · `candidates.py` · `live.py` | 후보 뒤에 기존 관계 읽음 | 기존 관계를 후보 앞에 읽고 이어진 쌍 제외 |
| `src/heymoa/application/services/relations/live_relation_service.py` | `RelationSkip.ENDED` | `ENDED` 삭제, 폴링 흐름 실패 상한 · 거절은 바로 버림, 끝난 회의 남은 도착 수 보고 |
| `src/heymoa/application/policies/meeting_analysis.py` · `infrastructure/policies/meeting-analysis.yml` | 다듬기 · 평가 정책 | 삭제, 프로젝트 대비 출발 명제 상한 필드 추가 |
| `src/heymoa/infrastructure/agent/analysis/meeting_graph.py` | 영역 순서 버퍼 · gate | 끝나는 대로 내보냄, ITEM_ENRICHMENT 노드 |
| `src/heymoa/infrastructure/agent/analysis/relation_refinement_graph.py` · `relation_links.py` · `relations_drafts_graph.py` 의 다듬기 몫 | 다듬기 | 삭제 |
| `src/heymoa/infrastructure/agent/analysis/meeting.py` · `outputs/` | 평가 · 다듬기 호출 · 출력 | 삭제, 프로젝트 대비 출력에 허용 조합 |
| `src/heymoa/infrastructure/policies/prompts.yml` | `meeting/relation-*` · `meeting/evaluation` | 삭제 |
| `src/heymoa/infrastructure/server/schemas/meeting_callback.py` · `meeting_results.py` · `meeting_result_archive.py` | `TERMINAL` 고정 · 옛 모양 | `RUNNING` · `schemaVersion` · 새 모양, 되풀이 칸 삭제 |
| `src/heymoa/infrastructure/server/schemas/project_callback.py` · `project_knowledge.py` | `requestId` · `noteId` · `reason` 필수 | 되풀이 칸 삭제, `reason` nullable |
| `src/heymoa/infrastructure/server/meeting_notifier.py` · `callback_rejection.py` | 종결 콜백 송신 | `RUNNING` 은 한 번 · 재시도 없음, 204 정상 · 409 경고 |
| `src/heymoa/infrastructure/server/relation_ledger.py` | 9월 시제품 계약(기존 사건 수 대조) | 새 계약: 바퀴 키, 사건별 결과 |
| `src/heymoa/infrastructure/server/project_knowledge.py` · `knowledge_graph.py` · `knowledge_request.py` | 판 고정 읽기 | 변경분 조회, 판 고정 해제 |
| `src/heymoa/infrastructure/persistence/live/relation_queue_dao.py` | `ACTIVE` · 경계 없음만 | `ACTIVE` 이고 판정 대기로 표시된 회의(부분 색인, 오래 기다린 순), 다 판정하면 표시 지움 |
| `src/heymoa/infrastructure/persistence/search/proposal_index_dao.py` · `migrations/versions/0028_relation_pending_mark.py` | — | 열린 명제를 넣는 트랜잭션이 회의를 판정 대기로 표시, 진행 중인 회의만 초기 표시 |
| `src/heymoa/application/services/live_dispatch/live_dispatch_service.py` · `idle_notes.py` | 회의마다 tick 마다 진행 상태 읽기 | 할 일 없다고 읽은 회의는 목록이 그대로면 다시 읽지 않음 |
| `src/heymoa/infrastructure/persistence/runs/meeting_archive.py` | 영역별 형 검사 | 새 영역 · 옛 평가 보관본은 실패로 읽음 |
| `src/heymoa/infrastructure/persistence/search/project_knowledge_dao.py` | `replace_all` | 키 덮어쓰기 · 삭제 · 판 단조 갱신 |
| `src/heymoa/infrastructure/container/` (`analysis_lanes.py` · `live_lanes.py`) · `config/settings.py` | 원장 스위치 · 요약 관계 스위치 · 평가 배선 | 원장은 서버 하나, 스위치 둘 삭제 |
| `src/heymoa/infrastructure/observability/meeting_analysis.py` · 관계 지표 | 평가 지표 | 삭제, 원장 거절 사유 · 뺀 사건 · 409 지표 |
| `src/heymoa/presentation/schemas/meeting_analysis.py` · `meeting_input.py` · `project_input.py` | 영역 3 상한 · `read` 판 칸 · 승인 관계 `reason` 필수 | 영역 상한, `schemaVersion`, 죽은 칸 삭제, `reason` nullable |
| `infra/compose.pair.yml` · `.env.example` · `benchmarks/settings.*` | 지운 스위치 | 해당 줄 삭제 |
| `docs/design/agent-graphs.md` · `docs/design` 통로 지도 | 옛 그래프 | 전환 뒤 모양 |

배치 결정:
- 원장 HTTP 어댑터는 지금 자리(`infrastructure/server/relation_ledger.py`)에 둔다. port 는 `application/interfaces/relations.py` 의 `RelationEventRepository` 그대로
- ITEM_ENRICHMENT 생성은 새 파일을 만들지 않고 `relations/assignments.py` 를 그대로 쓰고, 영역 노드만 `meeting_graph.py` 에 더한다
- 출발 명제 좁히기는 `ProjectCandidateService` 안의 순수 함수로 두고 상한은 정책 필드
- 판 단조 갱신은 DAO 의 SQL 한 문장(`GREATEST`)으로, 서비스에 잠금을 두지 않는다

## 순서

```mermaid
flowchart LR
    S1["1 평가 삭제"] --> S2["2 요약 ↔ 관계 분리"] --> S3["3 요약 새 모양"]
    S2 --> S4["4 다듬기 · 회의 안 관계 삭제"] --> S5["5 ITEM_ENRICHMENT"]
    S3 --> S6["6 누적 송신 · 불변"]
    S5 --> S6 --> S7["7 입력 계약 · 빈 근거"] --> S8["8 계약 문장(docs)"]
    S9["9 서버 원장"] --> S10["10 끝난 회의 · 같은 쌍"]
    S11["11 프로젝트 대비 좁히기"] --> S12["12 변경분 색인"]
    S4 --> S13["13 실패 규칙"]
    S8 --> S14["14 짝 검사 · 재생 · 문서"]
    S10 --> S14
    S12 --> S14
    S13 --> S14
```

회의 뒤 분석(1 ~ 8) · 실시간 관계(9 · 10) · 프로젝트 대비(11 · 12)는 서로 다른 파일이라 순서가 독립이다.

### 1. 평가 영역 삭제

- 바꾸는 것: 평가 서비스 · 선별 · 생성 · 그래프 노드 · 출력 · 루브릭 정책 · 프롬프트 · 지표 · 배선. 요청에 EVALUATION 이 오면 실패 사유로 닫는다. 보관본의 옛 평가는 실패로 읽는다. 벤치마크의 회의 평가 채점(`benchmarks/meeting/` 의 `outputs.py` · `subjects.py` · `checks.py` · `claims.py` · `expectations.py` 평가 몫, `benchmarks/grading/rubrics/meeting-evaluation.yaml`)도 지운다(사용자 결정)
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis tests/unit/infrastructure/observability && uv run pytest -m "benchmark and not eval" tests/unit/benchmarks/meeting && uv run mypy`
- 되돌리기: 이 커밋 revert

### 2. 요약을 관계에서 떼기

- 바꾸는 것: gate 노드 · `close_summary` · `require_relations` · `summary_follows_relations` · `MEETING_SUMMARY_RELATIONS_ENABLED` · `AgendaRoute.with_relations` 삭제. 요약 그래프가 관계를 받지 않음
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis tests/unit/infrastructure/container`
- 되돌리기: revert

### 3. 요약 새 모양

- 바꾸는 것: summary DTO 를 섹션 모양으로, `agendas.py` 의 클러스터 끼워 맞춤 · `skeleton.py` · 관계 키 삭제, `build_summary` 가 안건 결과를 그대로 싣고 섹션의 `agenda` 는 그 구간의 AGENDA 명제. wire 요약 본문 교체
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_summary_result.py tests/unit/application/meeting_analysis/test_meeting_agendas.py tests/unit/infrastructure/agent/meeting_analysis/test_agenda_graph.py`
- 되돌리기: revert

### 4. 다듬기와 회의 안 관계 조립 삭제

- 바꾸는 것: 다듬기 그래프 · 서비스 · DTO · 프롬프트 · 정책, `relations_drafts_graph` 의 다듬기 분기, `assembly.py` 의 회의 안 관계 몫, RELATIONS 결과의 `relations` · `contexts`. RELATIONS 는 프로젝트 대비만
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/infrastructure/agent/meeting_analysis && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: revert

### 5. ITEM_ENRICHMENT 영역

- 바꾸는 것: 영역 enum, 그래프 노드(담당 매핑만), 생성 서비스, wire 원소 `{ proposal, assignee, due, citations }`(후보 목록 없음), 보관 · 해석, 요청 영역 상한, 지표. RELATIONS 에서 `assignments` 삭제
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_assignment_screening.py tests/unit/infrastructure/persistence/test_meeting_archive.py tests/unit/application/meeting_analysis/test_generation.py`
- 되돌리기: revert

### 6. 누적 송신과 불변 보장

- 바꾸는 것: 영역 순서 버퍼를 걷고 끝나는 대로 내보냄. 실행 서비스가 영역 저장 뒤 정해진 영역 전부를 `RUNNING` 으로 한 번 보냄(재시도 없음), 끝에 `TERMINAL`. `restart` 가 저장된 영역을 남기고 생성은 이미 있는 영역을 건너뜀. 콜백 봉투 `status` · `schemaVersion` 2, 되풀이 칸 삭제. 204 정상 · 409 경고 · 지표
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_execution_ownership.py tests/unit/application/meeting_analysis/test_run.py tests/unit/infrastructure/server/test_meeting_notifier.py` · 통합 `TEST_POSTGRES_PORT=<포트> uv run pytest tests/integration/test_meeting_execution.py tests/integration/test_meeting_queued_execution.py tests/integration/test_meeting_analysis_runs.py`
- 되돌리기: revert

### 7. 입력 계약 정리와 빈 근거

- 바꾸는 것: 요청 `schemaVersion` 으로 입력 모양 고름, `read` 죽은 칸 다섯과 readiness 분기 삭제, 프로젝트 입력 `complete` · `consistent` 와 생성 분기 삭제, 프로젝트 콜백 `requestId` · `noteId` 삭제, 지식 조회 · 프로젝트 입력의 승인 관계 `reason` nullable · `evidence` 빈 목록. 채팅 탐색 · 프로젝트 분석 렌더는 근거가 비면 그 칸을 생략
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_readiness.py tests/unit/presentation tests/unit/infrastructure/server` · 계약 대조 `DOCS_CONTRACT_REF=origin/docs/app-922/ai-contract uv run pytest tests/unit/presentation/test_contract.py`
- 되돌리기: revert

### 8. 계약 문장

- 바꾸는 것: docs 브랜치 `docs/app-922/ai-contract`(base docs `origin/main`)의 `contracts/specs/openapi3-ai.yml` 을 spec §8 표대로 고친다. 단계 1 ~ 7 의 wire 와 같은 모양
- 검증: `DOCS_CONTRACT_REF=origin/docs/app-922/ai-contract uv run pytest tests/unit/presentation/test_contract.py`
- 되돌리기: docs 브랜치 커밋 revert. 이 레포 커밋은 없음

### 9. 서버 관계 원장

- 바꾸는 것: `HttpRelationLedger` 를 새 계약으로(바퀴 하나 = 요청 하나, 바퀴 키, 사건별 결과 — 거절 사유 지표, 기존 사건 수 대조 삭제). 보내는 사건은 다섯 종류만. 조립에서 원장은 서버 하나, `runtime.relation_ledger` 스위치 삭제, heymoa-ai DB 원장 쓰기 경로 제거(표 · 읽기 DAO 는 남김). 원장에 먼저 쓰고 `save_judged` 를 나중에 하는 순서 유지
- 검증: `uv run pytest tests/unit/infrastructure/server/test_relation_ledger.py tests/unit/application/relations` · 통합 `tests/integration/test_relation_flow_ledger.py`
- 되돌리기: revert(배포 전이면 데이터 영향 없음)

### 10. 끝난 회의 판정과 같은 쌍 하나

- 바꾸는 것:
  - `find_unjudged_notes` 에서 종료 경계 조건을 뺀다. **`lane_status == ACTIVE` 는 남긴다** — 끝난 회의도 lane 은 `ACTIVE` 로 남고, 멈춘 lane(`STOPPED_NOT_FOUND`·`BLOCKED_*`)은 스냅숏을 못 읽어 tick 마다 실패만 되풀이하기 때문이다
  - `RelationSkip.ENDED` 는 지운다. 질의가 고른 회의와 신호로 온 회의 모두 판정할 것이 있다
  - 폴링이 회의마다 색인 전체를 판정 기록과 맞대지 않게 진행 행에 판정 대기 표시를 둔다(마이그레이션 0028: `relation_mark` · `relation_drained_mark` · `relation_marked_at`, 부분 색인 `ix_live_context_progress_relation_pending`). 색인에 열린 명제를 넣는 트랜잭션이 번호를 올리고, 폴링은 표시된 회의를 오래 기다린 순으로 집어 남은 것이 없으면 읽은 번호까지 지운다. 시각 대신 번호를 쓰는 것은 지우는 사이 다시 표시된 것을 잃지 않으려는 것이다
  - **배포 때 지난 회의를 소급 판정하지 않는다**(사용자 결정) — 0028 은 경계가 없는 회의만 표시한다
  - 실패한 회의는 `relation_poll_seconds` 부터 두 배씩 `relation_backoff_max_seconds` 까지 물러나며 다시 돈다. 일시 장애(5xx · 시간 초과 · 연결 · 401/408/429 · 읽지 못한 응답)로는 버리지 않는다. 원장 거절(400 · 404 `NOTE_NOT_FOUND` · 원장이 받지 않는 사건 종류 · 정책에 없는 관계, `RelationLedgerRejectedError`)과 첫 실패부터 `relation_retry_window_seconds`(6 시간)가 지난 경우만 남은 도착을 판정받은 것으로 적고 표시를 지운다. 끝난 회의마다 남은 도착 수를 지표로 그린다
  - 서버가 끝을 알리지 않은 채 전사가 `idle_lane_stop_seconds`(24 시간) 넘게 멈춘 회의는 lane 을 `STOPPED_IDLE` 로 내리고, 목록이 새 전사나 끝을 실으면 되살린다. 0028 에 `created_at` 과 lane 제약의 새 상태를 더한다
  - `stage.py` 에서 열린 관계를 후보 질의 앞에서 읽어 `compose_candidates` 가 이어진 명제(방향 무관)를 빼고, 같은 바퀴의 앞 도착이 가리킨 반대 방향 답은 반영 때 `ALREADY_LINKED` 로 버린다
  - 폴링 최적화: live dispatch 가 할 일 없다고 읽은 회의는 목록의 전사 번호 · 종료 여부가 그대로이고 대기 칸이 다시 들 시각 전이면 진행 상태를 다시 읽지 않는다(`IdleNotes`)
- 검증: `uv run pytest tests/unit/application/relations tests/unit/application/live/dispatch` · 통합(직렬) `tests/integration/test_live_context_persistence.py tests/integration/test_migrations.py tests/integration/test_context_index.py tests/integration/test_live_context_dispatch.py`
- 되돌리기: revert. 0028 은 downgrade 가 있다

### 11. 프로젝트 대비 좁히기

- 바꾸는 것: 출발 명제를 주요 종류로 거르고 점수 상위만(정책 필드 `max_source_proposals` 류, 값은 재생으로), 출력 구조에 허용 종류 조합, 버린 초안 사유별 수, CONFLICT 재수집 루프 삭제, 관계 확장 판 고정 해제
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_project_candidates.py tests/unit/application/meeting_analysis/test_project_relation_screening.py tests/unit/infrastructure/agent/test_output_schemas.py` · 새 출력 스키마 smoke(운영 게이트웨이)
- 되돌리기: revert

### 12. 승인 지식 변경분 따라잡기

- 바꾸는 것: 서버 `knowledge/changes?since=N` 클라이언트, `catch_up` 이 바뀐 항목만 upsert · 임베딩 · 끝난 항목 삭제, DAO 가 항목 · 판 키 덮어쓰기와 판 단조 갱신
- 검증: 통합 `TEST_POSTGRES_PORT=<포트> uv run pytest tests/integration/test_project_knowledge_index.py` · `uv run pytest tests/unit/infrastructure/server`
- 되돌리기: revert

### 13. 실패 규칙 정리

- 바꾸는 것: 다듬기 · 평가가 빠진 뒤 남는 실패 자리는 어댑터 재시도(`agent/analysis/meeting.py` `_invoke`), 영역 시도(`_attempt`), 안건 단위 시도(`agenda_graph.py` `_attempt`) 셋이다. 어댑터 재시도 총시간이 영역 · 안건 시간 상한 안에 들도록 정책 검증(`meeting_analysis.py` 의 시간 불변식) 한 곳으로 묶고, 겹쳐서 재시도가 돌지 않던 조합을 그 검증이 막게 한다. 새 실패 틀은 만들지 않는다
- 검증: `uv run pytest tests/unit/infrastructure/policies tests/unit/application/meeting_analysis/test_generation.py`
- 되돌리기: revert

### 14. 짝 검사 · 재생 · 문서

- 바꾸는 것: 짝 검사(`tests/e2e/pair/test_meeting_analysis_lane.py`)를 새 흐름으로 — 요청 A 화자 없음 · `RUNNING` 선저장 · RELATIONS 프로젝트 대비만 · 요청 B · 원장 덧붙이기 · 재전송 멱등 · 명제 다듬은 뒤 관계 유지 · `reason` null 지식 관계. 같은 회의 재생으로 요약 도달 시점 · 전체 시간 · 영역 시간 · 같은 쌍 중복 · 다듬기 손실을 잰다. `docs/design` 갱신
- 검증: `uv run pytest -m "pair and not eval"`(APP-921 서버 이미지 `heymoa-app:local` 필요), 재생 결과를 이슈 폴더에 남김
- 되돌리기: 테스트 · 문서만이라 revert

## 마지막 관문

단계 14 뒤, PR 을 올리기 전에 한 번 통째로 돈다.

```
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
DOCS_CONTRACT_REF=origin/docs/app-922/ai-contract uv run pytest tests/unit/presentation/test_contract.py
uv run pytest -m "pair and not eval"
```

짝 검사는 APP-921 서버 이미지와 함께 돌아야 판정이다. 서버 이미지가 없으면 실패로 둔다(건너뛰지 않는다). 배포는 서버 먼저 → 진행 중 실시간 회의 0 확인 → 이 PR → 플래그(spec 배포 검증 절차).

## 안 하는 것

- 재확인 표시 관계의 재판정 연결(`RelationRejudgeService`) — spec 범위 밖
- 실시간 관계에 근거 · 이유 붙이기 — 검토 화면에서 필요가 확인되면 APP-753 과 함께
- 원장 이관 스크립트 — 배포 관문으로 대신(spec §4)
- heymoa-ai DB `relation_events` 표 삭제 — 되돌리기 여지로 남기고 따로
- 안건 요약 프롬프트 다듬기 · 회의 간 연결(APP-827)
