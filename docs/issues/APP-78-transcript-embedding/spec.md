# 전사 임베딩 적재

이슈: APP-78 (상위 [챗봇 agent 설계](../APP-102-chat-agent/spec.md) ⑧ · ADR [임베딩을 MVP에](../../decisions/2026-07-23-embedding-in-mvp.md))

**이 이슈는 우리 안에서 끝납니다.** 붙일 상대도 계약 변경도 없습니다.
소비자는 APP-108의 `transcripts.search` 하나입니다.

## 어디에 붙나

```mermaid
flowchart LR
    START(( )) --> O["generate-overview"]
    START --> A["generate-action-items"]
    START --> I["generate-insights"]
    START --> E["embed-transcript<br/>**추가**"]
    O --> END(( ))
    A --> END
    I --> END
    E --> END
    E -.-> T[("transcript_embeddings<br/>pgvector")]
```

기존 노드 셋과 나란히 `START`에서 병렬로 답니다. 체인으로 이으면 요약이 임베딩을 기다립니다.

## 확인한 것 둘

단정하지 않고 돌려 봤습니다.

| 무엇 | 결과 |
|---|---|
| 병렬 노드 하나가 터지면 그래프 전체가 터지나 | **터집니다.** `RuntimeError: 임베딩 실패`가 `ainvoke` 밖으로 그대로 나옵니다. 이슈의 "조심할 것"이 실재합니다 |
| 토큰을 세려면 새 의존성이 필요한가 | **아닙니다.** `tiktoken`이 `langchain-openai` 밑에 이미 있습니다. 한글은 1자 ≈ 1.2토큰입니다 |

`tiktoken`은 직접 import하므로 `pyproject.toml`에 명시합니다 — 전이 의존에 기대면
langchain이 갈아치울 때 조용히 깨집니다.

## 이 이슈에서 갈리는 지점 다섯

### ① 실패 격리를 어디서 하나 — 노드 안입니다

```mermaid
flowchart TB
    E["embed-transcript"] --> Q{임베딩·저장이<br/>실패했나}
    Q -->|아니오| OK["행 적재"]
    Q -->|예| S["**노드 안에서 삼킴**<br/>logger.exception"]
    S --> N["그래프는 정상 종료"]
    N --> C["SUCCEEDED callback<br/>요약은 살아남습니다"]
```

**요약이 본체고 임베딩은 부산물입니다.** 노드가 예외를 올리면 `LangGraphAnalyzer.analyze`가
`AnalysisFailedError`로 감싸고, `RunAnalysis`가 `FAILED` callback을 쏩니다 —
**회의 요약이 임베딩 때문에 통째로 날아갑니다.**

`RetryPolicy`도 안 겁니다. 요약 노드는 실패가 곧 결과 없음이라 재시도가 값이 있지만,
임베딩은 어차피 삼킬 것이라 재시도가 지연만 만듭니다.

### ② 노드가 `note_id`를 어떻게 아나 — 포트에 인자를 하나 늘립니다

지금 `TranscriptAnalyzer.analyze(transcript, *, run_key)`에는 `note_id`가 없습니다.
`run_key`는 `analysis_id`고 **둘은 다릅니다** — 재분석하면 `analysis_id`가 바뀌지만
`note_id`는 그대로라, `run_key`로 지우면 재분석마다 행이 쌓입니다.

`analyze(transcript, *, run_key, note_id)`로 늘리고 `RunAnalysis`가 `job.note_id`를 넘깁니다.

### ③ 무엇을 state에 넣나

```python
class _State(TypedDict, total=False):
    transcript: str                          # 기존. 요약 노드 셋이 씁니다
    segments: tuple[TranscriptSegment, ...]  # 추가. 임베딩 노드가 시각을 씁니다
    note_id: str                             # 추가
```

`transcript`(markdown)와 `segments`가 같은 내용을 두 번 담습니다.
markdown을 없애고 노드마다 렌더하는 게 깔끔하지만, 요약 노드 셋을 건드려야 해서
이 이슈에서는 안 합니다.

```python
# ponytail: 전사가 state에 두 모양으로 들어가 trace 입력이 두 배입니다.
# 요약 노드가 segments에서 직접 렌더하게 바꾸면 사라집니다
```

**checkpoint 걱정은 없습니다.** 분석 그래프는 checkpointer 없이 컴파일합니다.
`_Output`이 이미 입력을 배제하고 있어 trace 출력에도 안 실립니다.

### ④ 청킹 — 시간순 그리디 ~500토큰

세그먼트 하나는 한 문장입니다. 그대로 임베딩하면 벡터가 문장 단위라 검색이 안 됩니다.

