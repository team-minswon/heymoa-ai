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
        text overview "회의 개요 (markdown)"
        text action_items "할 일 목록 (markdown). 없으면 빈 문자열"
        text insights "인사이트 목록 (markdown). 없으면 빈 문자열"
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

`pgvector` 확장은 `0001`에서 설치했지만 쓰는 테이블은 아직 없다.

## 마이그레이션

| revision | 무엇 | 이슈 |
|---|---|---|
| `0001` | `CREATE EXTENSION vector` | APP-69 |
| `0002` | `analysis_results` | APP-96 |

`0001`은 되돌리지 않는다. 확장을 지우면 그걸 쓰는 다른 스키마까지 깨진다.

## 앞으로 들어올 것

```mermaid
erDiagram
    analysis_results {
        varchar analysis_id PK
    }
    checkpoints {
        text thread_id PK "chatId. LangGraph가 만든다"
    }
    checkpoint_blobs {
        text thread_id FK
    }
    checkpoint_writes {
        text thread_id FK
    }
    transcript_embeddings {
        bigint id PK
        vector embedding "pgvector"
    }
    checkpoints ||--o{ checkpoint_blobs : "thread_id"
    checkpoints ||--o{ checkpoint_writes : "thread_id"
```

| 테이블 | 만드는 주체 | 언제 |
|---|---|---|
| `checkpoint*` | **LangGraph가 자기 마이그레이션으로 만든다** | agent 채팅 |
| `transcript_embeddings` | 우리 Alembic | 전사 임베딩 (APP-78) |

**checkpoint 테이블을 Alembic으로 감싸지 않는다.** LangGraph가 `checkpoint_migrations`
테이블로 자기 버전을 관리해서, 두 시스템이 같은 테이블을 건드리면 충돌한다.
`migrations/env.py`의 `include_object`가 `checkpoint*`를 배제하고 있어서
`--autogenerate`가 `DROP TABLE`을 제안하지 않는다.

이 테이블들은 배포 파이프라인의 별도 스텝에서 `checkpointer.setup()`으로 만든다.

**분석 그래프에는 checkpointer가 없다.** 한 번 돌고 끝나는 실행이라 이어서 할 상태가 없다.
checkpoint는 멀티턴이 필요한 agent 채팅에만 붙는다.
