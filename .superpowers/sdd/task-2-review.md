# APP-78 리뷰

판정: **조건부 통과** — 지적 1·2를 고치면 통과입니다. 3~5는 같이 고치면 좋고 병합을 막지는 않습니다.

설계는 spec대로 들어갔고 마이그레이션·청킹·저장소는 실제로 돌려서 확인했습니다.
다만 **이 이슈가 지키려던 불변식("요약은 임베딩 실패에 안 죽는다")이 한 경로에서 깨지고**,
**배선 전체가 끊겨도 테스트가 전부 초록**입니다.

---

## 지적

### 1. 임베딩 노드가 타임아웃되면 요약이 통째로 날아갑니다

- **무엇이**: `src/heymoa_ai/infrastructure/analysis/graph.py:148` (`timeout=NODE_TIMEOUT`) 와
  `graph.py:170` (`except Exception`)
- **어떻게 깨지나**

  임베더가 180초를 넘기면 LangGraph가 노드 코루틴을 취소하고 `NodeTimeoutError`를
  **노드 함수 밖에서** 올립니다. `_embed` 안의 `try/except Exception`은 이 예외를 볼 자리에
  있지 않습니다.

  ```mermaid
  sequenceDiagram
      participant G as LangGraph
      participant E as "`_embed` 노드"
      participant A as "`analyze`"
      participant R as "`RunAnalysis`"
      G->>E: 노드 실행 (timeout=180s)
      Note over E: try/except Exception이<br/>여기 안에만 있습니다
      G--xE: 180초 초과 → 코루틴 취소
      rect rgb(255,230,230)
          G->>A: NodeTimeoutError (노드 **밖**에서 발생)
      end
      A->>A: _is_timeout → AnalysisTimeoutError
      A->>R: 예외
      R->>R: FAILED callback (code=TIMEOUT)
      Note over R: 요약 셋은 이미 다 나왔는데<br/>통째로 버려집니다
  ```

  실측했습니다. `NODE_TIMEOUT`을 0.2초로 낮추고 5초 자는 임베더를 물렸습니다.

  ```
  TIMEOUT CASE: 예외 AnalysisTimeoutError
    Node 'embed-transcript' exceeded its run timeout of 0.200s (elapsed: 0.202s).
  ```

  180초는 닿습니다. `build_embeddings`(`src/heymoa_ai/infrastructure/llm.py:53`)가
  `timeout`을 안 넘겨서 `OpenAIEmbeddings`는 기본 재시도까지 얹은 채 무한정 기다립니다.
  긴 회의는 청크가 수십 개라 배치도 여러 번 나갑니다.

- **왜 고쳐야 하나**: spec ①이 "요약이 본체고 임베딩은 부산물"이라 정하고 노드 안에서
  삼키기로 한 것의 전부가 이 경로에서 무효가 됩니다. 게다가 `AnalysisTimeoutError`는
  `TIMEOUT` 코드로 나가서 server가 **재시도할 가치가 있다고 판단합니다** — 이미 돈을 다 쓴
  LLM 분석을 버리고 처음부터 다시 돌립니다.
- 고치는 방향은 둘 중 하나입니다. `add_node`의 `timeout=`을 떼고 `_embed` 안에서
  `asyncio.wait_for`로 감싸 `TimeoutError`까지 자기가 삼키거나, `build_embeddings`에
  요청 타임아웃을 걸어 노드 타임아웃보다 먼저 실패하게 만들거나입니다.

### 2. 배선을 통째로 끊어도 테스트가 전부 초록입니다

- **무엇이**: `src/heymoa_ai/domain/ports/analysis.py:10` (`note_id: str = ""` 기본값) +
  `graph.py:166` (`if self._embedder is None or not note_id: return {}`)
- **어떻게 깨지나**: 아래 두 줄을 지우고 전체 테스트를 돌렸습니다.

  | 파일:줄 | 넣은 변형 |
  |---|---|
  | `application/use_cases/run_analysis.py:51` | `note_id=job.note_id` 를 지움 |
  | `presentation/app.py:57` | `LangGraphAnalyzer(...)`에서 `embedder` 인자를 지움 |

  ```
  Pytest: 134 passed, 0 failed, 3 skipped
  ```

  기능이 통째로 꺼져도 아무 테스트도 안 울립니다. mypy도 못 잡습니다 — `note_id`에 기본값이
  있고 `embedder`가 optional이라 둘 다 문법적으로 정상입니다.
