# 회의록 항목 색인 축 — 승인 사건 따라잡기 · 검색 경로 — 구현 순서

- 이슈: [APP-1462](https://linear.app/minswon/issue/APP-1462)
- spec: docs `origin/main:projects/PRO-68-에이전트-검색과-할-일-데스크톱-CLI/spec/APP-1462/spec.md` @ `feea3b2`
- 프로젝트 브랜치: `pro-68/에이전트-검색과-할-일-데스크톱-CLI` ← `dev`
- APP 브랜치: `feat/app-1462/meeting-record-index` ← `pro-68/에이전트-검색과-할-일-데스크톱-CLI` @ `c5d7edf9`
- 병합: APP → PRO 는 squash, PRO → `dev` 는 PRO-68 의 APP 이 다 들어온 뒤 rebase. **ai 배포가 server `pro-68` → `dev` 보다 먼저다**(spec 5절)
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | `openapi3-ai.yml`(origin/main)에 새 경로가 없다. `test_contract.py` 는 계약→구현 방향만 보므로 미러 전에도 깨지지 않는다(APP-1367 과 같다). `test_server_contract.py` 의 `CALLED_PATHS` 에는 `knowledge/changes` 도 없다 — 같은 선에서 `meeting-records/changes` 도 넣지 않는다. 그래서 spec 5절의 「`DOCS_CONTRACT_REF` 를 미러 브랜치로」는 필요 없다. 응답 스키마 이름은 spec 제안(`docs/openapi.yaml`)과 같게 지어 `ALIASES` 를 늘리지 않는다 |
| 계약 | server 쪽 모양 | 변경분 응답은 server `MeetingRecordChangesResponse`(`pro-68 @ 18ef8f9d`) — `{approvalVersion, items[{itemId, revision, noteId, approvalVersion, kind, content, assignee?, due?, evidence[]}], hasMore, nextCursor}`. 사건 페이로드는 `ApproveMeetingReviewHandler` 와 채우기 마이그레이션이 같은 키(`projectId, workspaceId, noteId, approvalVersion, approvedBy, approvedAt`)를 쓴다 |
| 실측 | 근거 숫자 | 회의록 전용 항목 수는 재지 않았다(운영 DB 는 허락 없이 읽지 않는다). 프로젝트 반영 기본값이 꺼짐(APP-1269)이라 승인한 결정·할 일 대부분이 회의록 전용이다 — 회의마다 10~30, 프로젝트마다 수백~천 단위로 본다. 아래 볼륨 표가 이 추정을 쓴다 |
| 경계 | 호출자·테스트 더블 | `queue_consumer(settings, registry)` 를 부르는 곳은 `container/__init__.py` 하나다. `get_knowledge` 를 부르는 곳은 `project_knowledge.py`·`knowledge_graph.py` 둘이다. `InternalSearchService(` 생성은 `container/__init__.py` 와 테스트 둘(`test_internal_search_service.py`, `test_internal_search.py`)이다. `_NOTE_RECORDS` 에 넣으면 sweep 도 함께 돈다 |
| 되돌리기 | 복구 비용 | 표를 더하기만 한다. 색인은 server 원본에서 `since=0` 으로 다시 만든다. 사건 처리기를 빼면 그 사건은 다시 WARN 후 지워진다(지금 상태) |
| 사람에게 물은 것 | spec 의 열린 질문 | 없다(spec F1·F2 사용자 결정) |

## 이 plan 이 정한 것

spec 이 정하지 않은 구현 선택이다. 검토에서 반론이 있으면 여기부터 고친다.

| # | 정한 것 | 버린 것 |
|---|---|---|
| P1 | 회의록 축 따라잡기는 `MeetingRecordIndexSyncService` 로 따로 둔다. 알고리즘은 `ProjectIndexSyncService` 와 같은 40줄 | 공통 제네릭으로 뽑기: 두 축의 쪽 모양(`ended` 유무)·DTO 가 달라 타입 인자 셋이 붙고, 읽는 사람이 두 축을 함께 이해해야 한다. 규칙이 바뀌면 두 곳을 고쳐야 하는 비용을 받는다 |
| P2 | `get_knowledge` 에 `resource` 인자(기본 `"knowledge"`)를 더해 경로 앞부분만 바꾼다. 오류 옮김·재시도·봉투 검증은 그대로 쓴다 | 사본 함수: 같은 오류 표가 두 벌이 된다(`to_knowledge_failure` docstring 이 막는 것) |
| P3 | 사건 처리기는 축마다 결과를 모아 판정한다. 영구 실패(`NOT_FOUND`·`ACCESS_DENIED`)는 로그만, 나머지는 첫 실패를 다시 던진다 | 축마다 처리기를 따로: 사건 하나에 처리기 하나라는 큐 소비자 모양을 바꿔야 한다 |
| P4 | 검색은 `find_scores` 와 같은 전수 계산(노트로 좁힌 행 전부의 두 축)이고 `fuse_axes` 로 합친다 | 축마다 상위 k 만(`fuse_lists`): 범위가 수천 행이라 전수로 충분하고, 지식 검색과 같은 규칙이 낫다 |
| P5 | ANN·trgm 인덱스를 만들지 않는다 | 규칙 `persistence.md` 「벡터 검색 표는 ANN 을 같이 만든다」: 이 표의 질의는 늘 `note_id IN (...)` 로 먼저 좁혀 ANN 을 타지 않는다. `candidate_index` 가 같은 모양에서 `idx_scan` 0 으로 지웠다(`0021`). 규칙의 예외로 적는다 |
| P6 | 명제 벡터 재사용은 `_fill_embeddings` 안에서 한다 — 빈 행을 읽은 뒤 같은 노트·같은 문장·같은 모델의 `candidate_index` 벡터를 한 질의로 찾아 그대로 쓰고, 못 찾은 것만 산다 | 쓰기(upsert) 때 넣기: 쓰기 트랜잭션이 명제 표를 읽게 되고, 벡터가 없던 행을 채우는 길이 둘이 된다 |

## 질의와 예산

| 질의 | 누가 · 언제 | 조건 | 볼륨(추정) | 예산 |
|---|---|---|---|---|
| 판 읽기 | 사건마다 1회 | `meeting_record_versions` PK | 프로젝트 수 | 1ms |
| 쪽 쓰기 | 사건마다 쪽 수(100개씩) | 판 표시 upsert + 항목 upsert | 첫 채우기 프로젝트당 ~1,000 행 = 10쪽 | 쪽당 50ms |
| 빈 벡터 읽기 | 쓰기 뒤 묶음마다 | `project_id = ? AND embedding IS NULL LIMIT 64` (PK 앞부분) | 묶음당 64 | 10ms |
| 명제 벡터 찾기 | 묶음마다 1회 | `candidate_index.note_id IN (...) AND content IN (...) AND embedding_model = ?` — `ix_candidate_index_note` | 묶음당 노트 몇 개 · 노트당 명제 수십 | 10ms |
| 벡터 저장 | 묶음마다 1회 | PK + `content = ?` 조건 UPDATE | 64 | 20ms |
| 검색 | server 가 외부 에이전트 대신 · 호출마다 | `note_id IN (...)` 로 좁힌 행 전부의 `similarity`·코사인 | 노트 수백 · 행 수천 | DB 100ms(임베딩 호출 별도, 지식 검색과 같은 수준) |
| 노트 삭제 | `NOTE_DELETED`·sweep | `note_id = ?` — `ix_meeting_record_index_note` | 노트당 수십 | 기존 삭제 트랜잭션 안 |
| 프로젝트 삭제 | `PROJECT_DELETED` | `project_id = ?` (PK 앞부분) | 프로젝트당 ~1,000 | 기존 삭제 트랜잭션 안 |

**사건 처리 한 번의 예산**: 첫 채우기(프로젝트당 ~1,000 행)가 server 10쪽 + 임베딩 16묶음으로 15초 안. 이후 사건은 한 회의 분이라 1~2초. SQS 가시성 시간 안에 끝나는지는 마지막 관문에서 통합 테스트 시간으로 본다(넘어도 멱등이라 결과는 같다).

## 건드리는 것

| 파일 | 지금 | 바뀌는 것 |
|---|---|---|
| `migrations/versions/0033_meeting_record_index.py` | (신규) | `meeting_record_index`(`project_id`·`item_id` PK, `note_id`, `revision`, `content`, `embedding`, `embedding_model`), `ix_meeting_record_index_note`, `meeting_record_versions`(`project_id` PK, `approval_version`, `replacing_version`) |
| `docs/design/erd.md` | 표 목록·마이그레이션 표 | 두 표와 `0033` 한 줄 |
| `infrastructure/persistence/search/records/meeting_record_item.py` | (신규) | 두 레코드 |
| `application/dto/meeting_record.py` | (신규) | `MeetingRecordItemDto(note_id, item_id, revision, content)`, `MeetingRecordChangesReadDto`, `MeetingRecordChangesDto`(중복 항목 거절), `MeetingRecordScoreDto(note_id, item_id, revision, surface, semantic)` |
| `application/interfaces/meeting_record_index.py` | (신규) | 포트 `MeetingRecordChanges.read_changes`, `MeetingRecordIndexRepository`(`find_version`·`apply_changes`·`advance_version`·`find_scores(note_ids, query)`) |
| `infrastructure/persistence/search/meeting_record_dao.py` | (신규) | 위 저장소. 쓰기·판 표시·판 올리기는 지식 DAO 와 같은 문장 모양, `_fill_embeddings` 는 P6, `find_scores` 는 `@error_mapped(UNAVAILABLE)` |
| `infrastructure/server/knowledge_request.py` | 경로가 `/knowledge/` 로 박힘 | `resource` 인자(P2) |
| `infrastructure/server/schemas/meeting_record.py` | (신규) | 변경분 wire 본문. 항목은 `itemId`·`revision`·`noteId`·`content` 만 읽고 나머지는 `ServerBody` 가 넘긴다 |
| `infrastructure/server/meeting_records.py` | (신규) | `HttpMeetingRecords.read_changes` — `has_more` 와 `next_cursor` 대조, `ValueError` → `INVALID_RESPONSE` |
| `application/services/meeting_record_index_sync_service.py` | (신규) | P1 |
| `application/services/meeting_review_approval.py` | (신규) | `MeetingReviewApprovedHandler` — 엄격한 `_parse`, 두 축 따라잡기, P3 판정, INFO 한 줄 |
| `infrastructure/container/analysis_lanes.py` | `build_project_candidates` 안에서 지식 따라잡기를 만든다 | `build_knowledge_sync`·`build_meeting_record_index`·`build_meeting_record_sync` 를 뽑아 둘이 같이 쓴다 |
| `infrastructure/container/lanes.py` | `queue_consumer(settings, registry)` | `queue_consumer(settings, policies, registry, server)`, 처리기 표에 `MEETING_REVIEW_APPROVED` |
| `infrastructure/container/__init__.py` | | 위 서명대로 부르고, `InternalSearchService` 에 회의록 색인을 넘긴다 |
| `infrastructure/persistence/deleted_note_dao.py` | `_NOTE_RECORDS` | 회의록 색인 레코드 추가 |
| `infrastructure/persistence/deleted_scope_dao.py` | 지식 표만 | 회의록 판 표 삭제 표식 + 행 삭제 |
| `application/services/internal_search_service.py` | 대상 넷 | `search_meeting_records` — `find_scores` 결과를 `fuse_axes` 로, `MeetingRecordHitDto(note_id, item_id, revision)` |
| `presentation/api/v1/search_router.py`, `presentation/schemas/search.py` | 경로 넷 | `POST /meeting-records/search`(`searchMeetingRecords`), `MeetingRecordSearchResponse` |

배치는 `writing-code.md` 흐름도대로다 — 포트·DTO·유스케이스는 `application`, 표·DAO·HTTP·조립은 `infrastructure`, 경로·wire 는 `presentation`. `presentation` 은 `infrastructure` 를 보지 않으므로 검색 유스케이스는 기존대로 `Services.internal_search` 로 닿는다.

```mermaid
flowchart LR
    A[1 표·레코드·DAO] --> B[2 server 읽기·따라잡기]
    B --> C[3 사건 처리기·조립]
    A --> D[4 삭제 둘]
    A --> E[5 검색 경로]
    C --> F[6 실패 경로 테스트]
    D --> F
    E --> F
```

## 순서

### 1. 표·레코드·저장소

- 바꾸는 것: 마이그레이션 `0033`, 레코드, DTO·포트, `MeetingRecordDao`(쓰기·판·임베딩 채우기·명제 벡터 재사용·재기), `erd.md`
- 검증: `uv run pytest tests/integration/test_meeting_record_index.py -m "integration and not eval"` — 같은 쪽을 두 번 써도 행이 같다, 옛 판의 늦은 쪽은 쓰지 않는다, 옛 revision 은 덮지 않는다, 같은 노트·같은 문장·같은 모델의 명제 벡터가 있으면 임베딩을 부르지 않는다, 본문이 바뀐 사이 온 벡터는 쓰지 않는다. `test_migrations.py` 통과
- 되돌리기: 이 커밋 revert(downgrade 가 두 표를 지운다. 원본을 잃지 않는다)

### 2. server 읽기와 따라잡기

- 바꾸는 것: `get_knowledge` 의 `resource`, wire 본문, `HttpMeetingRecords`, `MeetingRecordIndexSyncService`
- 검증: `uv run pytest tests/unit -m "not eval"` — 어댑터: 경로·매개변수·`has_more` 어긋남 → `INVALID_RESPONSE`·409 → `CONFLICT`. 따라잡기: 이미 그 판이면 server 를 안 읽는다, 충돌이면 같은 `since` 로 다시, 상한 소진은 `UNAVAILABLE`, 다른 따라잡기가 더 새 판을 쓰는 중이면 판을 올리지 않는다
- 되돌리기: revert. 부르는 곳이 아직 없다

### 3. 사건 처리기와 조립

- 바꾸는 것: `MeetingReviewApprovedHandler`, `queue_consumer` 서명·처리기 표, 조립 함수 뽑기
- 검증: 단위 — 페이로드 키 누락·TSID 아님·음수·`bool` 판·시간대 없음은 `ValueError`, 두 축이 같은 판으로 불린다, 한 축이 `UNAVAILABLE` 이어도 다른 축이 불리고 처리기가 던진다, `NOT_FOUND`·`ACCESS_DENIED` 는 던지지 않는다. `test_queue_consumer.py` 그대로 통과
- 되돌리기: revert. 그 사건은 다시 「처리기 없음」으로 지워진다

### 4. 삭제

- 바꾸는 것: `_NOTE_RECORDS`, `delete_project`
- 검증: `uv run pytest tests/integration/test_deleted_notes.py tests/integration/test_deleted_scopes.py -m "integration and not eval"` — 노트 삭제 뒤 그 노트 행 0·다른 노트 행 그대로, 프로젝트 삭제 뒤 행 0이고 늦은 쪽 쓰기·판 올리기가 거절된다
- 되돌리기: revert

### 5. 검색 경로

- 바꾸는 것: `InternalSearchService.search_meeting_records`, 경로, wire 모양, 조립
- 검증: `uv run pytest tests/unit/presentation/test_search_router.py tests/unit/application/test_internal_search_service.py -m "not eval"` — 토큰 없음 401, 빈 `noteIds` 400, 상한 초과 400, `SearchUnavailableError` 424, 정상 200 순위순 `rank` 1부터. `test_contract.py` 그대로 통과
- 되돌리기: revert

### 6. 실패 경로 테스트 (tester)

- 바꾸는 것: DB 가 필요한 spec 성공 기준 — 사건 하나로 두 색인이 그 판까지(server 는 대역), 같은 사건 두 번에 행 수 같음, 범위 밖 노트 항목이 검색에 없음, 임베딩 실패면 424
- 검증: `uv run pytest -m "integration and not eval"`
- 되돌리기: 테스트만 더한다

## 실패 경로

| 실패 | 어디서 처리하나 | tester 가 볼 것 |
|---|---|---|
| 페이로드가 계약과 다름 | `_parse` 가 `ValueError` → 메시지가 남아 DLQ | 키 누락·형식 오류마다 `ValueError` |
| 승인자가 멤버가 아님·프로젝트 없음 | 처리기가 그 축을 로그로 끝낸다(F1) | 메시지가 지워지고(처리기가 안 던짐) 다른 축은 따라잡힌다 |
| 판 충돌이 이어짐 | 따라잡기가 상한만큼 다시 읽고 `UNAVAILABLE` | 처리기가 던져 메시지가 남는다 |
| server·임베딩 일시 장애 | 따라잡기가 판을 올리지 않고 던짐 | 다음 실행이 같은 `since` 부터 쓰고 빈 벡터를 채운다 |
| 늦게 끝난 옛 따라잡기 | `replacing_version` 표시·`greatest` 판 올리기 | 옛 판이 새 판을 되돌리지 않는다 |
| 프로젝트 삭제 뒤 따라잡기 | 삭제 표식(2^63-1) | 쓰기·판 올리기가 아무것도 안 한다 |
| 검색 포트 실패 | `@error_mapped(UNAVAILABLE)` → 424 | 이 경로만 424 |
| 응답 모양 어긋남 | 어댑터가 `INVALID_RESPONSE` | WARN 로그와 함께 처리기가 던진다 |

## 마지막 관문

`uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로, 그리고 통합 테스트(`-m "integration and not eval"`)를 돌린다. 짝 검사(`pair`)는 server 의 변경분 경로·사건이 server `pro-68` 에만 있어 `heymoa-app:local` 이미지로는 닿지 않는다 — 돌리지 못한 것을 PR 에 적는다.

PR 은 `pro-68/에이전트-검색과-할-일-데스크톱-CLI` 로 올린다.

## 안 하는 것

- 계약 미러(`openapi3-ai.yml` 경로, `server-ai.md` §7 「ai 가 하는 일」). PRO-68 미러 PR 에서 server 와 함께 한다
- 큐 소비자의 가시성 연장. 멱등이라 늦어도 결과가 같다(spec 「무엇을 포기했나」)
- 회의 분석의 지식 축 따라잡기 변경, 검색 품질 조정, 챗봇 검색 축 추가
