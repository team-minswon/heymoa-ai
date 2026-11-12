> **조사 원본입니다.** 2026-11-12 에 조사 에이전트가 dev 브랜치의 커밋 본문 · 문서 · 작업 메모를 읽고 썼습니다. 사람이 검토하지는 않았습니다.
> 같은 날 독립 검증을 다섯 번 했습니다. 1차는 세 부록의 약 225행(발표에 쓰일 수치는 전부)을 출처와 맞대어 6건을 고쳤고, 2차는 1차가 다루지 않은 행 묶음 일곱(보드만 출처인 10-06 ~ 10-10 행, 로컬 관계 실험, 부하 시험, 요약 인계 문서, 09-20 ~ 09-25 작업 로그, 응답 녹음 객체 수, 작업 메모를 인용한 행) 146행을 전부 맞대어 13건을 고쳤습니다. 인용한 커밋 해시와 문서 경로가 실제로 있는지도 확인했습니다. 3차는 남아 있던 커밋 본문 · 문서 · 발행 보고서 출처 행 573개(실험 258, 지시문 230, 검색 85)를 전부 맞대어 약 90건을 고쳤습니다. 대부분 인용문 글자 · 날짜 · 커밋 귀속 · 출처 칸이고, 수치가 출처와 어긋난 것은 소수였습니다. 4차는 출처가 작업 메모 · 보드 · 로컬 폴더뿐이던 행 약 150개와 본문이 스스로 「확인 못 했다」고 적은 행을 출처 파일과 맞대어 16건을 고쳤습니다(수치가 어긋난 행은 없었고 날짜 1건, 인용 2건, 출처 칸 3건, 해소된 자기 진술 10건). 5차는 그 남은 항목을 코드 이력 · PR 본문 · docs 레포 · Linear · Grafana 로 다시 확인했습니다. 관계 프롬프트는 Jev 판정 요청이었음을 코드로 확인했고, APP-1450 측정은 PR #289 본문에서 찾았으며, APP-847 은 지금 운영 로그로 목표 충족을 확인했습니다. 측정된 적이 없는 것으로 확정된 것은 APP-423 · APP-1298 의 효과, APP-514 v3 대 v4 대조, APP-856 운영 단축 폭, `v071` 실행입니다(v071 은 09-17 QMSum 측정이 로컬에만 따로 있습니다). 지시문 부록의 「확인 못 한 것」 절에 남은 항목은 기록 자체가 없거나 이번 범위에서 열지 않은 것입니다.
> 관계 대상 검색 실험(relation pilot)의 날짜는 세 부록에서 09-15 ~ 19, 09-19, 9월 중순으로 다르게 적혀 있습니다. 보고서를 처음 넣은 커밋(`dc91eeae6`)과 본문의 결정 세션 날짜가 2026-09-17 이므로 09-17 로 읽어야 합니다.
> 수치는 출처에 적힌 값을 옮긴 것이고 다시 재지 않았습니다. 인용하기 전에 각 행의 출처를 확인해야 합니다.
> 「작업 메모」는 저장소 밖의 작업 기록을 가리키고, `fr-results` · `heymoa-experiments` 는 측정한 기기의 폴더입니다.
> 정리한 본문은 [report.md](report.md) 에 있습니다.

# heymoa-ai 조회·후보 선별 경로의 변천 (origin/dev, 2026-07-21 ~ 11-12)

읽기 전용 조사입니다. 수치는 전부 출처(커밋 본문·문서)에 적힌 값을 옮겼고, 제가 다시 재지 않았습니다.
경로는 모두 `origin/dev` 기준이며 `git -C heymoa-ai show origin/dev:<경로>` 로 읽습니다.

조회 경로는 네 갈래로 자랐습니다.

| 갈래 | 지금 모양 (origin/dev) | 합치는 법 |
|---|---|---|
| 실시간 분류 선별 (명제 shortlist) | `application/services/live/retrieval.py` — 표면형·식별자·의미·되살리기 4축, 12칸·1,500 토큰 | 가중 RRF, k=60, 가중치 전부 1.0 (`policies/live.yml`) |
| 실시간 관계 후보 | `application/services/live_link/relation_candidates.py` — 같은 창 + 가까운 안건 소속 + 검색 2개 | RRF 아님. 표준화 점수의 가중합 (`agendas.yml`) |
| 회의 뒤 분석 (프로젝트 대비·회의 간 연결) | `project_candidate_service.py`, `meeting_analysis/relations/meeting_links.py` | 프로젝트 대비는 표면형·의미 2축 `fuse_axes`, 회의 간 연결은 글자·의미·최근성 3축 `fused_score`(`relations/proposal_candidates.py` 의 `rank_prior_candidates`) — 둘 다 k=60 + 문턱 |
| 채팅·내부 검색 | 전사 `FusedTranscriptReader`(VECTOR+TRIGRAM), 명제 `ProposalSearchDao`, 지식·회의록 `InternalSearchService` | 레인 RRF + 질의 여럿 RRF(`fuse_lists`), 전부 k=60 |

## 1. 연대표