- **왜 고쳐야 하나**: 이 이슈에서 **실제로 프로덕션에 나가는 코드는 그 두 줄뿐**입니다.
  나머지(청킹·저장소)는 잘 덮여 있는데 정작 그것들을 부르는 선이 무방비입니다.
  `tests/unit/test_embedding_isolation.py`의 `test_임베딩은_analysis_id가_아니라_note_id를_받는다`는
  `LangGraphAnalyzer`를 직접 부르므로 `RunAnalysis`의 배선을 보지 않습니다.
- `RunAnalysis`가 `job.note_id`를 넘기는지 보는 단위 테스트 하나와,
  e2e에서 `analyzer_override`를 안 쓰고 가짜 embeddings로 실제 그래프를 태워
  행이 쌓이는지 보는 것 하나면 둘 다 막힙니다.

### 3. `UNIQUE` 제약과 HNSW 인덱스를 아무 테스트도 안 봅니다

- **무엇이**: `migrations/versions/0003_transcript_embeddings.py:44`(UNIQUE),
  `:48-51`(HNSW) / `src/heymoa_ai/infrastructure/store/embeddings.py`의 `TranscriptEmbeddingRow`
- **어떻게 깨지나**: 마이그레이션에서 `UniqueConstraint`와 `CREATE INDEX ... hnsw` 두 블록을
  지우고 DB를 바닥부터 다시 올린 뒤 전체를 돌렸습니다. `134 passed`. ORM 모델에도 이 둘이
  안 적혀 있어서 모델과 마이그레이션이 갈라져도 아무도 모릅니다.
- **왜 고쳐야 하나**: spec ⑤가 UNIQUE를 "DELETE가 빠진 경로가 생기면 조용히 중복되는 대신
  터지게 하는 안전망"으로 세웠습니다. 그 안전망 자체가 무방비입니다. HNSW도 "지금 만드는
  이유는 테이블이 비어 있어서"인데, 빠진 채 배포되면 데이터가 쌓인 뒤에야 드러나고
  그때는 락이 걸립니다. `tests/integration/test_migrations.py`가 이미 `pg_indexes`를 보는
  자리라 한 줄이면 됩니다.

### 4. `test_토큰_계산이_실제_인코딩과_같다`가 아무것도 안 지킵니다

- **무엇이**: `tests/unit/test_chunking.py:76`
- **어떻게 깨지나**: `chunking.py:21`의 `EMBEDDING_ENCODING`을 `"gpt-4"`로 바꾸고 돌렸습니다.
  통과합니다. `text-embedding-3-small`·`gpt-4`·`ada-002`가 전부 `cl100k_base`라
  모델명을 무엇으로 바꿔도 잡히지 않습니다(`gpt-4o`만 `o200k_base`).
- **왜 고쳐야 하나**: 테스트가 `count_tokens`와 **같은 계산을 한 번 더 할 뿐**입니다.
  구현이 바뀌면 기댓값도 같이 바뀌어서 영원히 초록입니다. 지우거나, 고정 텍스트의
  기대 토큰 수를 숫자로 박으십시오.

### 5. `app.state.embedder_override`가 어디서도 안 읽힙니다

- **무엇이**: `src/heymoa_ai/presentation/app.py:53`, `:115`
- **어떻게**: `grep`으로 확인했습니다. 코드도 테스트도 이 값을 세우지 않습니다.
  테스트는 `analyzer_override`로 analyzer를 통째로 갈아끼우고 있어 이 자리가 필요한 상황이
  아직 없습니다.
- **왜**: 지금 없는 필요를 위한 자리입니다. 지적 2의 e2e 테스트를 넣으면서 실제로 쓰게 되면
  그때 남기고, 아니면 지우는 게 맞습니다.

---

## 확인했고 문제 없는 것

**마이그레이션 0003** — `DATABASE_URL=…/heymoa_ai_ci`로 `downgrade base` → `upgrade head` 왕복.

