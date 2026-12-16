# heymoa_ai 데이터베이스

**여기 있는 건 전부 파생 데이터다.** 이 DB가 통째로 사라져도 heymoa-server의 데이터로
다시 만들 수 있어야 한다. 유저·노트·워크스페이스 같은 원본은 server가 갖는다.

server와 같은 Postgres 인스턴스를 쓰지만 database가 다르고, **cross-database 쿼리를 금지한다.**
데이터는 API payload로만 오간다.

## 지금 있는 것

```mermaid
erDiagram
    transcript_units {
        bigint id PK
        varchar note_id "server의 노트 id. 워크스페이스 경계를 이걸로 건다"
        varchar kind "BATCH(실시간 cycle) 또는 CHUNK(분석 lane 커터)"
        text_array segment_ids "정본 연결. 커터가 자른 조각은 비어 있다"
        bigint from_sequence "BATCH만. CHUNK는 NULL"
        bigint to_sequence "BATCH만. CHUNK는 NULL"
        text text "구체화한 원문. 정본은 server다"
        vector embedding "1536차원 nullable. 행이 먼저 서고 뒤에 채워진다"
        text_array candidate_ids "이 구간이 낳은 후보. cycle 이 스냅숏에서 채운다"
        jsonb metadata "run_key·chunk_index·start_ms 같은 부가 속성"
        timestamptz created_at "기본값 now()"
    }
    candidate_index {
        varchar candidate_id PK "server가 매긴 후보 id"
        varchar note_id "회의"
        bigint revision "신선도 판정의 기준"
        varchar kind "DECISION·ISSUE 등"
        varchar status "OPEN·CLOSED"
        varchar close_reason "RETRACTED·RESOLVED 또는 NULL"
        text content "후보 본문"
        bigint created_sequence "이 후보를 낳은 발화"
        bigint_array evidence_sequences "식별자 축의 질의 대상"
        jsonb evidence "segmentId·sequence·role 상세"
        vector embedding "1536차원 nullable"
        jsonb metadata "부가 속성"
    }
    meeting_record_index {
        varchar project_id PK
        varchar item_id PK "server 검토본의 회의록 전용 항목"
        varchar note_id "회의. 검색 범위와 노트 삭제가 이것으로 건다"
        bigint revision
        text content "항목 본문. 정본은 server다"
        vector embedding "1536차원 nullable"
    }
    meeting_record_versions {
        varchar project_id PK
        bigint approval_version "따라잡은 승인 판. 끝내기 전엔 NULL"
        bigint replacing_version "쓰기 시작한 가장 새 판. 삭제 표식은 2^63-1"
    }
    alembic_version {
        varchar version_num PK
    }
```

옛 `analysis_results`(3섹션 분석 lane 의 멱등성 캐시)와 `project_analysis_runs`(프로젝트 분석 lane 의 실행 기록)는
읽고 쓰는 코드가 운영에서 빠진 뒤 `0032`가 지웠다. downgrade 는 빈 표만 되살린다.

`transcript_units`는 **전사에서 파생한 단위를 한 모양으로 통일한 것**이다. 끊는 기준
(실시간 게이트 / 500토큰 커터)이 바뀌어도 행은 그대로라, 기준 교체가 마이그레이션이
아니라 커터 교체가 된다. 질의 축(`text`·`embedding`·sequence 범위·`kind`)만 정식
칼럼이고 나머지 속성은 `metadata`로 간다 — 속성이 늘 때마다 마이그레이션이 되지 않게.

`kind='BATCH'`의 부분 UNIQUE `(note_id, from_sequence, to_sequence)`가 apply 재전송에서
같은 구간이 두 벌 들어오는 것을 막는다.

**커터는 `note_id`로만 지우고 다시 넣는다 — `kind`를 안 건다.** 커터가 도는 것은 실시간
단위가 전사를 다 못 덮었을 때뿐이라(`covered_by_live`), 그때 `CHUNK`가 전량을 덮는다.
`BATCH`를 남기면 같은 말이 두 벌 검색된다. 덮였는지는 sequence가 아니라 **전사의
`segment_id` 포함 관계**로 본다 — sequence 연속성으로는 전사의 끝을 알 수 없고, 분석
lane의 전사에는 sequence 자체가 없다.