| 날짜 | 이슈·PR·커밋 | 무엇을 바꿨나 | 왜 | 결과 (수치·분모) | 출처 |
|---|---|---|---|---|---|
| 07-23 | ADR, `108d5510c` | 전사 임베딩을 MVP에 넣기로 결정 (기획 v2의 보류를 뒤집음). GraphRAG(neo4j)는 제외 유지 | 요약 인덱스와 벡터 검색은 대체재가 아니라 질문 유형이 갈림 ("지난주 회의 뭐 있었어?" 대 "결제 모듈 리팩터링 얘기 언제 나왔어?"). pgvector 확장은 0001에 이미 있어 비용이 작음 | 수치 없음. 되돌리는 조건 셋(도구 호출이 거의 없음 · 임베딩 비용 · `note_id IN` 필터 느려짐) | `docs/decisions/2026-07-23-embedding-in-mvp.md` |
| 07-23 | APP-78, #5 `b50815372` | 분석 그래프에 임베딩 노드를 병렬로. 청크는 시간순 약 500토큰·겹침 없음, 적재는 `note_id` 로 지우고 넣기. `transcript_embeddings` + HNSW(0003), `text-embedding-3-small` 1536차원 | 겹치면 같은 문장이 여러 청크에 들어가 상위 결과가 중복. HNSW 를 빈 표에 바로 만든 이유는 쌓인 뒤 빌드하면 락. 임베딩 실패·지연은 노드 안에서 삼켜 요약을 안 죽임 | 수치 없음 | 커밋 본문, `docs/issues/APP-78-transcript-embedding/decisions.md`, `migrations/versions/0003_*.py` |
| 07-23 | #6 `13d2db7fa` | 채팅 도구 `notes.list`·`notes.read`·`transcripts.search` 와 도구 루프 | server 가 호출자 워크스페이스를 몰라 경계를 ai 가 두 곳에서 검 | 수치 없음 | 커밋 본문 |
| 07-24 | APP-149, #20 `191bf3c5b` | 실물 임베딩 + pgvector 검색 품질 eval. 골든 워크스페이스(노트 6 + 밖 노트 1 + 질문 10) | 검색 정확도를 재는 자리가 없었음. integration 은 가짜 벡터, 챗봇 eval 은 `_FakeStore` 로 pgvector 를 우회해 청킹·임베딩·코사인이 깨져도 초록 | 기준선 **hit 8 / miss 2** (질문 10, top-1). 비율 하한 대신 질문별 기준(상쇄 방지). 밖 노트를 열면 top-1 을 뺏는 것까지 확인 | 커밋 본문, `docs/issues/APP-149-real-embedding-retrieval-eval/plan.md` |
| 07-26 | APP-150, #34 `28323d253` | ragas `Faithfulness`·`ResponseRelevancy` 로 답 품질 채점 | substring 매칭을 semantic 채점으로 | 골든셋 채점 2종은 APP-179 까지 skip | 커밋 본문 |
| 08-10 | APP-365, #113 `4191ce006` | 도구 왕복 계측, 직결 도구 병렬 호출, 호출별 실패 격리. `find_similar` 를 `SearchUnavailableError` 로 좁힘 | APP-319 의 Langfuse 299건 전수: 60~135초 턴은 전부 도구를 2~7번 돈 턴, 첫 토큰까지는 총 소요의 1~14% | **효과 미확인** — 골든셋에 `tools >= 4` 턴이 없어 도구 왕복이 전·후 둘 다 8. `mention_coverage` 1.000 → 1.000, chatbot eval 80 passed | 커밋 본문 |
| 08-26 | APP-452, #121 `651b0cf61` (실시간 분류기) | shortlist **v1 → v3**. v1(가중합 + kind·recent 쿼터 + cue 가산)을 버리고 3축 RRF: `RECENCY`(lastEvidenceSequence) · `KEYWORD`(Jaccard 와 양방향 3-gram containment 중 큰 값, 수제 계산) · `SEMANTIC`(in-process cosine, `VectorCache`). 12칸·1,500토큰, k=60 | 쿼터는 축이 아니라 자리 배분이었고, 가중합 상수 넷은 검증된 적 없으며 `lexical` 과 `containment` 가 상관돼 같은 것을 두 번 셈. cue 는 끌어올린 뒤 쓸 연산이 단일 호출에 없음 | 표본 `meetings-sessions-88` 층화 8세션·발화 1,578·cycle 628. 캐스케이드 → 단일 호출: link 호출 추정 38% 대 실측 66%, 생산 cycle 지연 1,822 → 3,658ms. 캐시 적중 71.7% (1,365,040 / 1,904,478). 조용한 실패 중 조회 관련 둘: "replay 가 임베딩을 안 넘김 → 의미 축이 한 번도 안 돎", "CLOSED 후보가 shortlist 칸을 점유 → 모델이 보는 후보가 절반"(20개 중 OPEN 10/CLOSED 10 에서 12칸을 골라 모델은 6개만 봄) | 커밋 본문, `docs/issues/APP-452-context-classifier/{spec.md,adopting-single-call.md}`, `651b0cf61` 의 `infrastructure/agent/live/inputs/retrieve.py` 주석 |
| 08-26 | 같은 PR, "trigram 레인과 인출 채널" | 채팅 전사 검색에 `pg_trgm` 레인 + `RetrievedHit.channels`. port 를 `TranscriptIndex.reindex`(쓰기) 와 `TranscriptSearch.find_similar`(읽기, 레인마다)로 가름. `FusedSearch` 가 레인 순위를 RRF 로. 점수 정규화 안 함. GIN 인덱스(0007). `%` 연산자 + 세션 문턱 | 전사 검색이 벡터 하나였음. "실험 레포의 실측": `pg_trgm` 이 수제 2-gram 을 +0.039~0.083 이김, 환언이 낮은 질의에서는 벡터도 −0.053 으로 이김, 짧은 용어에서 trigram 이 가장 셈(v66). `WHERE similarity() >= 문턱` 은 전수 계산이라 질의당 5초 | 처음엔 기본 축을 trigram 하나로 둠. 하이브리드는 `v071-axis3-hybrid` 가 사전등록만 되고 산출물이 없어(판정선 "trgm 대비 +5%p 미만이면 기각") 기본으로 안 켬 | 커밋 본문 |
| 08-26 | 같은 PR, "죽어 있던 trigram 레인과 근거 없는 기본 축" | `%%` → `%` 수정. 기본 축을 **의미 축 하나로 되돌림**. `RetrievalPolicy` → `TranscriptSearchPolicy`, `lanes` 기본값 삭제 | psycopg3 는 `%` 를 이스케이프하지 않아 매 질의가 `UndefinedFunction` — chat 전사 검색이 매번 `SearchUnavailableError` 였고 테스트가 없어 안 드러남. `(TRIGRAM,)` 은 회의 **안** shortlist 실측인데 회의 **간** 검색에 걸려 있었음 | 수치 없음 | 커밋 본문, `application/policies/retrieval.py` docstring |
| 08-26 | 같은 PR, 리뷰 회차 1·4·5 와 "임베딩 사용량과 cycle 단면 계측" | `VectorCache` 상한(`MAX_ENTRIES`), 짧은 임베딩 응답의 `_inflight` 누수 수정, **의미 축은 벡터 있는 후보끼리만**, 레인 하나 실패가 나머지를 안 버리게, 같은 내용 해시는 한 번만 임베딩, 임베딩 사용량 계측 | 벡터 없는 후보까지 세우면 0점이 순위를 받아 RRF 점수가 붙고 `SEMANTIC` 으로 표시됨. `asyncio.gather` 가 예외를 올려 축을 늘린 것이 실패 확률을 늘림 | 수치 없음 | 커밋 본문 |
| 08-27 | APP-482, #123 `9c74185cf` | 리트리버 `whole_note`·`note_index` → `scoped` 하나. 붙인 회의록을 먼저 채우고 모자란 만큼만 워크스페이스로 넓힘(`_scope_first`). 검색 1차 패스에도 워크스페이스 경계 | 한 번에 던지면 거리순 상한이 전역이라 사용자가 지목한 회의록이 통째로 밀림. `transcript_embeddings` 에 workspace 컬럼이 없어 SQL 이 `note_id in (...)` 하나로만 좁혀 1차 패스가 뚫려 있었음 | pytest 1,479건. 품질 수치 없음 | 커밋 본문 |
| 08-31 | 하네스 규칙 `5a948d72c` | `persistence.md` 임베딩 규율: 파생 색인, hot loop 밖 계산, 무벡터 항목 제외, **RRF 결합**, ANN | "검증 안 된 가중치 4개를 걷어낸 전례" | — | `harness/v005-2026-08-19/rules/persistence.md` |
| 08-31 | APP-514, #127 `e464a89d0` | shortlist **v3 → v4**. 재료를 snapshot 후보 전문에서 ai 자기 색인으로. 3축 = 표면형(`pg_trgm similarity`) · 의미(pgvector cosine) · 식별자(`evidence_sequences bigint[]` 의 최댓값). `transcript_units`(BATCH·CHUNK 한 표) · `candidate_index`(0009), 피드 소비 worker, 신선도 제외(`stale_excluded`), 수제 3-gram 과 `VectorCache` 삭제. 축 이름 `RECENCY·KEYWORD·SEMANTIC` → `SURFACE·SEMANTIC·IDENTIFIER`. 4번째 축 **되살리기**(`revival_place`, `REVIVAL_BATCHES = 5`)가 이때 들어옴 | 매 배치 snapshot 이 후보 전문을 재전송: cycle 고정비 3,788 token 중 1,920 (APP-497 실측, web 1,404발화·run 89건). 되살리기는 AMEND 로 본문이 바뀐 후보가 표면형·임베딩에 안 걸리는 것을 낳은 배치의 전사로 잡음. 상한 5 는 "없으면 축이 아니라 전역 재정렬" | 전·후 품질 대조 **없음** — pair 대조 실측은 "보류 — heymoa-app:local 이미지 필요". eval retrieval "회귀 없음". 검사 2,111 passed, codex 13회차·실결함 25건 | 커밋 본문, `docs/issues/APP-514-three-axis-retrieval/{plan.md,review.md,artifact.html}` |
| 08-31 | APP-517, #128 `2e307e5d1` | 게이트웨이 전환 전 기준선 | 전환 뒤 "전과 같은가" 를 대조할 값 | 분석 골든셋 68 passed·2 failed·16 skipped. 검색 질의 11개(hit 8·miss 2·경계 1) 기준선 그대로. live cycle 평균 2,435ms·최대 5,337ms (n=10), 모델 호출 평균 1,809ms, 캐시 읽기 81.9% (20,916 / 25,552), 임베딩 18회·평균 478ms·2,172 token | `docs/issues/APP-517-transition-baseline/report.md` |
| 09-01 | APP-520, #130 `49127b1ee` | 게이트웨이 정합. 검색 근거 블록을 이력 뒤로 옮긴 것은 **되돌림** | 접두사 안정(캐시) | 실시간 캐시 읽기 81.9% → 99.9% (호출 20건). 블록 이동은 채팅 골든셋이 세 번 다 기준선을 넘겨(실패가 늘어) 그 커밋만 되돌리니 기준선과 같아짐 | 커밋 본문 |
| 09-03 | APP-538, #137 `c4d87a9b3` | 전사 저장을 발화 행 표(`transcript_unit_segments`)와 단위 표로 가름. 후보 색인 12칸 → 7칸(0010·0011). 옛 임베딩 표 따라잡기 삭제 | 한 표가 다섯 역할을 겸함 | 수치 없음. 지표 이름 `shortlist_stale` → `shortlist_unindexed` | 커밋 본문 |
| 09-03 | APP-545, #143 `181c28669` | 선별·파생 정책을 application 으로(`services/live/retrieval.py`), 어휘 candidate → proposal | 서버 계약 모양이 domain·application 까지 들어와 있었음 | pair 실시간 4/4 | 커밋 본문 |
| 09-04 | APP-540, #146 `9d8372e7b` | 주기마다 모델에게 보인 선별 명제를 `live_context_attempts.record` 에 기록, `scripts/live_cycles.py` 가 지목 비율 계산 | 선별이 실제로 쓰였는지 되짚을 자료가 없었음 | pair 실측 안 함 | 커밋 본문 |
| 09-09 | APP-544 `f4ab8e894` | 전사 검색 히트를 한 줄로 접음. eval 의 hit 규칙을 카드 건수로 | 다른 회의의 히트와 붙지 않게 | 수치 없음 | 커밋 본문 |
| 09-09 | APP-461, #152 `532e8958c` | Agent 가 승인 항목·관계·근거·요약을 승인 버전을 유지하며 읽는 도구 | 근거 기록은 기능 설명뿐 | 수치 없음 | 커밋 본문 |
| 09-09~10 | APP-565, #154 `722c2b059`, `cc1669084` | 승인 지식 다단계 읽기 **GraphRetriever**(작업 → 결정 → 배경 이슈)와 예산 정책 `knowledge-graph.yml`. 종료 사유가 어느 상한(깊이·항목·관계·조회·시간)에 잘렸는지 말함 | 요청 깊이가 상한을 넘어도 거절 대신 상한까지 읽음(거절은 모델 재호출 왕복). 서버에 이어 읽기 커서가 없어 `hops=1` 로 읽고 잘리면 반으로 나눠 다시 읽되 조회 예산에 셈 | 예산 값은 "합성 사례로 검증한 초기값"(실측 없음) | 커밋 본문, `docs/issues/APP-565-graph-retriever/plan.md` |
| 09-14 | APP-569 `e9b7ea255` | 프로젝트 지식 색인(0016)과 후보 검색(`project_candidates.py`), `rank_fusion.py` 신설(`ranks_of`·`fused_score`). 표면형·의미 2축 + 문턱(`trigram_threshold` 0.1·`semantic_threshold` 0.3) + GraphRetriever 확장 | "두 검색이 같은 규칙을 쓴다" `live/retrieval.py` 의 순위 합을 옮김. 색인 측정은 질의 수와 무관하게 한 SQL (`unnest ... WITH ORDINALITY`) | 후보 검색 첫 측정(09-12, 진짜 임베딩 + pgvector, 프로젝트마다 무관 항목 12개): 기대 쌍 **20/20** 이 후보에 듦, 명제당 후보 1~5개. 판정: 충돌·대체 정밀도 13/13·재현율 9/9. 문서 스스로 "골든 셋이 작아 포화" 라고 적음 | `docs/issues/APP-569-post-meeting-judgment/plan.md` (커밋 본문은 비어 있음) |
| 09-15 | APP-600 retrieval pilot | lexical 4종 × dense 7모델 비교 (24질의, 후보 500, gold 24) | 선별 lane 과 임베딩 모델 선택 근거 | Recall@6 / MRR: `pg_trgm` raw 1.000/0.828, `pg_trgm`+Kiwi 1.000/0.833, `pg_bigm`+Kiwi 1.000/0.813 (7.1배 느림), OpenAI small 0.917/0.744, OpenAI large 0.958/0.812, E5-large 1.000/0.858, Qwen3-8B 1.000/0.861. RRF(k=60): small+bigram 0.917 → 1.000, **강한 dense 에 lexical 을 섞으면 MRR 하락**(Qwen·Gemini·Voyage) — "결합은 항상 이득" 기각. pgvector HNSW 는 `vector` 2,000차원·`halfvec` 4,000차원까지 | `docs/issues/APP-600-live-proposition-retrieval/retrieval-pilot-report.md` (distractor 476/500 이 영어라 외적 타당성 없다고 스스로 적음) |
| 09-15~19 | APP-600 relation pilot·실험 | 관계 대상 검색 14,192 조합(합성 11노트·명제 79·질의 35). 이후 일반 셋에서 재정렬·dense 실험 | 관계 후보가 최근순 8개 슬라이스뿐이었음 | hit@8 요인: 질의=확정 초안 본문 **+14.5pt**, 끝점 종류 필터 +3.8pt, 정방향 그래프 이웃 +3.0pt(RRF 에 섞으면 hit@1 −3pt), e5 대 openai-small +2.3pt, Kiwi trigram +1.1pt, RRF k ±0.2 · 종류별 예약 칸 −0.4pt(둘 다 「효과 없음」). 일반 셋: lexical 재정렬 넷 전부 음성, dense 는 후보 적중 25·28 → 35·41%(2회차, p=0.167)인데 간선 18·23 → 18·24 로 그대로. 순위 1 이 회수의 84% (74/88), 후보 상한 6 → 2 면 슬롯 23% 감소·회수 5% 손실 | `relation-pilot-report.md`, `decision-retrieval-structure.md`, `findings.md` |
| 09-29 | APP-600, #197 `b65308886` | 실시간 lane 운영(시도 로그·폴링 재처리·Jev 필터·관계 꺼짐). 선별 축 가중치 `surface/identifier/semantic/revival_weight`(전부 1.0)와 `rrf_k` 가 `live.yml` 정책으로. `fused_score` 가 `k`·`weights` 를 받음. (`REVIVAL_BATCHES` → 정책 `indexing.revival_batches` 는 이보다 앞선 09-01 APP-520 `49127b1ee` 에서 이미 옮겨짐) | "실제 회의 재생으로 재서 바꾸는 값" 이라 정책으로 뺌 | 실제 회의 12세션 재생 명제 −42% (12–0) — 이건 Jev 필터 효과이고 선별 축 효과가 아님. 가중치를 바꿔 잰 기록은 없음 | 커밋 본문, `infrastructure/policies/live.yml`, `application/policies/classification.py` |
| 09-29 | APP-767, #198 `d5240bd16` | `ix_candidate_index_hnsw`·`ix_candidate_index_trgm`·`ix_transcript_unit_segments_segment` 삭제(0021, `DROP INDEX CONCURRENTLY`) | `candidate_index` 는 늘 `note_id` 로 좁힌 뒤 회의 하나를 전수 계산해 GIN·HNSW 를 안 탐 | 운영 `idx_scan` 0, HNSW 44.7MB. 임베딩을 채울 때마다 그래프 갱신 비용만 치름 | `migrations/versions/0021_drop_unused_search_indexes.py` (커밋 본문은 비어 있음) |
| 09-30 | APP-766, #199 `d2f2e993d` | 모델 호출 동안 DB 연결을 안 쥠. 임베딩·판정 클라이언트를 한 벌로 | 연결 고갈 | 부하(관계 켬, 회의 100건): 풀 대기 타임아웃 0, 체감 지연 p95 36.6초 | 커밋 본문 |
| 10-01 | APP-817, #220 `d8bdda6a5`, #223 `f909af129` | GraphRetriever frontier 를 서버 max-frontier(20) 이하 조각으로 읽고 400 이면 반으로 | 시작 항목이 20을 넘으면 400 으로 프로젝트 맥락·채팅 지식 도구가 실패 | 수치 없음 | 커밋 본문 |
| 10-01~02 | APP-605/764, #237 `7e2c1a7b8` | 채팅 탐색 위임(오케스트레이터는 지도만, 탐색 worker 가 한 걸음씩). 전사 검색 축 **VECTOR → VECTOR+TRIGRAM RRF**. `fuse_lists`(질의 여럿을 RRF), 조각마다 후보 줄 하나(`pick_lines`), `proposals_search` | 표면 축은 이름·숫자·약어를 찾고, 임베딩이 밀린 회의도 찾아 "색인이 아직 없다" 로 끝나는 자리를 줄임. 통째로 실은 전사를 모델이 전부로 믿어 "없다" 고 답함. 조각을 통째로 실으면 대목 하나가 수백 자라 정답이 상한 밖으로 밀림 | 보류 셋 3회차 등급 4.56 → 4.92 (12-2), 근거 없는 주장 10% → 3%, 첫 표시 p95 12.8 → 3.5초, 턴 전체는 30~40초로 늘어남. **이 PR 에는 합친 축과 의미 축 하나를 따로 비교한 수치가 없음**(벤치마크 변수는 구조였고 검색은 양쪽 다 운영 정책). 유일한 분리 측정은 09-17 QMSum 영어(§4)이고 합친 쪽이 nDCG@12 −11.2% | 커밋 본문, `infrastructure/policies/retrieval.py` diff, `docs/decisions/2026-10-01-chat-delegates-to-explorers.md` |
| 10-02 | APP-601, #229 `32af993ad` | 회의 뒤 관계를 원장 초안을 이어받아 union-find 덩어리별로 다듬는 그래프로. 관계 차수 상한·요약 클러스터 경로 삭제 | 명제 전부를 한 호출에 넣던 방식의 한계 | 명제 356개 회의의 관계 0 → 41. 회의 뒤 호출 6~36회·29~139초 | 커밋 본문 |
| 10-03 | APP-847, #241 `35069b188` | 프로젝트 후보 점수 쿼리: 질의 벡터를 CTE 에서 한 번만 변환, `measure_eligible` 이 문턱 넘은 쌍만 반환 | 운영 회의 한 건이 265초로 한 판 기한 300초에 35초 차이. 명제 × 항목의 모든 쌍(35만)마다 33.4KB 벡터 문자열을 다시 파싱 — 시간의 84% (43초 / 51초) | 합성(항목 815·명제 430): 51.1초 → 5.1초, 동시 10개 406초 → 32초, 루프 지연 최대 9.2초 → 0.96초, 반환 행 350,450 → 13,640. 남은 최대 비용은 trigram `similarity()` 3.8초. 운영(10-29~11-12 Loki, 101건): p50 0.47초·p95 7.7초·최대 12.3초로 목표 20초 이하 | 커밋 본문, `docs/issues/APP-847-relations-latency/docs/measure.md`, Grafana Loki `프로젝트 대비 도착 항목 모음` |
| 10-03 | APP-856, #243 `fbde732b4` | RELATIONS 세 갈래 병렬화. `measure_eligible` 이 `candidate_index` 의 같은 id·revision·문장·모델 벡터를 재사용 | 셋의 합이던 시간을 가장 느린 갈래로 | 운영 단축 폭은 "배포 뒤 이 로그로 잽니다" 였으나 측정되지 않음 — 로그 코드가 10-06 APP-922 에서 삭제, docs spec 「확인하지 못했다」. 배포 전 기준선은 운영 run 265초(다듬기 전 52·다듬기 약 70·후보 모으기 117초) | 커밋 본문, docs `…/spec/APP-856/spec.md` 18~28·114행 |
| 10-03 | APP-846, #239 `8ad9e742a` | 끝난 APP-600 benchmarks 연구 코드·candidate 실험 장치 삭제 | 죽은 코드 | 테스트 7,624 → 5,702 | 커밋 본문 |
| 10-06 | APP-922, #255 `9559bdfe6` | 프로젝트 대비 = 주요 종류 + 점수 상위 40(`max_source_proposals`), 승인 지식 색인은 변경분만 읽음 | 판정 호출 입력이 회의 크기를 따라 커지지 않게 | 40 은 "잰 값이 아니고 재생으로 정합니다" | 커밋 본문, `meeting-analysis.yml` 주석 |
| 10-12 | APP-827, #268 `f10f380c4` | 회의 간 연결: 명제 → 앞선 명제(후보 → 검증. 이 커밋의 제품 후보는 글자 3-gram Jaccard 상위이고 RRF 는 벤치마크 쪽), 안건 → 앞선 안건(제목 임베딩 후보 → 묶음 판정). `benchmarks/meeting_links/retrieval.py` 는 trigram·임베딩 코사인·최근성 3축 RRF(k=60) + 문턱(`_MIN_TRGM` 0.05 · `_MIN_COSINE` 0.80) | e5 는 무관한 문장도 코사인이 0.7대라 문턱이 높음. 안건 후보를 3으로 자르면 이어진 쌍의 40% 를 놓침 | 재생(AMI 15회의, v3): 제품 강한 연결 13·틀림 8%, 화자 없음 17·틀림 18%, 실험 구현 11·틀림 18%. 약한 관계를 버린 뒤 호출 5.06 → 4.21 | 커밋 본문, `docs/issues/APP-827-cross-meeting-links/plan.md`, `application/policies/meeting_analysis.py` |
| 10-12 | APP-1054 `1f0a092dc` | 안건 색인 `agenda_index` + HNSW(0029). 안건을 쓸 때 `agendaId` 키로 제목 임베딩을 넣고 채팅 안건 검색 도구가 읽음 | `AGENDA` 가 명제에서 빠져 생긴 채팅 검색 공백을 메움. `candidate_index` 에 넣으면 그 표를 명제만 있다고 읽는 자리들에 안건 행이 섞임(docs spec APP-1054 76~81행) | — | `migrations/versions/0029_agenda_settle.py` |
| 10-16 | APP-924 `201012679` | 도착 명제마다 부르던 관계 판정(워커·판정자·큐·Jev 관계) 삭제. 회의당 thread 둘(안건 ∥ 관계)이 4묶음마다. 관계 후보 = 같은 창 새 명제 + 가까운 직전 안건 소속 + **가중합 검색 2개** | 도착마다 한 호출이라 과잉 생성이 곧 호출 예산 위반이었음. 값은 "병렬 트랙 실험(21회의)의 채택값" | 커밋 본문에 수치 없음 | 커밋 본문, `live_link/relation_candidates.py`, `policies/agendas.yml` |
| 10-20 | APP-1160, #277 `27fa73e25` | 챗봇 조회 경로: 순차 실행, 승인 지식·원본 명제 다중 홉(server v2), 탐색 종료 판단 전달, 일부 질의 실패 전달, 명제 검색의 **RRF 후보 풀(50)과 응답 수(20) 분리** | 앞 20개가 원본 조건에 안 맞고 뒤 40개가 유효하면 검색 결과가 0개(실제 도구·HTTP 대역 재현). 실패 안내가 같은 호출의 재시도를 권함 | 검사 5,220, pair 103. **실제 모델 품질 감사의 FAIL/PARTIAL/NOT_RUN 은 유지**, 품질 통과로 표시 안 함. 풀 50 은 "최적값이라고 확정하지 않음" | 커밋 본문, `docs/issues/APP-1160-retrieval-stopping/plan.md` 21단계 |
| 10-21 | APP-1271, #278 `ef22c8dee` | 실시간 관계 7종 복원. 관계 정책의 실제 종류 쌍을 검색 상한 **전에** 검사 | 종류가 안 맞는 후보가 검색 예산을 먹음. 관계를 하나로 좁히니 연결이 너무 적었음 | "실제 모델 품질의 새 측정값은 없습니다" | 커밋 본문 |
| 10-23 | APP-1367, #283 `67039a4a6` | 내부 검색 경로 넷(`/internal/v1/{transcripts,proposals,agendas,knowledge}/search`). `fuse_axes` 를 `rank_fusion.py` 로 뽑아 프로젝트 후보와 지식 검색이 공유. limit 기본 10·상한 30. 검색 불가는 424 | 외부 에이전트용. 5xx 는 Service Connect 가 태스크를 빼 채팅까지 빠짐. 같은 규칙이 두 벌이 되지 않게 | spec 에 실측 수치 없음 | 커밋 본문, `docs/issues/APP-1367-internal-search/plan.md` |
| 10-28 | APP-1462, #293 `86c9c1e68` | 회의록 항목 색인(0033)과 `/internal/v1/meeting-records/search`. 표면형·의미 2축 `fuse_axes`, 같은 노트·문장·모델의 명제 벡터 재사용. **ANN·trgm 인덱스를 만들지 않음** | 질의가 늘 `note_id IN (...)` 로 먼저 좁혀 ANN 을 안 탐. `candidate_index` 가 같은 모양에서 `idx_scan` 0 으로 지워진 전례(0021) | 예산 추정: 검색 DB 100ms(노트 수백·행 수천) — 계획값이고 실측 아님 | `docs/issues/APP-1462-meeting-record-index/plan.md` P4·P5 |
| 10-26 | APP-1297 `1fc794df3` | 영어 벤치마크 | — | 채팅 회수율 영어 0.694 · 한국어 0.714 (같은 코드) | 커밋 본문 |

