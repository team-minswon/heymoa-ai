# heymoa_ai 데이터베이스

**여기 있는 건 전부 파생 데이터다.** 이 DB가 통째로 사라져도 heymoa-server의 데이터로
다시 만들 수 있어야 한다. 유저·노트·워크스페이스 같은 원본은 server가 갖는다.

server와 같은 Postgres 인스턴스를 쓰지만 database가 다르고, **cross-database 쿼리를 금지한다.**
데이터는 API payload로만 오간다.

## 지금 있는 것

```mermaid
erDiagram
    analysis_results {
        varchar analysis_id PK "heymoa-server가 발급한 13자 TSID (32자 제한)"
        jsonb sections "섹션 키 → 항목 목록. 읽을 때는 이것만 본다"
        text overview "옛 칼럼. 되돌린 앱이 읽어서 같이 쓴다"
        text action_items "옛 칼럼"
        text insights "옛 칼럼. 지금은 decisions가 그 자리를 잇는다"
        timestamptz created_at "기본값 now()"
    }
    transcript_embeddings {
        bigint id PK
        varchar note_id "server의 노트 id. 워크스페이스 경계를 이걸로 건다"
        int chunk_index "0부터. note_id와 묶어 UNIQUE"
        text text "조각 원문"
        bigint start_ms "언제 나온 얘기인가"
        vector embedding "1536차원. hnsw + vector_cosine_ops"
        timestamptz created_at "기본값 now()"
    }
    alembic_version {
        varchar version_num PK
    }
```

`analysis_results`는 **멱등성 캐시**다. 요청이 지금 어느 단계인지를 관리하는 테이블이 아니다 —
그건 heymoa-server의 `analysis_jobs`가 한다. 여기 있는 건 "이 `analysis_id`는 전에 끝냈고
결과가 이것이었다"는 사실뿐이다.

| 왜 이렇게 | |
|---|---|
| PK가 `analysis_id` | server가 발급한 잡 id가 그대로 멱등성 키다. 우리가 id를 만들지 않는다 |
| 상태 컬럼이 없음 | 끝난 것만 들어온다. 진행 중은 저장하지 않는다 |
| `varchar(32)` | TSID는 13자지만 형식이 바뀔 여지를 남겼다 |
| 저장은 upsert | server 재요청과 원래 요청이 겹쳐 둘 다 끝날 수 있다 |
| 섹션이 **칼럼이 아니라 JSONB** | 무엇을 분석할지는 `sections.yml`이 정한다. 섹션을 하나 더할 때 마이그레이션을 쓰게 되면 yml이 확장점인 의미가 없다 (`0004`) |
| 옛 칼럼 셋이 **아직 남아 있음** | `deploy.sh`가 마이그레이션을 컨테이너 교체보다 먼저 돌리고 실패하면 앱만 되돌린다. 같은 배포에서 지우면 되살아난 옛 앱이 없는 칼럼을 읽는다. 앱이 둘 다 쓰고, 지우는 것은 다음 배포다 (APP-316) |

`transcript_embeddings`의 `UNIQUE (note_id, chunk_index)`는 재적재 경로를 지킨다. 재적재는
`note_id`로 지우고 다시 넣는 것이라, DELETE가 빠진 경로가 생기면 조용히 중복되는 대신
여기서 터진다.

## 마이그레이션

| revision | 무엇 | 이슈 |
|---|---|---|
| `0001` | `CREATE EXTENSION vector` | APP-69 |
| `0002` | `analysis_results` | APP-96 |
| `0003` | `transcript_embeddings` + hnsw 인덱스 | APP-78 |
| `0004` | `sections` JSONB 추가와 옛 행 이관 (옛 칼럼은 남김) | APP-298 |
| `0005` | 옛 `0004`가 지웠던 칼럼 복구. 이미 있으면 아무것도 안 한다 | APP-298 |
| `0006` | `sections`가 markdown 문자열에서 항목 목록으로. **옛 모양 행은 지운다** | APP-393 |

`0001`은 되돌리지 않는다. 확장을 지우면 그걸 쓰는 다른 스키마까지 깨진다.

**파괴적 마이그레이션은 앱 배포와 분리해 두 번에 나눠 올린다** ([`deploy/README.md`](../../deploy/README.md)).
`deploy.sh`가 마이그레이션을 컨테이너 교체보다 먼저 돌리고 헬스체크가 실패하면 앱만
되돌리기 때문이다. 그래서 `0004`는 더하기만 하고, 옛 칼럼을 지우는 마이그레이션은 새 앱이
운영에서 확인된 뒤에 따로 올린다.

## 앞으로 들어올 것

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

**checkpoint 테이블을 Alembic으로 감싸지 않는다.** LangGraph가 `checkpoint_migrations`
테이블로 자기 버전을 관리해서, 두 시스템이 같은 테이블을 건드리면 충돌한다.
`migrations/env.py`의 `include_object`가 `checkpoint*`를 배제하고 있어서
`--autogenerate`가 `DROP TABLE`을 제안하지 않는다.

이 테이블들은 배포 파이프라인의 별도 스텝에서 `checkpointer.setup()`으로 만든다.

**분석 그래프에는 checkpointer가 없다.** 한 번 돌고 끝나는 실행이라 이어서 할 상태가 없다.
checkpoint는 멀티턴이 필요한 agent 채팅에만 붙는다.
