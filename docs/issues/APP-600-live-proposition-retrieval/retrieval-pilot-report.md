# APP-600 retrieval pilot 보고서

## 상태와 경계

- 상태: 개발 pilot 완료, candidate bundle 미동결, design review 미요청
- 제품 smoke/holdout/pair: 미실행
- 입력: 개발용 합성 14질의 + 큐레이션 한국어 10질의 + 공개 TC39 회의록 distractor
- 후보 수: 100/300/500, gold target 24개
- 금지 경계: 실제 회의 본문과 frozen holdout A/B를 읽거나 외부 provider에 보내지 않았다.
- TC39 revision: `53a59ad71704e669d488a6b67baf940bfe2fe134`
- 결과 artifact는 원문과 vector를 저장하지 않고 입력 hash, 모델, 차원, token, 비용, 지표만 저장한다.

이 pilot은 synthetic-only가 아니지만 476/500 distractor가 영어 TC39 문장이다. 한국어 hard
negative가 적어서 후보 수가 늘어도 lexical 점수가 거의 변하지 않는다. 따라서 아래 값은 lane
배선과 상대 신호를 확인하는 자료이고, 외적 타당성이나 holdout 검정력을 주장하지 않는다.

## 측정 정의

모든 lane은 같은 case ID와 candidate pool을 사용한다. 주 지표는 Recall@1/3/6/12, MRR,
nDCG@1/3/6/12이다. 아래 표는 제품 shortlist 상한과 맞춘 500-candidate Recall@6와 MRR이다.
query/document prefix 또는 input type이 있는 모델은 두 역할을 분리했다.

### 데이터 provenance

| source | 역할 | 수 | 외부 전송 | 제약 |
|---|---|---:|---|---|
| `synthetic-live-meetings-22` | UPDATE/RETRACT/REAFFIRM/RESOLVE 개발 질의·gold | 14 | 허용된 개발 합성만 전송 | 외적 타당성 근거 아님 |
| `mixed-workspace.json` | 한국어 retrieval 질의·gold | 10 | 저장소 내 큐레이션 fixture만 전송 | 실제 조직 분포 아님 |
| TC39 notes | 공개 회의 distractor | 476 | 공개 문장만 전송 | 영어 domain shift가 큼 |
| frozen holdout A/B | 사용하지 않음 | 0 | 금지 | 미노출·미소진 유지 |
| 실제 HeyMoa 회의 | 사용하지 않음 | 0 | 금지 | 외부 전송 없음 |

| lane | 차원 | Recall@6 | MRR | 24 query + 500 document token | provider 시간 | 비용(USD) |
|---|---:|---:|---:|---:|---:|---:|
| PostgreSQL `pg_trgm` raw | - | 1.000 | 0.828 | 0 | 139 ms/24 query | provider 없음 |
| PostgreSQL `pg_trgm` + Kiwi | - | 1.000 | 0.833 | 0 | 115 ms/24 query | provider 없음 |
| PostgreSQL `pg_bigm` + Kiwi | - | 1.000 | 0.813 | 0 | 988 ms/24 query | provider 없음 |
| Kiwi + BM25 reference | - | 0.958 | 0.814 | 0 | local | provider 없음 |
| OpenAI small | 1,536 | 0.917 | 0.744 | 9,409 | 22.4 s | 0.000188 |
| OpenAI large | 3,072 | 0.958 | 0.812 | 9,409 | 33.6 s | 0.001223 |
| multilingual-E5-large | 1,024 | 1.000 | 0.858 | 11,694 | 18.4 s | 0.000117 |
| BGE-M3 | 1,024 | 1.000 | 0.797 | 10,622 | 16.7 s | 0.000106 |
| Qwen3-Embedding-8B | 4,096 | 1.000 | 0.861 | 10,064 | 62.7 s | 0.000101 |
| Gemini Embedding 001 | 3,072 | 1.000 | 0.819 | 8,893 | 44.3 s | 0.001334 |
| Voyage 4 Large | 1,024 | 1.000 | 0.837 | 8,373 | 11.5 s | 0.001005 |

가격은 2026-09-15 OpenRouter model catalog가 반환한 input-token 단가로 계산했다. 응답 시간은
5개 batch의 end-to-end wall clock이라 모델 계산뿐 아니라 router와 네트워크 대기도 포함한다.
7개 모델 모두 provider error 없이 끝났다. Embeddings 응답에는 cache hit/miss 필드가 없어서
cache 상태는 `NOT_REPORTED_BY_PROVIDER`로 기록하며, 두 번째 실행이 빨라졌다고 cache hit으로
추정하지 않는다.

## Hybrid 결과

RRF 상수 60으로 vector와 lexical rank를 합쳤다.

- OpenAI small + raw bigram: Recall@6 `0.917 → 1.000`, MRR `0.744 → 0.805`
- OpenAI large + raw bigram: Recall@6 `0.958 → 1.000`, MRR `0.812 → 0.828`
- E5 + Kiwi BM25 reference: Recall@6 `1.000 → 0.958`, MRR `0.858 → 0.867`
- BGE-M3 + lexical: Recall@6 `1.000`, MRR `0.797 → 0.821`
- Qwen/Gemini/Voyage는 이 corpus에서 lexical 결합 시 MRR이 하락했다.