## 2. RRF 자체의 변천

| 시점 | 어디 | 합치는 축 | k | 가중치 | 비고 |
|---|---|---|---|---|---|
| 08-26 이전 (v1) | 실시간 shortlist | RRF 아님. 가중합 + kind·recent 쿼터 + cue 가산 | — | 검증 안 된 상수 넷 | spec 이 버린 이유를 적음 |
| 08-26 APP-452 (v3) | `agent/live/inputs/retrieve.py` | RECENCY · KEYWORD(수제 Jaccard/3-gram) · SEMANTIC(in-process cosine) | 60 (`_RRF_K`, "관례값") | 없음 | `RRF(c) = Σ 1/(60 + rank)`, 동점은 `ordinal ASC`. 의미 축은 벡터 있는 후보만 |
| 08-26 APP-452 | 채팅 `FusedSearch` | VECTOR · TRIGRAM 레인 | 60 | 없음 | 조립만 되고 배포는 VECTOR 하나 |
| 08-31 APP-514 (v4) | 같은 파일 | SURFACE(pg_trgm) · SEMANTIC(pgvector) · IDENTIFIER(근거 sequence) + 되살리기(최근접 배치 5개) | 60 | 없음 | 축을 색인(SQL)이 재고 순위만 application 이 합침 |
| 09-14 APP-569 | `application/services/rank_fusion.py` 신설 | 프로젝트 후보: 표면형 · 의미 | 60 | 없음 | 문턱 0.1 / 0.3 중 하나라도 넘은 항목만 |
| 09-29 APP-600 | `live.yml` `retrieval` | 4축 그대로 | `rrf_k: 60` 정책 값 | 축별 `*_weight` 전부 1.0, 0 이면 그 축을 안 세움 | 표준 RRF → 가중 RRF 로 모양만 바뀜. 값이 바뀐 기록 없음 |
| 10-02 APP-605 | `fuse_lists`, `TRANSCRIPT_SEARCH` | 채팅 전사: VECTOR + TRIGRAM 배포. 질의 여럿의 결과도 RRF | 60 | 없음 | `trigram_threshold` 0.03 |
| 10-12 APP-827 | 회의 간 연결 | 제품(이 커밋): 글자 3-gram Jaccard 상위 N — RRF·문턱 없음. 벤치마크: trigram·코사인·최근성 RRF. 제품이 글자·의미·최근성 RRF + 문턱(0.1/0.3)이 된 것은 10-18 APP-604 `d44b14a75` | 60 | 없음 | |
| 10-16 APP-924 | 실시간 관계 후보 | **RRF 를 쓰지 않음.** 표준화한 의미 유사도 0.5 + 근거 위치 0.25 + 같은 창 가산 0.25 + 종류 가산(INSIGHT 0.5) | — | 가중합 | 하네스 규칙("축 결합은 RRF")과 다른 유일한 자리 |
| 10-23 APP-1367 | `fuse_axes` | 지식 검색 · 프로젝트 후보 공유 | 60 (모듈 상수) | 없음 | 빈 축은 순위에서 빠짐 |
| 10-28 APP-1462 | `fuse_axes` | 회의록 항목: 표면형 · 의미 | 60 | 없음 | |