`meeting_record_index`는 승인한 회의의 회의록에만 남은 결정·할 일(프로젝트에 반영하지 않은 것)을 외부 에이전트
검색용으로 옮긴 사본이다(APP-1462). server 의 `MEETING_REVIEW_APPROVED` 사건이 `meeting-records/changes` 를
`meeting_record_versions` 의 판부터 따라잡아 채운다. 검색은 늘 노트로 먼저 좁혀 trgm·벡터 인덱스 없이 `note_id`
인덱스 하나만 둔다. 같은 노트 명제와 문장이 같으면 `candidate_index` 의 벡터를 그대로 쓴다.

`candidate_index`는 실시간 cycle 이 서버 스냅숏의 명제([`contracts/`](../../../docs/contracts/README.md))를
cycle 마다 넣어 쌓은 구체화다. 정본은 server이고, 여기 있는 것은 shortlist 선별이
세 축을 재기 위한 사본이다.

## 마이그레이션

| revision | 무엇 | 이슈 |
|---|---|---|
| `0001` | `CREATE EXTENSION vector` | APP-69 |
| `0002` | `analysis_results` | APP-96 |
| `0003` | `transcript_embeddings` + hnsw 인덱스 | APP-78 |
| `0004` | `sections` JSONB 추가와 옛 행 이관 (옛 칼럼은 남김) | APP-298 |
| `0005` | 옛 `0004`가 지웠던 칼럼 복구. 이미 있으면 아무것도 안 한다 | APP-298 |
| `0006` | `sections`가 markdown 문자열에서 항목 목록으로. **옛 모양 행은 지운다** | APP-393 |
| `0007` | `transcript_embeddings.text`에 trigram GIN | APP-263 |
| `0008` | `live_context_progress` · `live_context_attempts` | APP-466 |
| `0009` | `transcript_units` · `candidate_index` · 피드 소비 상태(`feed_cursor`·`feed_stopped`). 옛 chunk를 복사 이관 | APP-514 |
| `0013` | `live_context_attempts.record` jsonb. 주기마다 모델 입력의 번호 표와 변경·탈락(`CycleRecord`, `schema_version`) | APP-540 |
| `0018` | `deleted_notes` 표식. `meeting_analysis_runs.accepted_at` 과 그 색인 | APP-711 |
| `0019` | `meeting_analysis_runs.restarted` | APP-751 |
| `0020` | `live_context_progress` 의 피드 소비 칸(`feed_cursor`·`feed_stopped`)과 그 색인 삭제. `live_context_attempts` 를 시도 로그로. 상태 셋(`STARTED`·`PROCESSED`·`FAILED`), payload·재시도·재전송 칸 삭제, `delivery_count`·시각·`next_attempt_at`·`relayed_at` 추가. 관계 판정을 받은 명제 `live_context_progress.relation_judged` 추가. 열려 있던 옛 시도는 `MIGRATED` 로 닫는다 | APP-736 |
| `0021` | 쓰이지 않는 검색 인덱스 셋 삭제(`candidate_index` hnsw·trgm, `transcript_unit_segments` segment) | APP-767 |
| `0022` | 실행 임대. `meeting_analysis_runs`·`project_analysis_runs` 의 `lease_expires_at`. 옛 실행 중 행은 비어 있어 끊긴 실행으로 읽힌다. 실시간 겹침은 0020 의 열린 시도 유니크 인덱스가 막는다 | APP-766 |
| `0025` | 관계 흐름의 회의 임대. `live_context_progress.relation_lease_owner`·`relation_lease_expires_at`. 판정 전에 잡아 태스크 둘이 같은 회의를 판정하지 않게 한다 | APP-775 |
| `0027` | 채팅별 checkpoint 담당 토큰 `chat_turn_fences`. 새 실행 등록과 쓰기를 같은 행에서 직렬화하고 thread 삭제 때 함께 지운다 | APP-882 |
| `0032` | 옛 `analysis_results`·`project_analysis_runs` 삭제. downgrade 는 빈 표만 되살리고 행은 복구하지 못한다 | APP-1425 |
| `0033` | `meeting_record_index`(+ `note_id` 인덱스) · `meeting_record_versions`. 회의록 전용 항목 검색 색인 | APP-1462 |

`0001`은 되돌리지 않는다. 확장을 지우면 그걸 쓰는 다른 스키마까지 깨진다.