```
uq_transcript_embeddings_note_chunk | UNIQUE, btree (note_id, chunk_index)
ix_transcript_embeddings_note_id    | btree (note_id)
ix_transcript_embeddings_hnsw       | hnsw (embedding vector_cosine_ops)
embedding | vector(1536) not null
```

셋 다 실제로 만들어집니다. `downgrade`의 `drop_table`이 인덱스·제약까지 같이 지웁니다
(`downgrade base` 후 재적용 정상). 리뷰 중에 넣은 변형은 전부 되돌려 head 상태로 남겼습니다.

**`chunk_segments`** — 무작위 300케이스(세그먼트 1~25개, 길이 7~630자)에 더해
빈 문자열·정확히 500토큰·단일 거대 세그먼트를 직접 넣었습니다.

| 입력 | 결과 |
|---|---|
| 무작위 300케이스 | `" ".join(청크) == " ".join(세그먼트)`가 **항상** 성립 — 발화를 잃지도 순서를 바꾸지도 않습니다. 한도 초과 청크 0건 |
| 정확히 500토큰 + 5토큰 | `[500, 5]`로 갈립니다. 505짜리 청크가 안 생깁니다 |
| 20000자 단일 세그먼트 | 청크 1개, 안 자릅니다 (설계대로) |
| 빈 문자열 섞임 `("", "가나다", "", "라마바")` | 청크 1개 `' 가나다  라마바'`. 공백이 겹치지만 발화 손실은 없습니다 |

**`PgEmbeddingStore.replace`의 트랜잭션** — DELETE→INSERT→commit이 한 트랜잭션 맞습니다.
같은 `note_id`로 두 분석이 겹치는 최악의 인터리브(A DELETE → B DELETE → A INSERT·commit →
B INSERT)를 강제로 만들었습니다.

```
['IntegrityError', 'ok']
[(0, 'B-0'), (1, 'B-1'), (2, 'B-2')]
```

UNIQUE가 걸려 진 쪽이 **통째로 롤백**됩니다. 중복 행도, A와 B가 섞인 행도 안 생깁니다.
다만 진 쪽의 `IntegrityError`는 노드가 삼켜서 로그로만 남고, 그 분석의 임베딩은 유실됩니다 —
같은 내용이라 실질 손해는 없습니다.

**`zip(chunks, vectors, strict=True)`** — `OpenAIEmbeddings.aembed_documents`는
`check_embedding_ctx_length` 기본값에서 입력 텍스트마다 정확히 벡터 하나를 돌려줍니다
(8191 초과분은 내부에서 쪼개 평균). 어긋날 경로가 안 보입니다. 억지로 어긋나게 해봐도
`session.add_all` 인자 평가 중에 `ValueError`가 나서 **commit 전이라 DELETE가 롤백**됩니다
(실측: 이후 `count` = 0). 지우고 못 넣는 상태로 남지 않습니다.

**`asyncio.CancelledError`(shutdown)** — `except Exception`은 안 잡습니다.
바깥 태스크를 실제로 `cancel()` 해보니 `analyze` 밖으로 `CancelledError`가 그대로 나옵니다.
기존 요약 노드와 동일하게 동작하고, `RunAnalysis`의 `except asyncio.CancelledError: raise`가
받습니다. 종료가 막히지 않습니다.

**레이어·계약·품질 게이트**

| | |
|---|---|
| `lint-imports` | 2 contracts kept. 도메인에 임베딩 포트를 안 만든 것도 부르는 쪽(그래프)이 infrastructure라 일관됩니다 |
| `note_id` 폭 | `varchar(32)` vs 13자 TSID. 요청 스키마도 `max_length=32`로 막습니다. 넘칠 경로 없음 |
| `ruff` / `mypy --strict` / `pytest` | 전부 통과 (134 passed, 3 skipped) |

**관찰 (지적 아님)** — 멱등 캐시 경로. 같은 `analysis_id` 재요청은 캐시된 결과를 바로 보내고
임베딩을 다시 안 돕니다. 첫 실행에서 임베딩이 삼켜져 실패했으면 그 노트는 **새 분석이 올 때까지**
검색에 안 잡힙니다. spec이 "빠진 노트가 실제로 생기면 재적재 경로를 만듭니다"로 이미
범위 밖에 둔 사항입니다.
