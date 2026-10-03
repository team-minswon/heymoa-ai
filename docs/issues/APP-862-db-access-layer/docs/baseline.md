# 기준선 — 뜨거운 경로 쿼리

전환 전후를 **같은 합성 데이터 · 같은 인자**로 잰다. 쿼리별로 실행 계획이 쓴 색인(또는 순차 스캔)과 지연을 남긴다. 10단계가 전환 뒤 값을 아래에 붙이고, p95 가 나빠진 쿼리는 원문 SQL 로 되돌린다.

- 데이터: 회의 300 · 회의당 BATCH 단위 60(합 18,000) · 단위당 발화 3 · 회의당 명제 120(합 36,000) · 프로젝트 지식 815. 임베딩 1536차 난수, 본문은 단어 24개에서 뽑은 문장
- 실행: 로컬 Postgres 17(`pgvector/pgvector:pg17`), 마이그레이션 head, `ANALYZE` 뒤. 쿼리마다 워밍업 3회 + 30회, 쓰기는 매회 롤백
- 해석의 한계: 합성 본문의 어휘가 좁아 trigram 후보가 실제보다 많다(채팅 trigram 검색이 느린 이유로 짐작). 절대값이 아니라 **전후 차이와 쓰인 색인**을 본다

### 전환 전 (dev 006d8472)

| 쿼리 | 쓰인 색인 · 순차 스캔 | p50 ms | p95 ms |
|---|---|---|---|
| 채팅 trigram 검색 | ix_transcript_units_trgm | 128.74 | 129.50 |
| 채팅 벡터 검색 | ix_transcript_units_note | 2.01 | 2.29 |
| 명제 의미 검색 | ix_candidate_index_note | 1.94 | 2.23 |
| 명제 표면 검색 | ix_candidate_index_note | 2.90 | 2.93 |
| 실시간 측정 | ix_candidate_index_note, uq_transcript_units_batch_range | 1.70 | 1.73 |
| 실시간 관계 측정 | candidate_index_pkey, ix_candidate_index_note | 10.81 | 11.14 |
| 프로젝트 지식 측정(질의 50) | SeqScan:project_knowledge_index | 618.96 | 656.19 |
| 배치 잇기(쓰기) | uq_transcript_units_batch_range | 1.06 | 3.99 |
| 임베딩 대기 명제 | ix_candidate_index_embedding_pending | 0.28 | 0.31 |

반복 30회(워밍업 3), 회의 300 · 배치 18,000 · 명제 36,000 · 프로젝트 지식 815, Postgres 17 로컬 컨테이너
