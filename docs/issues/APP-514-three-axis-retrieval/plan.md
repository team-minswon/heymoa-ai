# 표준 단위 색인을 깔고, 그 위에서 3축 선별과 chunk 이관을 얹는 순서

- 이슈: [APP-514](https://linear.app/minswon/issue/APP-514)
- spec: docs `docs/app-514/three-axis-retrieval:projects/PRO-33-회의-중-맥락-연결/spec/APP-514/spec.md` @ `59e56e0`
  — **spec PR [#35](https://github.com/team-minswon/docs/pull/35) 미머지.** 구현 완료 시점에 머지하고 브랜치를 지운다
- 프로젝트 브랜치: `proj-33` ← `dev`
- APP 브랜치: `feat/app-514/three-axis-retrieval` ← `proj-33`
- 병합: APP → `proj-33`은 squash, `proj-33` → `dev`는 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## 합의된 구현 방식 (grill 확정)

사용자와 상호 리뷰로 확정한 셋이다. implementer는 이 모양을 바꾸지 않는다.

1. **식별자 축은 `evidence_sequences bigint[]` 정식 컬럼이다.** evidence 상세
   (segmentId·role)는 metadata jsonb에 두되, 질의 축인 sequence 배열만 빼서
   컬럼으로 올린다. jsonb 경로 질의는 기각 — spec의 「질의 축은 정식 컬럼」 규율.
   **GIN은 대응 질의가 없어 뺐다** — 이 축은 `max(unnest(...))`로 순위를 내는
   랭킹 축이라 인덱스가 도울 수 있는 모양이 아니고, 겹침(`&&`) 이진 판정으로
   바꾸면 순위가 사라진다. 합의의 본질은 "sequence를 질의 가능한 정식 컬럼으로"이고
   GIN은 그 미리보기의 디테일이었다 (`persistence.md`: 질의에 없는 조건으로
   인덱스를 만들지 않는다).
2. **BATCH 기록은 행 insert 동기 + 임베딩 비동기다.** apply 성공 직후 cycle
   안에서 embedding=NULL로 insert(~ms, 유실 없음 — chunk 스킵 판정의 전제)하고,
   임베딩은 warm 태스크가 채운다. 임베딩 전에도 trgm·식별자 축은 그 행을 쓰고,
   실패해도 cycle은 계속 돈다.
3. **피드 소비는 ACTIVE lane만, 별도 worker다.** `workers/live_dispatch.py`
   패턴의 독립 주기 worker가 progress의 ACTIVE 노트를 돌며 drain하고, 커서는
   `live_context_progress.feed_cursor`. 회의가 끝나면 그 노트의 후보 색인은
   동결된다 — 소비자(shortlist)가 없어지므로. dispatch tick 합류는 기각(실패
   격리 상실), 종료 후 계속 소비도 기각(소비자 없는 최신성).

   **동결 시점을 "마지막 operation까지는 소비"로 정밀화했다** (codex 1회차 P1).
   dispatch의 진행 조건(`watermark < boundary`)을 그대로 쓰면 마지막 apply로
   watermark가 boundary에 닿는 순간 그 회의가 피드 대상에서 빠져, **그 apply가 만든
   operation과 임베딩 대상이 영영 소비되지 않는다.** 선정은 `lane_status='ACTIVE'`와
   `NOT feed_stopped`로 하고, 동결(`feed_stopped`)은 셋이 모두 참일 때만 찍는다 —
   dispatch가 전사를 끝냈고, 더 받을 행이 없고, **임베딩이 없는 행도 안 남았다.**
   마지막 조건은 채운 개수가 아니라 남은 행 존재로 본다 — provider가 빈 응답을 정상으로
   돌려주면 0을 채우고도 NULL 행이 남는다. 취지(소비자 없는 최신성을 안 쫓는다)는
   그대로고 경계만 뒤로 밀렸다.

   **기존 행은 마이그레이션이 정지로 채운다.** 기본값 false를 그대로 두면 업그레이드가
   과거 회의 전체를 피드 대상으로 만들어 백필과 임베딩 재구매가 한꺼번에 터진다.
   비ACTIVE lane이거나 전사 처리를 마친 행은 0009가 `feed_stopped=true`로 세운다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 피드는 소비만 한다(APP-497 병합본을 서버 워크트리에서 직접 읽어 확인 — `since`/`limit`(기본 100·최대 500), 행별 불투명 cursor, `addedEvidenceRevision`). apply의 `shortlist` 신고·후보 재전송 소비는 무변경 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | cycle 고정비 3,788 중 1,920 token은 APP-497 본문의 실측(web 1,404발화, run 89건). 분석 lane 전사에 sequence가 없는 것은 `presentation/schemas/analysis.py`에서 확인(segment_id뿐) |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 마이그레이션은 alembic `migrations/versions`(최신 0008 → 이번 0009). ORM 행은 `persistence/search/rows.py`·`persistence/live_context/rows.py` 선례. chunk 소비자는 `application/services/transcript_indexing.py`(쓰기)와 `infrastructure/tools/transcripts.py`(읽기, port `TranscriptSearch`) 둘뿐. 배치 기록 지점은 `live_dispatch/execution.py`의 apply 성공 경로. 백그라운드 루프는 `workers/live_dispatch.py`의 tick 패턴 재사용 |
| 되돌리기 | 복구 비용은 얼마인가 | 단계마다 커밋 하나라 각각 revert 가능. 못 되돌리는 지점은 `transcript_embeddings` drop(6단계) 하나 — 그래서 이관 검증(5단계 초록) 뒤 마지막에 둔다 |
| 사람에게 물은 것 | spec의 열린 질문에 답이 났나 | 열린 질문 없음. 전건 DB 통일·chunk 이관 포함·metadata jsonb 전부 사용자가 이 세션에서 결정 |

### 구현 중 확인해 고친 것

| 무엇 | plan이 적었던 것 | 실제 |
|---|---|---|
| BATCH 행의 `candidate_ids` 출처 | apply 응답의 `candidateIds` | **그 필드는 계약에 없다.** `contracts/specs/openapi3-server.yml`의 apply 응답(`ApplyBody`)은 `runKey`·`payloadHash`·`status`·`appliedOperationCount`·`appliedSemanticUnitCount`·`appliedAt`뿐이다. 대신 피드가 revision마다 주는 `createdSequence`로 그 후보를 덮는 BATCH 행에 붙인다 — 서버가 매긴 정본 id라 CREATE로 태어난 후보까지 잡힌다 |
| warm 임베딩이 도는 자리 | 2단계의 별도 warm 경로 | 3단계 피드 worker가 두 표(NULL 임베딩 BATCH 행 + 새 후보)를 **한 pass에** 채운다. cycle 밖 백그라운드가 이미 하나 생기는데 fire-and-forget 태스크를 하나 더 두면 실패 격리 자리가 둘이 된다. 2단계만 있는 상태에서는 표면형·식별자 두 축으로 선다 — 4단계가 2·3을 모두 기다리는 이유가 그대로 이것이다 |
| 선별 축 이름 | (안 적음) | `SelectionChannel`이 `RECENCY·KEYWORD·SEMANTIC`에서 spec의 세 축 `SURFACE·SEMANTIC·IDENTIFIER`로 바뀐다. wire는 여전히 v1 vocabulary 셋만 받으므로 `WIRE_CHANNEL` 표만 고치고 계약은 안 건드린다. `shortlist_version`은 v3 → v4 |
| `VectorCache`의 운명 | (안 적음) | 후보 벡터의 in-process 캐시가 통째로 사라진다 — 후보 임베딩이 DB로 갔으므로 죽은 코드다. 남는 것은 질의 하나를 임베딩하는 `QueryVectors`뿐이다 |
| DB 없는 harness | (안 적음) | replay CLI·eval·`verify_live_context.py`는 피드도 DB도 없어 색인이 비고, 그러면 신선도 판정이 후보를 전부 뺀다. `tests/doubles/ports.py`의 `SnapshotShortlistIndex`가 snapshot을 색인처럼 보이게 해서 그 harness들이 계속 돈다. **대조 실측은 pair 환경에서만 참이다** |
| REAFFIRM 근거의 revision 조건 | (안 적음) | 등호가 아니라 `revision >=` 다. 한 페이지 안에서 CREATE 뒤 AMEND 가 오면 행은 이미 다음 revision 이라 등호로는 근거가 사라진다. **피드 행을 한 건씩 처리하는 대안은 기각** — 페이지당 최대 500 행이면 질의 수가 행 수에 비례해 `persistence.md`의 「한 작업 단위의 질의 수는 상수」를 어긴다. 근거는 revision 이 아니라 후보에 붙고 식별자 축이 읽는 것은 그 합집합이라, 병합이 의미상으로도 맞다 |
| 커버리지 판정의 재료 | sequence 연속성 | **전사 `segment_id` 포함 관계.** sequence 로는 전사의 끝을 못 보고(꼬리 배치 기록이 실패해도 남은 구간은 1 부터 이어진다), 분석 lane 의 전사에는 sequence 자체가 없다. 부르는 쪽이 덮여야 할 id 목록을 준다 |
| `measure` 가 내는 범위 | 열린 후보만 | **닫힌 후보도 낸다.** 여기서 거르면 "색인이 모른다" 와 "색인이 닫힌 것으로 안다" 가 구분이 안 돼, 색인이 앞선 것을 피드 지연으로 오진한다. 순위에서 빼는 것은 `retrieve` 가 하고 `stale_excluded` 에는 안 센다 |
| 피드 실패의 갈래 | (안 적음) | `except Exception` 하나로 접으면 인증·계약 위반이 5초마다 같은 요청을 영원히 되풀이한다. `contracts.md` 갈래대로 인증 → lane `BLOCKED_AUTH`, 404 → `STOPPED_NOT_FOUND`, **계약 위반 → lane `BLOCKED_CONTRACT`**, 일시 실패만 재시도. 계약 위반에 피드만 멈추는 판을 한 번 거쳤다가 되돌렸다 — 그 회의의 후보가 색인에 안 쌓이는데 cycle 은 계속 돌아서, 낡은 색인으로 고른 shortlist 가 신선도 제외와 CREATE 중복을 조용히 쌓는다 |
| 커버리지와 임베딩 | (안 적음) | 커버리지 SQL이 `embedding IS NOT NULL` 까지 본다. BATCH 행은 임베딩 없이 먼저 서는데, 그 상태로 커터를 건너뛰면 벡터 lane이 `embedding IS NOT NULL` 로 걸러 그 회의가 의미 검색에서 통째로 빈다 |
| `transcript_embeddings` 폐기 시점 | 6단계에서 drop (같은 PR 마지막 커밋) | **이 배포에 안 넣는다.** `deploy.sh`가 마이그레이션을 컨테이너 교체보다 먼저 돌려서, 같은 배포에서 지우면 아직 도는 옛 앱이 `UndefinedTable`로 죽고 롤백도 못 산다 (`deploy/README.md`의 「파괴적 마이그레이션은 두 배포로 분리」). 코드는 이미 이 표를 안 읽으므로 한 릴리스 동안 남아 있기만 하고, **drop은 이 판이 운영에 올라간 뒤 후속 이슈**다. spec의 「같은 PR의 마지막 커밋」과 달라진 지점이다 |
| 배포 교체 창의 legacy 쓰기 | 마이그레이션 복사 한 번 | **기동 델타 복사를 더한다.** `deploy.sh` 가 마이그레이션을 컨테이너 교체보다 먼저 돌리므로, 복사가 끝난 뒤에도 옛 컨테이너가 교체될 때까지 옛 표에 계속 쓰고 그 행은 새 표에 영영 안 온다. 기동마다 `created_at` 을 견줘 옛 표가 더 최근인 회의만 갈아끼운다 — 새 앱이 이미 다시 자른 회의는 안 건드린다. **마이그레이션과 SQL 을 공유하지 않는다**: 마이그레이션은 그 revision 시점 모양으로 얼어 있어야 하고 앱 코드는 계속 바뀐다 (0008 의 「코드 enum 을 import 하지 않는다」와 같은 이유) |
| 커버리지 판정의 최종형 | 「BATCH 행 존재」 | **집합 동등 + 임베딩 완비 둘로 끝냅니다.** 같은 판정에 조건이 세 번 붙었습니다 — 연속성(1차) → segment 포함 + 임베딩(2차) → 전사 축소 잔존(3차). 조건을 하나 더 얹는 대신 스펙 그대로의 문장으로 접었습니다: `BATCH 행들의 segment_ids 합집합 == 지금 전사의 segment_id 집합` AND `모든 BATCH embedding IS NOT NULL`. 부분집합(구멍·꼬리)도 상위집합(재분석으로 짧아진 전사)도 거짓이라 커터가 전량을 자릅니다 |
| 의미 축의 배치 되살리기 | 「비슷한 과거 배치의 candidate_ids 를 되살리는 경로 포함」(spec) | 안 만들어져 있었습니다 — `transcript_units.candidate_ids` 가 쓰이기만 하고 안 읽혔습니다. 질의 임베딩 대 BATCH 임베딩 상위 `REVIVAL_BATCHES` 개에서 `candidate_ids` 를 펼쳐 네 번째 순위 목록을 만들고 RRF 에 넣습니다. **`SelectionChannel` 어휘는 안 늘립니다** — 의미 축의 하위 경로입니다. AMEND 로 본문이 달라져 표면형·의미 축에 안 걸리는 후보가 여기서 돌아옵니다 |
| 임베딩의 결정적 실패 | (안 적음) | provider 가 결정적으로 거절하는 행(초장문 등) 하나가 있으면 "NULL 임베딩 없음" 동결 조건이 영영 안 서고 매 주기 유료 호출이 나갑니다. 실패를 갈라서 재시도 가능(연결·타임아웃·408·429·5xx)만 다음 주기로 넘기고, 결정적 거절은 그 행을 `metadata.embedding_abandoned` 로 포기 표식합니다. **묶음이 거절당하면 한 줄씩 다시 물어 원인만** 포기합니다 — 멀쩡한 행까지 버리면 그 회의의 의미 축이 통째로 사라집니다. 포기 행은 재시도·동결 판정에서 빠지되 **커버리지에서는 미완**이라 커터가 전량을 자릅니다 |
| 포기 표식의 수명 | (안 적음) | **본문이 바뀌면 지웁니다.** 초장문으로 거절당한 후보가 정상 길이로 AMEND 돼도 표식이 남으면 재시도 대상에서 영구히 빠져 그 후보가 의미 축에 영영 안 섭니다. upsert 가 임베딩을 비우는 그 자리에서 표식도 같이 초기화합니다 — 본문이 그대로면 지키므로 같은 입력에 유료 호출이 다시 안 나갑니다 |
| 피드 행의 대상·revision 대조 | (안 적음) | AMEND 가 대상 A 를 가리키는데 후보 B 의 revision 이 실려 와도 처리되고 커서가 앞섰습니다. 여러 후보를 건드리는 것은 RESOLVE 뿐이므로(질문을 닫는 revision 뒤에 결과 후보들), 그 외 operation 은 모든 revision 의 `candidateId` 가 행의 `candidateId` 와 같아야 합니다 |
| 임베딩 인증 실패의 갈래 | (안 적음) | **포기 대상은 "그 외 4xx 전부" 가 아니라 인증을 뺀 결정적 4xx 다.** 결정적 실패를 가르라는 지시(위 「임베딩의 결정적 실패」)의 경계를 그대로 받으면 401·403 이 포기로 들어가는데, 인증은 입력 탓이 아니라 자격 증명 탓이라 키를 고쳐도 그 행이 재시도 대상에서 영구히 빠진다. `is_llm_auth_failure` 에 걸리는 것은 `LiveAuthError` 로 올려 피드의 인증 갈래(lane `BLOCKED_AUTH`)로 접는다 — 같은 LLM 자격 증명이라 dispatch 의 처방과 같고, 재기동으로 lane 이 같이 되살아난다 |
| 후보 근거의 upsert | 대입 | **합집합 병합이다.** 새 revision 이 그 시점의 근거만 싣고 오면 대입은 앞서 쌓인 것을 지워, 색인이 서버의 누적 원장보다 후퇴하고 식별자 축이 그 후보를 실제보다 오래된 것으로 잰다. sequence 배열은 중복 없는 합집합, `evidence` jsonb 는 아직 없는 sequence 만 골라 잇는다 — REAFFIRM 의 `add_evidence` 와 겹쳐도 두 벌이 안 된다 |
| RESOLVE 의 종결 불변식 | (안 적음) | 위 「피드 행의 대상·revision 대조」가 RESOLVE 를 통째로 면제해서, 종결 revision 이 빠지거나 남의 후보가 첫 자리에 실려 와도 통과했다. 계약이 「질문을 닫는 revision 뒤에 결과 후보 revision 들」이라고 못박으므로 첫 revision 은 대상 후보이고 `CLOSED`·`RESOLVED` 여야 한다. 안 그러면 답을 얻은 질문이 색인에서 열린 채로 남아 결과 후보와 나란히 shortlist 에 선다 |
| 후보-배치 연결의 방향 | 피드가 `createdSequence` 로 잇는다(위 첫 줄) | **양쪽에서 잇는다.** apply 와 배치 삽입 사이에 피드 tick 이 끼면 이을 배치가 아직 없어 `_LINK_BATCH` 가 0행을 갱신하고 커서만 앞서서, 뒤에 삽입된 배치는 `candidate_ids` 가 빈 채로 굳는다 — 그 후보는 되살리기 축에 영영 안 걸린다. 삽입 트랜잭션에서도 `created_sequence` 가 그 구간에 드는 색인된 후보를 채워, 어느 쪽이 늦게 오든 남은 쪽이 연결을 완성한다. 질의 수는 삽입 트랜잭션 안 상수 하나 |
| 늦은 배치와 분석 정본 | 「live 로 돈 회의(BATCH 행 존재)는 커터 스킵」 | 반대 방향도 막아야 한다. 분석 Job 이 CHUNK 로 교체한 뒤 늦은 apply 가 BATCH 를 넣으면 그 노트의 전사가 두 벌 검색된다. 삽입을 `INSERT ... SELECT ... WHERE NOT EXISTS (CHUNK)` 로 바꿔 **잠금 없이 의미로 직렬화**한다 — 분석 단계로 넘어간 회의에는 배치의 소비자가 없다(되살리기는 live 전용, 검색은 CHUNK 가 전량 커버). 밀린 기록은 `record_batch` 가 거짓으로 답하고, 실패가 아니라 사유라 `unit_record_error_type` 으로 안 센다 |
| 피드 주기 계측 | 성공·건수 | **소요를 같이 낸다.** 회의를 차례로 도는 자리라 왕복 하나가 길어지면 나머지가 통째로 밀리는데 건수는 그대로다. `FeedTickReport.elapsed_ms` → observer 의 `heymoa.candidate_feed.tick.duration` histogram 과 주기 한 줄이고, 시계는 dispatch 와 같게 주입받는다. 주기 줄은 활동이 있을 때만 낸다(5초 주기라 빈 줄이 하루 17,000 개) |
| 복사본을 가리는 표식 | (안 적음) | **`metadata.legacy` 를 단다.** 교체 창 델타는 옛 표를 출발점으로 삼아, 옛 앱이 빈 전사로 다시 색인해 legacy 행이 통째로 사라진 회의를 못 본다 — 그 회의는 새 표에 옛 본문만 남는다. 역방향으로 걷어내려면 새 앱이 자른 조각과 구분되는 자리가 있어야 하는데, **`segment_ids` 가 빈 것으로는 못 가른다**: `reindex` 도 빈 배열로 쓴다(분석 lane 에는 sequence·segment 연결이 없다). 그것으로 지웠으면 옛 표에 없는 새 노트의 검색이 기동마다 사라졌다 |
| 잠금과 가시성 검사 | 「NOT EXISTS 로 직렬화」(위 줄) | 가시성 검사만으로는 부족하다. `reindex` 의 DELETE~커밋 사이는 아직 안 보여서 그때 들어온 배치가 통과한다. 삽입도 **`reindex` 와 같은 per-note advisory xact lock** 을 잡는다 — 커터는 회의당 한 번, 기록은 shield 1초 안의 ~ms 삽입이라 경합 비용이 사실상 없다 |
| 배치 행의 시각 | (안 적음) | snapshot 발화의 `startedAtMs` 를 **받아서 버리고 있었다.** 그 배치가 검색에 걸리면 시각이 없어 `[00:00]` 으로 보인다. DTO 로 옮겨 배치 기록이 구간 첫 발화 시각을 `metadata.start_ms` 에 남긴다. wire 에 시각이 실제로 오므로 조회의 `COALESCE(0)` 는 그대로 둔다 |
| 세 축의 질의 수 | 「3축 SQL 결과(port 주입)」 | 축마다 질의를 나누지 않고 **한 질의**가 셋을 다 잰다. 회의 하나의 열린 후보는 100 남짓이라 `note_id`로 좁힌 뒤에는 전수 계산이 색인보다 빠르고, cycle 안 왕복은 회의 수와 무관하게 하나여야 한다(`persistence.md` 질의 규율) |

## 질의 목록과 예산

merge로 들어온 `persistence.md`의 「설계는 질의에서 시작합니다」에 맞춰 뒤늦게 적습니다.
볼륨은 APP-497 실측(web 1,404발화 회의)에서 잡았습니다 — 회의 하나가 후보 76개·배치
~200개, 활성 회의는 동시 5개(`SAFE_LIVE_CONCURRENCY`)까지입니다.

| 누가 | 무엇을 | 얼마나 자주 | 예산 | 무엇을 타나 |
|---|---|---|---|---|
| `retrieve` node | 열린 후보의 세 축 (`_MEASURE`) | 배치마다 (회의당 ~15초) | cycle 8초 안 · 회의당 **질의 하나** | `ix_candidate_index_note`로 좁히고 전수 계산. 열린 후보 100 남짓이라 색인보다 빠릅니다 |
| `execution` | BATCH 행 insert | apply 성공마다 | ~ms, cycle 안 | `uq_transcript_units_batch_range` (ON CONFLICT) |
| 피드 worker | 활성 회의 목록 | 5초마다 1회 | 회의 수와 무관하게 상수 | `ix_live_context_progress_feed` |
| 피드 worker | 후보 upsert + 배치 연결 | drain 페이지마다 | 묶음 executemany 2회 | PK · `ix_transcript_units_range` |
| 피드 worker | NULL 임베딩 채우기 | 회의마다 5초에 1회 | 회의당 ≤64건, cycle 밖 | `ix_candidate_index_note` · `ix_transcript_units_note` |
| `transcripts` tool | 회의 간 chunk 검색 | 채팅 턴마다 | 사람이 기다리는 경로 | `ix_transcript_units_trgm` · `ix_transcript_units_hnsw` |
| `transcript_indexing` | 실시간 커버리지 판정 (segment_id 포함 관계) | 회의 종료 분석마다 1회 | 회의당 질의 하나 | `ix_transcript_units_note` |

이 표에 없는 인덱스는 만들지 않습니다. `evidence_sequences`의 GIN이 그래서 빠졌습니다
(합의된 구현 방식 1항).

## 무엇을 건드리나

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `migrations/versions/0009_*.py` | (신규) | 기존 progress 행의 `feed_stopped` 초기화(소비자 없는 회의는 정지)와 `transcript_units`(표준 단위: note_id·kind·segment_ids·from/to_sequence?·text·embedding·candidate_ids·metadata jsonb, trgm GIN + pgvector HNSW)와 `candidate_index`(candidate_id·revision·kind·status·content·evidence jsonb·embedding·metadata) 생성, `live_context_progress`에 `feed_cursor`·`feed_stopped` 추가, `transcript_embeddings` 행 복사 이관(kind=CHUNK, segment_ids 빈 배열). 교체 창 델타는 `persistence/search/legacy.py`가 기동에서 따라잡는다. **복사 시간은 옛 표 규모에 비례한다** — 현 운영 규모에서 수용 |
| `src/heymoa/application/interfaces/` | `transcript_search.py`에 `TranscriptIndex`·`TranscriptSearch` port | 표준 단위 저장·검색 port와 후보 색인 port 추가. 부르는 쪽이 실제로 쓰는 메서드만 |
| `src/heymoa/infrastructure/persistence/search/` | `rows.py`·`index.py` — `transcript_embeddings` 전용 | 표준 단위·후보 색인 행과 어댑터. trgm `similarity`·cosine·sequence 범위 질의가 여기 산다 |
| `src/heymoa/application/services/live_dispatch/execution.py` | apply 성공 후 terminal 처리만 | 성공 경로에서 BATCH 단위 기록을 port로 위임(원문·segment_ids). 임베딩과 `candidate_ids`는 피드 worker가 뒤에서 채운다 — 실패해도 cycle은 계속 |
| `src/heymoa/infrastructure/workers/` | `live_dispatch.py` tick 루프 | 같은 패턴의 피드 소비 worker 추가 — drain 규칙(마지막 cursor → since, limit 미만이면 완료), 커서는 progress의 `feed_cursor`, 비어 있으면 백필. 같은 pass에서 NULL 임베딩을 채우고 `createdSequence`로 BATCH 행에 후보를 잇는다 |
| `src/heymoa/infrastructure/server/` | `live_context.py`가 snapshot·segments·apply | 피드 GET 어댑터 추가 (`context-candidate-operations`) |
| `src/heymoa/infrastructure/agent/live/inputs/retrieve.py` | RRF(수제 3-gram + in-process cosine), snapshot 후보 전문이 재료 | 3축 SQL 결과(port 주입)의 순위를 RRF로 합치는 판으로 교체. 신선도(snapshot revision > 색인 revision → 제외) + 제외 건수 지표. 수제 3-gram 함수 삭제 |
| `src/heymoa/application/services/transcript_indexing.py` · `infrastructure/tools/transcripts.py` | 500토큰 커터 → `transcript_embeddings` 쓰고 읽음 | 표준 단위 테이블에 CHUNK로 쓰고 읽음. live로 돈 회의(BATCH 행 존재)는 커터 스킵 |

배치 판정: port는 `application/interfaces`, SQL은 `persistence`, 피드 HTTP는 `infrastructure/server`, 선별 정책은 지금 자리(`agent/live/inputs`)에 남되 재료를 port로 받는다. `agent → tools → external` 계약과 무관한 경로라 lint-imports에 안 걸린다 — 걸리면 배치가 틀린 것이다.

## 순서

```mermaid
flowchart LR
    M1["1 마이그레이션<br/>단위·후보 테이블 + 복사 이관"] --> B2["2 BATCH 기록"]
    M1 --> F3["3 피드 소비<br/>후보 색인"]
    B2 --> R4["4 3축 선별 교체<br/>+ 신선도"]
    F3 --> R4
    B2 --> C5["5 chunk 이관<br/>(BATCH 스킵 판정이 2에 의존)"]
    C5 --> D6["6 옛 테이블 폐기<br/>(유일한 비가역)"]
    R4 --> D6
```

2와 3은 1 뒤에 병렬 가능하고, 4는 둘 다를 기다린다. 6은 5의 검증(기존 tool
테스트 초록)과 4의 대조 실측이 끝난 뒤다.

### 1. 마이그레이션과 행 — 표준 단위·후보 색인 테이블

- 바꾸는 것: 0009 마이그레이션, `persistence/search/rows.py`에 두 행 추가, 기존 `transcript_embeddings` 복사 이관, progress `feed_cursor`
- 검증: `uv run pytest tests/integration/test_migrations.py` (통합 DB 필요 없으면 단위의 스키마 대조 테스트) + `uv run pytest tests/unit -q`
- 되돌리기: downgrade 있음. 이 시점엔 아무도 새 테이블을 안 읽는다

### 2. BATCH 단위 기록 — apply 성공이 남긴다

- 바꾸는 것: 단위 저장 port + 어댑터, `execution.py` 성공 경로에서 기록, warm 임베딩 경로
- 검증: `uv run pytest tests/unit/application/live/dispatch tests/unit/infrastructure` — 기록 실패가 cycle을 못 죽이는 경로 포함
- 되돌리기: 이 커밋만 revert하면 기록만 사라진다

### 3. 피드 소비와 후보 색인

- 바꾸는 것: 피드 GET 어댑터, 소비 worker, 후보 upsert, 커서 영속·백필
- 검증: `uv run pytest tests/unit -k "feed or candidate_index" 없으면 해당 신규 테스트 경로` — drain 규칙·백필·중복 REAFFIRM 멱등이 각각 테스트
- 되돌리기: worker 배선만 끊으면 된다. 색인 행은 남아도 무해

### 4. 3축 선별 교체와 신선도

- 바꾸는 것: `retrieve.py` — SQL 3축 RRF, 신선도 제외 + 지표, 수제 3-gram 삭제
- 검증: `uv run pytest tests/unit/infrastructure/agent/live` + 기존 선별과의 대조 실측(같은 snapshot 입력에 두 판을 돌려 겹침 기록 — pair 환경에서)
- 되돌리기: **이 커밋만 revert하면 기존 2축으로 복귀.** 색인은 부가물

### 5. chunk 이관 — 쓰는 쪽과 읽는 쪽

- 바꾸는 것: `transcript_indexing`이 표준 테이블에 CHUNK 기록(BATCH 행 있으면 커터 스킵), `transcripts` tool 조회 전환
- 검증: `uv run pytest tests/unit/infrastructure/tools/test_transcripts.py 등 tool 기존 테스트` — 기존 테스트가 초록이어야 이관 성립
- 되돌리기: tool 조회 전환 커밋만 revert하면 옛 테이블로 복귀 (6단계 전이라 테이블이 아직 있다)

### 6. `transcript_embeddings` 참조 제거 (drop은 다음 배포)

- 바꾸는 것: ORM 행과 남은 참조 제거. **drop 마이그레이션은 이 브랜치에 안 넣는다**
- 검증: `grep -rn transcript_embeddings src/` 0건 + 검사 넷 전체
- 되돌리기: 전부 되돌릴 수 있다. 표가 그대로 남아 있어서다

## 마지막 관문

PR 전에 검증 전문을 한 번 통째로: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

`heymoa-app:local` 이미지가 있으면 `uv run pytest -m "pair and not eval"` — 3축 선별의 apply 통과와 대조 실측이 여기서만 끝까지 돈다. 없으면 PR에 적는다.

## 실패 경로 — tester가 깨뜨려 볼 것

- BATCH insert·임베딩 실패에도 cycle이 계속 도는가 (기록은 부가물이다)
- 피드 5xx 가 worker 안에서 격리되고 dispatch tick 에 안 번지는가. **계약 위반은 반대로
  lane 을 세워야 한다** — 색인이 안 쌓이는 채로 분류가 계속 돌면 안 된다
- 단위 기록이 cycle deadline 에 취소돼도 행이 남는가, 못 남으면 지표로 보이는가 —
  apply 는 성공했는데 행만 사라지는 것이 제일 안 보이는 실패다
- 같은 커서를 두 번 drain해도 후보 색인이 멱등인가 (재기동 직후가 이 경로다)
- 임베딩이 아직 NULL인 행이 의미 축 없이 두 축으로 서는가
- 신선도 제외가 지표로 세지고, 색인이 따라잡으면 다음 cycle에 복귀하는가
- chunk 커터 스킵이 **'BATCH 행 존재'가 아니라 '전사 segment_id 를 전부 덮음'으로**
  판정되는가. 가운데 구멍(복구 경로로 끝난 배치가 낸다)과 **꼬리 누락** 둘 다 거짓을
  내야 한다 — sequence 연속성만 보면 꼬리를 못 잡고, 분석 lane 의 전사에는 sequence
  자체가 없다
- 커터가 전량을 다시 쓸 때 그 노트의 BATCH 행이 지워지는가 — 남으면 같은 말이 두 벌
  검색된다. 스킵이 완전 커버일 때만이라 중복도 공백도 없어야 한다
- 같은 피드 페이지 안에서 revision 이 전진해도 REAFFIRM 근거가 남는가 — 등호로 맞추면
  그 근거가 통째로 사라지고 식별자 축이 그 sequence 를 영영 모른다
- 색인이 **앞선** 경우(server 가 이미 닫음)를 `stale_excluded` 로 세지 않는가 — 처방이
  정반대라 멀쩡한 lane 을 두고 피드 주기만 깎게 된다
- 색인이 snapshot 보다 앞선 후보를 겨냥한 delta 는 snapshot 의 옛 revision 으로 나가
  server 가 `INVALID_TARGET_REVISION` 으로 그 항목만 drop 한다 — lane 은 살고 다음
  snapshot 에서 해소되는 일시 어긋남이다
- 결정적으로 거절당한 임베딩 행이 회의를 영영 동결 못 하게 하지 않는가 — 매 주기 도는
  유료 호출이라 무한 재시도가 그대로 요금이다
- 그 행이 정상 길이로 AMEND 되면 다시 시도 대상이 되는가 — 표식이 남으면 그 후보는
  의미 축에 영영 안 선다
- 피드 행의 대상과 revision 의 후보가 어긋나면 거절하는가 — 받아 넣으면 남의 후보를
  이 행으로 갱신하고 커서만 앞선다
- 복사 이관된 옛 행(segment_ids 빈 배열)이 채팅 검색에서 여전히 잡히는가
- 마이그레이션 뒤 옛 컨테이너가 쓴 행을 새 앱 기동이 따라잡는가, 그 복사가 멱등인가 —
  기동마다 도는 자리라 한 벌이 아니면 재기동이 행을 불린다
- 종결된 회의(404·차단)의 로그 접기 상태가 안 남는가 — 성공 경로의 pop 을 못 만나는
  자리라 프로세스 수명 동안 쌓인다

## 안 하는 것

- snapshot `candidates` 축소 — 서버 계약 변경, 후속 이슈
- 끊는 기준 개선(clustering) — 커터 교체로 끝나는 구조만 남긴다
- 축별 가중치 튜닝 — 실측 영역
- `REJECTED_OUTPUT` 지표 누락 등 APP-506이 남긴 판단감 — 별개

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
-->