결합은 항상 이득이라는 hypothesis가 기각됐다. 작은 OpenAI 모델의 누락은 lexical이 복구했지만,
이미 강한 vector lane에는 낮은 lexical 순위가 오히려 섞였다. 다음 단계에서는 무조건 RRF가 아니라
lane별 score calibration 또는 query router를 별도 실험해야 한다.

## Kiwi 실험

`kiwipiepy==0.23.2`를 제품 이미지에서 제외되는 benchmark dependency로 설치했다. 색인과 query가
같은 `KoreanLexicalAnalyzer`를 사용하고 반복 term을 제거하지 않는다. analyzer version은 Kiwi
버전, 품사 policy version, 사용자 사전 bytes SHA를 함께 갖는다.

원문 reference BM25는 Recall@6/MRR `0.917/0.687`, Kiwi reference BM25는 `0.958/0.814`였다.
형태소 분석이 순위를 개선한다는 신호는 확인했다. 단, 기본 Kiwi는 `APP-601`을 `APP/-/601`로
나눈다. 사용자 사전에 넣으면 하나의 NNP가 된다. `오류율`도 `오류/NNG + 율/XSN`로 나뉘는데
현재 pilot policy는 XSN을 제외한다. 사용자 사전과 품사 policy를 품질 검증 없이 제품 계약으로
확정하면 안 된다. [Kiwi API](https://bab2min.github.io/kiwipiepy/),
[공식 저장소](https://github.com/bab2min/kiwipiepy)

## 재현 계약

저장소 HEAD는 `e8da8dd6c34eb7e32ec888b89f6a8187ac6c45fb` 위의 미커밋 candidate다.
결과를 candidate bundle이나 승인된 실행으로 오해하지 않는다. 고정 입력·환경 지문은 다음과 같다.

| 항목 | SHA-256 또는 image ID |
|---|---|
| TC39 revision | `53a59ad71704e669d488a6b67baf940bfe2fe134` |
| `uv.lock` | `e2e32d3f3188c999d4aa485838943e191ff02807a14f777ce85d39f157677bb6` |
| Kiwi dictionary | `7e8192ca696c07fc1a4e101bda8334b0205e3c7d9bb6bd241a09fe0b092814bd` |
| pgvector image | `sha256:d2ef61f42ef767baa5a1475393303cc235bcd92febd9d7014eddb48b41f3bad0` |
| pg_bigm build image | `sha256:27dc0fe4044db8ff58e12619000e6f6d0f8afa688c62a98f065f62022b7598c7` |
| dense+hybrid raw metrics | `3222978438f8c6610038a15b04ee72c5bd072ee11fae2e5365c0ae4c58dea789` |
| PostgreSQL+pg_bigm raw metrics | `366c2a028d448d399333cce02998c445d5baadab7efac006a44e5a4588661b41` |
| 반복 실행 normalized metrics | `350b46c4fc3dfafa80cf599d8e6eefe9fc30866a6e7ace673caf9c2be3f355da` |

raw metrics는 `/tmp`에만 만들며 원문과 vector를 포함하지 않는다. PostgreSQL 결과는 latency를
제외하고 정규화한 두 반복 artifact의 SHA가 같았다. 임베딩 입력은 모델별 transform이 달라 각
`input_sha256`을 raw metrics에 기록한다.

```bash
rtk uv sync --group benchmarks
rtk uv run python -m scripts.run_app600_retrieval_pilot \
  --output /tmp/app600-retrieval-hybrid.json \
  --models openai-small openai-large multilingual-e5-large bge-m3 \
           qwen3-embedding-8b gemini-embedding-001 voyage-4-large

# 별도 tmpfs PostgreSQL의 실제 URL을 넣습니다.
rtk uv run python -m scripts.run_app600_postgres_pilot \
  --database-url postgresql://postgres:app600@127.0.0.1:PORT/app600 \
  --output /tmp/app600-retrieval-pgbigm.json --pg-bigm
```

첫 명령의 외부 호출은 공개·개발 corpus와 `OPENROUTER_API_KEY`가 있을 때만 허용한다. 실제 회의,
holdout, 미분류 dataset이면 실행하지 않는다. 두 번째 명령은 `pg_bigm`을 preload한 tmpfs
PostgreSQL 전용이다. RDS나 개발 공용 DB를 대상으로 실행하지 않는다.

## PostgreSQL/RDS 제약

tmpfs PostgreSQL `17.10`, `pg_trgm 1.6`, `pgvector 0.8.5`와 별도 PostgreSQL `17.11`,
`pg_bigm 1.2`에서 실행했다.

- `pg_trgm` raw는 GiST `Index Scan`을 사용했고 24 query/500 candidates가 139 ms였다.
- core `ts_rank_cd(simple)`는 GIN `Bitmap Index Scan`을 사용했지만 Recall@6가 raw `0`, Kiwi
  `0.042`였다. 이것은 BM25가 아니며 이 query 계약에서는 채택 근거가 없다.
- 현재 로컬 pgvector image에는 `pg_bigm`과 `bm25` access method가 없다. pg_bigm 1.2 공식
  소스를 PostgreSQL 17.11 이미지에 별도 빌드하고 `shared_preload_libraries=pg_bigm`으로 실제
  실행했다. RDS 문서에는 `pg_bigm`, `pg_trgm`, `pgvector`가 있지만 실제 minor version에서는
  `SHOW rds.extensions`를 배포 전에 확인해야 한다. `pg_search`는 RDS 목록에서 확인되지 않았다.
- pg_bigm은 `bigm_similarity()` top-K KNN이 아니라 `=%` threshold를 GIN으로 거르는 구조다.
  실제 plan에서도 top-K는 `Seq Scan + Sort`, threshold는 `Bitmap Index Scan`이었다. 전체 점수
  정렬은 24 query/500 rows에서 약 992 ms로 pg_trgm 139 ms보다 7.1배 느렸다.

[AWS RDS extension 표](https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-extensions.html),
[PostgreSQL text ranking](https://www.postgresql.org/docs/current/textsearch-controls.html),
[pg_bigm 공식 문서](https://github.com/pgbigm/pg_bigm/blob/master/docs/pg_bigm_en.md)

pgvector HNSW를 실제 DDL로 확인한 결과 `vector`는 최대 2,000차원, `halfvec`은 최대 4,000차원이다.
따라서 3,072차원 모델은 `halfvec` 또는 provider 차원 축소가 필요하고, Qwen 4,096차원 원본은
두 HNSW type에 모두 들어가지 않는다. exact scan용 `vector(4096)` 저장은 가능하다.

500행 실제 저장 측정:

| type | row bytes | table+TOAST | HNSW index | warm top-12 |
|---|---:|---:|---:|---:|
| `vector(1536)` | 6,148 | 4,251,648 B | 4,104,192 B | exact 1.36 ms / forced HNSW 0.35 ms |
| `halfvec(3072)` | 6,148 | 4,243,456 B | 4,104,192 B | exact 1.47 ms / forced HNSW 0.53 ms |
| `vector(4096)` | 16,388 | 8,658,944 B | 지원 안 함 | exact 3.45 ms |

500행에서는 planner가 exact scan을 골랐다. forced HNSW 수치는 index 연산 상한 확인용이며 운영
planner latency로 과장하지 않는다. [pgvector 공식 저장소](https://github.com/pgvector/pgvector)

## 비용 대비 산정식

월 총비용을 다음처럼 계산한다.

```text
embedding_api = (initial_document_tokens
               + changed_document_tokens
               + query_tokens) × model_input_price

database = table_GiB × storage_price
         + index_GiB × storage_price
         + backup_GiB × backup_price
         + incremental_instance_cpu_io

monthly_total = embedding_api + database + migration_backfill_amortization
```

품질 효율은 `monthly_total / (queries × Recall@6)`로 계산하고, 기준 lane보다 좋아진 경우에만
`incremental_monthly_cost / MRR_delta`를 추가한다. 이 pilot의 무과금 `pg_trgm + Kiwi` MRR
0.833을 기준으로 보면 순수 Qwen은 +0.0278, E5는 +0.0243이다. 24-query pilot 비용을 MRR
+0.01로 정규화하면 각각 약 `$0.000036`, `$0.000048`이다. E5+Kiwi reference는 +0.0338에
`$0.000117`, 즉 +0.01당 약 `$0.000035`지만 Recall@6가 0.958로 떨어져 hard gate를 통과하지
못한다. Qwen은 E5보다 MRR이 0.0035 높지만 provider 시간이 3.4배이고 4,096차원 원본 HNSW가
불가하다. RDS 단가는 region·instance·IOPS·보존기간과 운영 문서/query량이 없으므로 임의
숫자를 끼우지 않고 위 식의 입력으로 남긴다.

## 현재 판정과 다음 실험

현재 채택 판정은 `REQUEST_CHANGES`다.

1. 한국어 공개/비식별 hard negative를 늘리고 100/300/500에서 실제 난이도가 증가하도록 corpus를
   다시 구성한다.
2. `pg_trgm + Kiwi`를 무과금 baseline으로 고정하고 E5, Qwen, OpenAI small+lexical만 다음 round에
   남긴다. large/Gemini/Voyage는 이 pilot에서 비용 증가를 상쇄할 품질 이득이 없다.
3. 1,024/1,536/3,072 output dimension을 같은 모델 안에서 비교하고, pgvector exact/HNSW recall과
   latency를 최소 수천 행에서 재측정한다.
4. analyzer 사전·XSN 포함 여부·serial normalization을 ablation하고 한국어 원문 보존 rubric과
   별개로 retrieval 지표를 계산한다.
5. candidate bundle과 독립 design review가 끝나기 전 제품 smoke/holdout은 실행하지 않는다.