- **k 는 처음부터 끝까지 60 입니다.** relation pilot 이 k ∈ {10, 30, 60} 을 격자로 재서 ±0.2pt "효과 없음" 으로 적은 것이 유일한 측정입니다.
- **빠지거나 대역이었던 축**: 수제 3-gram·Jaccard(APP-514 가 `pg_trgm` 으로 교체), `cue` 가산(v3 에서 삭제), in-process `VectorCache`(APP-514 가 DB 로 옮기며 삭제). 실험 하네스의 `SnapshotShortlistIndex` 는 `surface=0.0`·`semantic=None` 이라 APP-600 의 모든 회차가 4축이 아니라 식별자 축 하나로 돌았습니다(`findings.md` "선별 색인이 대역이다", `mistakes.md` 128번).
- **RRF 의 한계로 기록된 것** (`findings.md`, `decision-retrieval-structure.md`, 사용자 관찰 09-19): ① 정보가 0 인 레인도 한 표를 가짐 — lexical 두 레인이 전부 0점일 때 dense 1위 정답이 3위로 내려감, ② 점수 차를 버림(e5 0.8150 대 0.7961 이 1위 대 2위), ③ "아무것도 관련 없다" 를 못 냄. 처방(기권·점수 융합·문턱) 중 제품에 들어간 것은 문턱뿐입니다(프로젝트 후보·회의 간 연결).