| 정한 것 | 왜 |
|---|---|
| 500토큰 | `text-embedding-3-small`의 8191 한계에 한참 못 미칩니다. 한계가 아니라 **검색 단위**로 정한 값입니다 — 한 청크가 한 화제쯤 되게 |
| 시간순 그리디 | 겹침(overlap)을 안 둡니다. 화제 경계를 모르는 상태에서 겹치면 같은 문장이 여러 청크에 들어가 상위 결과가 서로 중복됩니다 |
| 500을 넘는 세그먼트 하나 | 그대로 한 청크로 둡니다. 자르면 문장이 반토막 납니다 |
| `start_ms` | 청크 첫 세그먼트의 값입니다. `end_ms`는 안 씁니다 |

`end_ms`를 안 쓰는 이유는 상위 spec ⑧과 같습니다 — **server 조회 응답에 `end_ms`가 없어서**
같은 노트를 두 경로로 읽으면 값이 안 맞습니다.

### ⑤ 멱등 — `note_id`로 지우고 넣습니다

재분석이 오면 같은 `note_id`로 다시 들어옵니다. 한 트랜잭션 안에서
`DELETE ... WHERE note_id = :id` 다음 `INSERT`입니다.

`UNIQUE (note_id, chunk_index)`를 같이 겁니다 — DELETE가 빠진 경로가 생기면
조용히 중복되는 대신 터지게 만듭니다.

## 테이블

```mermaid
erDiagram
    transcript_embeddings {
        bigserial id PK
        varchar note_id "검색 필터. 인덱스"
        int chunk_index "note_id와 UNIQUE"
        text text
        bigint start_ms
        vector embedding "1536 · text-embedding-3-small"
        timestamptz created_at
    }
```

| 왜 이렇게 | |
|---|---|
| `workspace_id` 없음 | `CreateAnalysisRequest`에 없습니다. 워크스페이스 경계는 APP-108이 `note_id IN (…)`으로 겁니다 |
| HNSW 인덱스를 지금 | 데이터가 없어 빌드가 사실상 공짜입니다. 나중에 만들면 락이 걸립니다 |
| `varchar(32)` | `analysis_results.analysis_id`와 같은 폭입니다 |

마이그레이션은 `0003` 하나입니다. `CREATE EXTENSION vector`는 `0001`에 이미 있는 것을 확인했습니다.

## 모듈 배치

```
infrastructure/
  analysis/chunking.py        세그먼트 → 청크 (tiktoken)
  analysis/embedding.py       TranscriptEmbedder · OpenAIEmbedder
  analysis/graph.py           embed-transcript 노드 추가
  store/embeddings.py         PgEmbeddingStore (지우고 넣기)
migrations/versions/0003_transcript_embeddings.py
```

**도메인에 포트를 안 만듭니다.** 임베딩은 그래프 노드가 부르고 그래프도 infrastructure라
안쪽으로 나갈 이유가 없습니다. 타입만 필요해서 Protocol을 같은 레이어에 둡니다.

## 새 설정 하나

| 이름 | 기본값 | 없으면 |
|---|---|---|
| `EMBEDDING_MODEL` | `text-embedding-3-small` | — |

차원은 설정으로 안 뺍니다. 바꾸면 마이그레이션도 같이 바뀌어서 **두 곳이 갈라집니다.**

## 테스트

| 무엇을 지키나 | 어떻게 |
|---|---|
| **임베딩이 실패해도 callback이 정상으로 나갑니다** | 임베더를 터지게 세우고 `analyze`가 결과를 돌려주는지 |
| **재분석해도 행이 안 늘어납니다** | 실제 DB에 두 번 넣고 `COUNT(*)` 비교 |
| 분석이 끝나면 행이 쌓입니다 | 실제 DB에서 `note_id`로 조회 |
| 청킹이 500토큰을 안 넘습니다 (한 세그먼트가 넘는 경우 빼고) | `tiktoken`으로 다시 세어 확인 |
| 청크 `start_ms`가 첫 세그먼트 값입니다 | 단위 |

임베딩 모델은 가짜(`FakeEmbeddings`)로 세웁니다. **실제 OpenAI는 안 부릅니다** — 과금됩니다.

## 되돌리는 조건

ADR의 표를 따릅니다. 이 이슈에서 더해지는 것은 하나입니다.

| 결정 | 뒤집을 때 |
|---|---|
| 청크 500토큰·겹침 없음 | 검색 품질이 안 나오면 겹침을 넣습니다. 그때 중복 결과 제거가 같이 필요합니다 |
| 실패를 삼킴 | 빠진 노트가 실제로 생기면 재적재 경로를 만듭니다 |
| `note_id`를 포트 인자로 | 그래프가 노트 말고 다른 것도 임베딩하게 되면 별도 진입점으로 |