**파괴적 마이그레이션은 앱 배포와 분리해 두 번에 나눠 올린다** ([`deploy/README.md`](../../deploy/README.md)).
`deploy.sh`가 마이그레이션을 컨테이너 교체보다 먼저 돌리고 헬스체크가 실패하면 앱만
되돌리기 때문이다. 그래서 `0004`는 더하기만 하고, 옛 칼럼을 지우는 마이그레이션은 새 앱이
운영에서 확인된 뒤에 따로 올린다. 롤백이 없어도 같다 — 롤링 교체 중 아직 남은 옛 태스크가
지워진 칼럼을 읽는다. `0020`이 피드 칼럼 둘을 그것을 안 읽게 바꾼 코드와 같은 배포에서
지워, 교체 4분 동안 `UndefinedColumn`이 났다(APP-818).

**`transcript_embeddings`가 지금 그 상태다.** 읽는 쪽과 쓰는 쪽은 `0009`에서 전부
`transcript_units`로 옮겨갔지만 표는 남아 있다 — 같은 배포에서 지우면 아직 도는 옛 앱이
`UndefinedTable`로 죽고 롤백도 못 산다. drop은 이 판이 운영에 올라간 것을 확인한 다음
배포의 몫이다 (APP-514 후속).

## 채팅 체크포인트

```mermaid
erDiagram
    checkpoints {
        text thread_id PK "chatId. LangGraph가 만든다"
    }
    checkpoint_blobs {
        text thread_id FK
    }
    checkpoint_writes {
        text thread_id FK
    }
    checkpoints ||--o{ checkpoint_blobs : "thread_id"
    checkpoints ||--o{ checkpoint_writes : "thread_id"
```

| 테이블 | 만드는 주체 | 언제 |
|---|---|---|
| `checkpoint*` | **LangGraph가 자기 마이그레이션으로 만든다** | agent 채팅 |
| `chat_turn_fences` | Alembic `0027` | checkpoint 담당 토큰. `chat_id` PK와 `token`, 별도 FK 없음 |

**checkpoint 테이블을 Alembic으로 감싸지 않는다.** LangGraph가 `checkpoint_migrations`
테이블로 자기 버전을 관리해서, 두 시스템이 같은 테이블을 건드리면 충돌한다.
`migrations/env.py`의 `include_object`가 `checkpoint*`를 배제하고 있어서
`--autogenerate`가 `DROP TABLE`을 제안하지 않는다.

이 테이블들은 조립이 기동 때 `setup_checkpoints` 로 만든다. 색인 생성이 풀의 쿼리 상한에 걸리지 않게
상한 없는 짧은 연결 하나에서 돈다.

**분석 그래프에는 checkpointer가 없다.** 한 번 돌고 끝나는 실행이라 이어서 할 상태가 없다.
checkpoint는 멀티턴이 필요한 agent 채팅에만 붙는다.

`PgCheckpointSaver`는 LangGraph 기본 durability로 슈퍼스텝마다 쓰며, 각 DB 트랜잭션은
`checkpoint_statement_timeout_seconds` 안에서 끝난다. 같은 채팅의 턴은 Valkey
`heymoa:chat-turn:{chatId}` 소유 토큰으로 구분하고 15초마다 기한을 갱신한다. 혼합 배포의
기본 기한은 300초이며, 실행 상한(`turn_lock.turn_timeout_seconds`, 280초)은 갱신과 독립이다.

실행 전에 `chat_turn_fences` 담당 토큰을 등록한다. checkpoint·blob·pending writes는 같은
트랜잭션에서 해당 행을 `FOR UPDATE`로 확인하고 커밋 직전에도 임대의 상실·만료·종료를 검사한다.
새 등록과 이전 쓰기는 이 행에서 직렬화되며, thread 삭제 때 fence도 함께 지운다.
이 검사는 AI 체크포인트에만 걸리고 외부 제공자의 완료 작업을 롤백하지 않는다.

| 턴이 어떻게 끝났나 | 이력에 남는 것 |
|---|---|
| 답을 다 냄 · 승인으로 멈춤 | 그 턴 전부 |
| 중지(`turn_cancelled`) | 사용자 질문만. 끝나지 않은 답은 state 에 들지 않는다 — 다음 턴은 질문 둘이 이어진 이력을 본다 |