## 3. 막힌 길·되돌린 것·지운 것

- **v1 가중합 + 쿼터 shortlist** — 상수 미검증, 두 항이 상관. v3 RRF 로 교체 (APP-452 spec).
- **캐스케이드(분류 → link 두 호출)** — link 호출 추정 38% 대 실측 66%, 지연 1,822 → 3,658ms. 단일 호출로.
- **채팅 기본 축 trigram 하나** — 회의 안 실측을 회의 간 검색에 적용한 근거 없는 기본값이었고 SQL 도 죽어 있었음. 같은 PR 에서 의미 축으로 되돌림.
- **6연산 discriminated union, evidence role 강제** — 모델이 한 분기에 고정, 멀쩡한 명제 467 중 17 손실. 제거.
- **`transcript_embeddings` 표** — `transcript_units` 로 복사 이관(APP-514). drop 은 배포 규약상 다음 배포로 분리.
- **`candidate_index` 의 HNSW·trgm GIN** — 만든 지 한 달 만에 삭제(APP-767). 회의 하나 전수 계산이라 안 탐.
- **검색 근거 블록을 이력 뒤로 옮기기** (APP-520) — 캐시는 안정됐지만 채팅 골든셋이 나빠져 되돌림.
- **관계 후보 lexical 재정렬 넷**(최근순·주제순·슬롯 24·종류 뒤 주제순) — 전부 우연 범위. 슬롯 24 는 후보 적중 17% → 14%. 회의 명제가 6~12개인데 8개를 고르는 구조라 고를 것이 없었음.
- **"회의 안에서는 검색을 뺀다"(갈래 A)** — 판정 불가. 상한 6 에 닿는 질문이 152개 중 3개(2%)라 이미 전부 보여주기에 가까움. 운영 회의(명제 75~139)는 안 잼.
- **dense(Kiwi+BM25+e5 RRF) 관계 검색** — 후보 적중은 오르는데 간선이 안 늘어 제품에 안 붙임.
- **의미 경계 배치(D3)** — 배치당 명제 수가 늘어 커버리지가 내려가는 방향(명제 1개 배치 74% → 4개 배치 31%).
- **`pg_bigm`, core FTS, Qwen 4,096차원** — `pg_bigm` 은 top-K 가 Seq Scan 이라 7.1배 느림, `ts_rank_cd(simple)` Recall@6 0~0.042, Qwen 은 HNSW 차원 상한 초과.
- **도착 명제마다 관계 판정 + Jev 관계 + 관계 차수 상한** — APP-601·APP-924 가 삭제.
- **명제 지도를 턴 앞에 싣기**(채팅) — 턴마다 회의 피드를 처음부터 읽어 10-02 에 지우고 `proposals_search` 로.
- **Adaptive-RAG 식 복잡도 분류기, text2Cypher, Neo4j** — 들이지 않음(APP-764 research, `.sticky/03-조회-최적화-방법론.md`).

## 4. 확인하지 못한 것 · 추정

- **확인**: `v071-axis3-hybrid` 는 끝내 돌지 않았습니다(옛 ontology 레포에 사전등록 yaml 뿐, 결과 폴더·`exp/v071` 태그 없음). 대신 09-17 에 배포 검색 코드를 QMSum 영어 질의 1,576개(발화 1건 = 1행, k=12, RRF k=60)로 잰 기록이 측정한 기기에만 있습니다: VECTOR 단독 nDCG@12 0.3515·R@12 0.1938, VECTOR+TRIGRAM 0.3123(−11.2%)·0.1719, trigram 단독 0.2390, BM25 0.2677(dev·docs 에는 없음). 10-02 의 VECTOR+TRIGRAM 전환은 이 결과를 인용하지 않았고 방향이 반대입니다. 한국어·조각 단위 조건의 축 분리 비교는 없습니다.
- **확인(`live.yml` 이력 기준)**: 실시간 선별의 4축 가중치는 한 번도 조정되지 않았습니다. `live.yml` 이력에 값 변경이 없고 "축별 가중치 튜닝 — 실측 영역" 으로만 남아 있습니다. `retrieval_scope`(batch 대 window+batch)도 "어느 쪽이 나은지는 모릅니다" 인 채 `window+batch` 입니다.
- **확인**: `rank_proposals`(live/retrieval.py)는 origin/dev 에서 부르는 곳이 없습니다(`git grep` 결과 정의 한 곳뿐). APP-924 가 관계 후보를 가중합으로 바꾸며 남은 것으로 보입니다.
- **측정된 적 없음(확정)**: APP-514 의 "기존 선별과의 대조 실측"(v3 대 v4). PR #127 본문이 「불가 — heymoa-app:local 이미지 없음」, artifact 가 「보류」, docs spec 성공 기준 둘(168·169행)이 미체크이고, 08-31 이후 dev·docs 에 이 대조를 다룬 문서·커밋이 없습니다. 같은 PR 이 v3 구현을 지워 병합 뒤 이중 실행도 불가능했습니다. Linear APP-514 는 API 에서 조회되지 않아 못 봤습니다.
- **확인**: 08-26 trigram 근거(+0.039~0.083, −0.053, v66)는 dev `docs/archive/ontology/NUMBERS.md` §5 에 값이 있고, 원자료는 측정한 기기의 옛 ontology 레포(`legacy/work/experiments/v41-2026-08-18-retrieval-and-drift.md`, `v66-2026-08-19-lane-short-terms.md`)에 있습니다.
- **확인**: APP-924 관계 후보 가중치(0.5/0.25/0.25, 검색 2개)의 실험 수치는 보드 `90-실시간-연결-APP-924/06-병렬-트랙-개선.md` 에 있습니다 — 21회의 정답 58쌍에서 운영 3축 @8 79%·@12 90%, 가중치 합으로 정답이 후보 안에 드는 비율 57→93%·후보 쌍 +56%. 보드는 가중치를 「의미 0.5·거리 0.25·인사이트 0.5·같은 창 0.25」 넷으로 적습니다.
- **APP-856 운영 단축 폭은 측정된 적 없음(확정)**: 지목한 로그(`회의 단계 시간`)는 10-06 APP-922 가 코드에서 지웠고, docs spec 구현 기록이 「이슈를 닫을 때까지 확인하지 못했다」고 적으며, Grafana 로그·지표는 10-29 이후만 남아 있습니다(14일 보존). **APP-847 은 지금 운영 값으로 확인**: Loki 10-29~11-12 `프로젝트 대비 도착 항목 모음` 101건 전부 성공, `elapsed_ms` p50 0.47초·p95 7.7초·최대 12.3초(측정 쌍 37.6만~38.0만인 회의가 12초대, 사고 회의는 35만 쌍에 117~257초). 목표 20초 이하 충족. 단 배포 직후가 아닌 5주 뒤 값이고 APP-856 임베딩 재사용 등 뒤 변경이 섞여 있습니다.
- **근거 기록 없음(커밋 본문이 빔)**: `cc1669084`(APP-565 후속), `e9b7ea255`(APP-569), `d4b7cecdd`(APP-595), `d44b14a75`(APP-604), `179e79dcf`(APP-929), `d5240bd16`(APP-767). APP-569·767 은 plan·마이그레이션 docstring 으로 대신 읽었습니다. 나머지 넷은 diff 로 읽었습니다: `cc1669084` 는 GraphRetriever 외에 붙인 범위 먼저 채우고 넓히는 `search_scope_first` 와, 질문 낱말 겹침이 0.5 아래면 코드가 전사 검색 5건을 미리 돌리는 `Corrective` 리트리버(10-02 `7e2c1a7b8` 에서 삭제)를 넣었습니다. `d44b14a75` 는 회의 간 명제 후보를 3축 `fused_score` + 문턱(0.1/0.3)으로 바꾸고 명제당 후보를 5 → 12 로 늘렸습니다. `d4b7cecdd`·`179e79dcf` 에는 제품 조회 변경이 없습니다.
- **읽고 확인한 것**: `docs/reports/chat/*` 아홉은 모두 「retrieval — 벡터 저장과 실물 인덱스가 없음」이라 검색 lane 을 재지 않습니다(10-01 둘은 운영 검색 조립을 썼으나 변수가 구조, 10-25 이후는 낱말 겹침 대역). `docs/reports/meeting_links/*` 는 10-12 정정 보고서가 10-06 의 연결당 틀림을 무효로 했고(정정값 운영 11%·AMI 22%), 안건 후보를 임베딩 상위 3으로 자르면 이어진 쌍의 40% 를 놓친다는 수치가 여기서 나옵니다. APP-1160 `review.md` 의 품질 감사는 성공 기준 12개 중 FAIL 1·NOT_RUN 1·한정 PASS 1·PARTIAL 9 입니다. `docs/archive/` 에는 `NUMBERS.md` §5 외 조회 수치가 없습니다. `docs/reports/live` 의 `rrf` 일치는 카세트 해시 우연 일치였습니다.
- **주의**: `.sticky/03-조회-최적화-방법론.md` 는 origin/dev 가 아니라 작업 트리의 초안입니다(PRO-56 후속, "반영 지시 대기"). 정해진 것으로 적힌 조회 모양(짧은 1~2홉 조회 이어 붙이기, 거르기 → 축별 RRF + 간선 강도·최근성 → 회의별 상한 → LIMIT k)은 계획이고 코드에 없습니다.
