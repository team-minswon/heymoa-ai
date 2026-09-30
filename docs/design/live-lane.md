# 실시간 lane — 흐름, 자리, 정책, 지표

회의 중 확정 전사를 배치로 묶어 모델에 보내고, 모델이 낸 명제 변경을 heymoa-server 원장에
적용하는 루프다. 루프는 하나다. `poll_interval_seconds`(1초)마다 서버에서 전사를 읽어 배치를 만들고,
분류 → 필터·판정 → apply → 색인 순으로 간다. 왜 이 모양인지는
[ADR 2026-09-29](../decisions/2026-09-29-live-polling-reprocess.md)에 있다(시도 로그와 마감은
[2026-09-28](../decisions/2026-09-28-live-stream-consumption.md)에서 잇는다).

**경계.** 서버는 저장·멱등·원장 불변식·발행. AI 는 판정·배치 게이트·소비 커서. 서버 것을 AI 가
복제하지 않는다.

## 흐름

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant L as live lane
    participant M as LLM(분류)
    participant J as 판정(Jev)
    L->>S: discovery (진행 중 회의 ＋ 원장의 회의를 noteId 로)
    L->>S: /transcript (대기 칸 구간 또는 워터마크 다음)
    L->>L: 배치 게이트 (policies.live 토큰·시간·경계)
    L->>M: 분리 — 명제·종류·근거 (호출 1, model_timeout_seconds)
    L->>L: 답변 규칙 (코드)
    L->>J: 필터 Noul × 새 명제 ＋ 관계 Noul × (판정 안 받은 도착 × 후보 × 관계) (호출 1, judge_timeout_seconds)
    L->>S: apply(runId) · relation-events
    S-->>L: 적용 결과
    Note over L: 색인은 cycle 머리에서 스냅숏 명제로, 임베딩은 색인 작업이 (피드 루프 없음)
    Note over L: 실패는 워터마크를 두어 다음 tick 이 다시 들고, 상한을 넘으면 대기 칸에서 backoff 뒤 다시 든다
```

**회의 겹침은 회의당 열린 시도 하나로 막는다.** 시도 로그의 부분 유니크 인덱스(`ix_live_context_attempts_open`)가
곧 잠금이다. 모델을 부르기 전에 `STARTED` 를 넣고, 이미 열린 시도가 있으면 그 태스크는 멈춘다(`lock_missed`,
INFO 한 줄). 시도는 배치 기록·관계 단계까지 마친 뒤 닫는다. 열린 시도가 `attempt_stale_seconds` 보다 오래됐으면
죽은 태스크의 것으로 보고 기존 회수(`recover_run`)가 닫는다. cycle 동안 연결을 쥐지 않으므로 동시 cycle 수
(`max_concurrency`)는 DB 몫이 아니라 게이트웨이 기준이다([ADR](../decisions/2026-09-30-live-open-attempt-guard.md)).

**tick 은 회의를 기다리지 않는다.** 워커가 사는 동안 task group 하나(`LiveDispatchService.serving`)를
열어 두고 tick 은 거기에 회의를 넣고 돌아온다. 처리 중인 회의는 다음 tick 이 건너뛰고, 끝난 회의의 보고는
그 뒤 tick 이 낸다.

**처리 전에 거릅니다.** tick 머리에서 후보 회의의 상태를 한 번에 읽고(`load_states`), lane 이 선
회의, 다른 태스크가 연 시도가 있는 회의, 할 일이 없는 회의는 건너뜁니다. 다른 태스크가 처리 중인 회의는 보고도 처리하는 쪽이 냅니다. 할 일이 없다는 것은 끝났거나, 목록의 `maxSequence` 가
워터마크를 안 넘거나, 게이트를 기다리는 꼬리가 그대로인 것입니다. **재처리는 거르지 않습니다** —
열린 시도와 다시 들 때가 된 대기 칸(`LiveNoteState.waiting_due`)이 있는 회의는 끝났어도 잠급니다.
대기 칸을 얼마나 자주 보나는 대기 칸의 다음 확인 시각이 정합니다. 새 전사를 안 읽는 회의도 잠근
뒤에는 대기 칸을 봅니다(`NoteIntake.take(read_new=False)`).

## 자리

```
LiveDispatchWorker.tick()                       poll_interval_seconds 마다
└ LiveDispatchService.tick() → DispatchTickReport
  ├ NoteIntake.take                              application/services/live_dispatch/intake.py
  │   ├ 대기 칸: 확인 시각이 지난 구간 하나를 /transcript 로 다시 읽어 안 덮인 줄만 재처리 배치로.
  │   │         다 덮인 구간은 닫고, 드는 구간은 확인 시각을 미룸(한 트랜잭션)
  │   └ 없으면 워터마크 다음을 /transcript 로
  └ cycle(note, batch)                            application/services/live_dispatch/cycle.py
      ├ LiveRuns.load_snapshot                    GET …-snapshot
      ├ ContextClassifier.classify                LangGraph 4노드 (아래)
      ├ screening (답변 규칙) · PropositionJudge   코드 · Jev 한 호출
      ├ LiveRuns.apply_run(runId)                 PUT …/runs/{runId}  (결과 불명 → recover_run)
      ├ ProposalIndex.upsert · fill_embeddings    DB · 임베딩
      └ LiveAttempts.record_processed / failed    시도 로그
```

전사를 읽기 전에 읽을 것이 있나부터 본다. 목록(discovery)은 녹음 세션이 살아 있거나 막 끝난
회의를 주고, 원장에 경계 없이 남은 회의를 `noteId` 로 넘기면 그 밖이어도 상태와 `maxSequence` 를
같이 준다(APP-710, 앞 응답이 답하지 않은 것만 200개씩 나눠 묻는다). 목록에 있는 회의는 끝났거나 `maxSequence` 가 watermark 를
넘을 때만 `/transcript` 를 읽는다 — 녹음을 멈춘 회의·말 없는 녹음은 읽지 않는다.
목록이 답하지 못한 회의(목록을 못 읽은 tick, `noteId` 를 모르는 옛 server, 사라진 노트)만 매 tick
회의별로 묻는다. 목록은 잠금 밖에서 읽어 낡을 수 있어, 경계를 저장한 뒤의 「안 끝남」은 바로 막지 않고
`/transcript` 로 가린다. 거기서도 안 끝났거나 끝난 경계가 바뀌었으면 계약 위반이다.
목록의 회의 줄 하나가 모양부터 어긋나면(종료 표시와 경계 불일치 등) 그 줄만 버리고 그 회의를 목록이
답하지 못한 회의처럼 `/transcript` 로 본다. 한 줄 때문에 tick 의 모든 회의를 건너뛰지 않는다. 목록 실패
로그는 장애 하나에 첫 줄과 회복 줄(60초 조용하면, 횟수·지속 시간) 둘로 접는다.
server 를 먼저 배포한다. 옛 server 와 짝이면 틀린 판정은 없지만 멈춘 회의마다 매 tick `/transcript` 를 묻는다.

분류 노드 넷 (`agent/live/graph.py`). 노드 사이는 `LiveContextState` 딕셔너리로 넘어간다.

| 노드 | 무엇 | 자리 |
|---|---|---|
| build-context | 스냅샷 → `ModelInput(window, batch)`. 앞 맥락은 300토큰 예산. 명제 본문 예산은 `validate_proposals` | `inputs/context.py`, `application/services/live/proposal_budget.py` |
| retrieve | `build_retrieval_query` → `ShortlistIndex.measure_axes` → `retrieve_proposals` (RRF, 12칸·1,500토큰) | `application/services/live/retrieval.py` |
| invoke-model | `render_model_input` → 프롬프트, `build_output_schema` → 구조화 출력. 스키마는 정책 상한만 담아 cycle 마다 같다 | `inputs/render.py`, `model_io/` |
| validate-resolve | `parse_output` → `ProposalOutput` → `derive_changes` → `Change`·`Dropped`. 인용 합계가 3 을 넘으면 참조를 뒤에서 자른다 | `resolve.py` → `application/services/live/derive_changes.py` |

번호는 전부 지역 번호이고 되돌리는 표는 `ModelInput` 자체다(순서가 곧 번호).

| 모델이 보는 것 | 번호 공간 | 모델이 낼 수 있는 것 | 되돌림 |
|---|---|---|---|
| `WINDOW` 앞 맥락 | 1..N (자기 공간) | `references` — 번호만, role 없음 → `REFERENCES` 인용 | `window_at` |
| `BATCH_LINES` 이번 배치 | 1..M | `evidence` — 번호 + role | `utterance_at` |
| `candidates` 명제 | 슬롯 1..12 | `target`·`answers` | `proposal_at` |

명제를 뽑는 대상은 배치뿐이다. 앞 맥락 번호는 참조할 자리를 열 뿐이고, 앞 맥락에 근거 role 을
다는 것은 문법에서 불가능하다. 스냅샷 불변식은 `LiveSnapshot` 이 만들 때 검사하고, 서버 응답이
어기면 어댑터가 `LiveContractError` 로 옮겨 lane 이 선다.

## 색인

`candidate_index` 는 둘이 씁니다. apply 응답이 명제 id 를 안 싣기 때문에, cycle 머리에서 서버 스냅숏의
명제를 넣습니다(`ProposalIndex.upsert_proposals`). 나머지는 cycle 밖의 **색인 작업**(`LiveIndexService`,
`index_interval_seconds` 주기)이 합니다 — 임베딩 채우기(`embedding_batch`·`embedding_timeout_seconds`)와
끝난 회의의 마지막 명제 넣기입니다. 마지막 명제는 뒤따를 cycle 이 없어서, 진행 표의 `processed_at` 이
`indexed_at` 보다 늦은 끝난 회의를 앞 맥락 없는 스냅숏으로 한 번 읽어 넣고 `indexed_at` 을 올립니다.
관계 단계가 켜져 있으면 같은 스냅숏으로 남은 관계 도착도 묻습니다(아래 「필터와 판정」). 실패하면 표시를 안 하므로 다음 주기가 다시 합니다. 임베딩은 외부 호출이라 잠금 경로에 두지 않습니다
(`persistence.md` 「계산은 hot loop 밖」). cycle 머리의 색인 실패는 시도 결과와 갈라 `index_error_type` 으로 셉니다.

**조회는 증분입니다.** 앞 맥락(`max_context_segments`)은 AI 가 배치로 남긴 줄(`transcript_unit_segments`)로
채우고, 서버에는 배치와 명제만 묻습니다(`LiveRuns.load_batch_snapshot`). 남긴 줄이 구간을 빠짐없이 덮지
못하면 그 cycle 만 서버에 앞 맥락까지 묻습니다. 색인은 새 명제와 판이 오른 명제만 씁니다 — 판은 서버가
변경마다 올리는 낙관적 동시성 키라 같은 판이면 다시 쓸 것이 없습니다.

**서버를 다시 구현할 때 맞출 것(APP-737).** 스냅숏이 「이 판 이후 바뀐 명제만」을 주고, apply 응답이 새로
선 명제의 id·판을 싣습니다. 그러면 cycle 은 서버에서 전사를 다시 읽지 않고, 색인 작업의 끝난 회의 스냅숏 조회도
없어집니다.

**「적용 0」.** 서버는 변경 0개·버림 있는 run 을 `REJECTED_OUTPUT` 으로 닫습니다. AI 는 그것을
처리로 읽습니다(`ApplyStatus.is_applied`) — 다시 들면 같은 발화로 모델을 또 부르는 가짜 실패입니다.
회의 뒤 준비 판정도 그 run 을 성공 반영으로 셉니다.

## 필터와 판정

| 단계 | 무엇 | 자리 |
|---|---|---|
| 답변 규칙 | 근거 발화 바로 앞이 물음이고 근거 발화 자체는 물음이 아닌 명제를 버린다 | `application/services/live/screening.py` |
| Jev 필터 | 새 명제마다 Noul 하나. 문턱 아래는 `SCREENED_JUDGE` 로 버리고, 통과분 점수는 revision `metadata` 에 내부용으로만 싣는다. 점수는 확률이 아니라 순위다. 물음 상한(`max_questions_per_call`)을 넘은 명제는 싣지 않고 판정 없이 통과시키며, 그 수를 `heymoa.live_context.judge_truncated` 로 센다 | `PropositionJudge` port · `llm/decisions.py` |
| Jev 관계 | 도착 명제마다 Jev 한 호출, 그 안에서 관계 × 후보마다 Noul 하나. 필터 질문과는 따로 부른다(Jev 는 호출 예산에 안 센다, 09-28). 기준 문장은 `relations.yml` 의 `holds`·`not_holds`. 질문 하나의 후보 상한(`max_candidates_per_question`)에 잘려 못 물은 수를 `heymoa.live_context.relation_question`{outcome=truncated} 로 센다 | `agent/live/relations/jev_judge.py` |

판정 실패·timeout 은 전부 통과·관계 없음이고 lane 은 계속 돈다. 관계는 도착마다 따로 물어,
판정자가 답하지 못한 도착 하나만 관계 없음으로 닫고 앞서 끝난 도착의 사건은 남긴다. 판정 전체의
상한(`relation_timeout_seconds`)에 걸린 도착은 판정받지 않은 채 다음 cycle 로 넘긴다.

관계는 성공한 cycle 안에서만 돌아서, 끝난 회의는 넘긴 도착과 마지막 cycle 에서 선 명제를 이을 cycle 이
없다. 그 마감을 색인 작업이 맡는다. 끝난 회의를 색인할 때 남은 도착이 없을 때까지 관계 단계를 한 주기에
`relation_catchup_rounds` 번까지 돌리고, 남은 도착이 없어야 `indexed_at` 을 올린다. 다 못 물었거나 관계
이력 쓰기가 실패하면 표시하지 않아 다음 주기가 잇는다. 마지막 cycle 의 관계 단계와 같은 도착을 두 번
묻지 않도록 cycle 은 관계까지 마친 뒤 시도를 닫는다(그래야 `processed_at` 이 오른다). 색인 작업은
다 한 뒤에 `indexed_at` 을 올려, 도중에 프로세스가 죽어도 다음 주기가 다시 든다. 두 태스크가 같은
회의를 겹쳐 들 수 있고, 관계 이력 덧붙이기의 길이 검사(409)가 겹친 쓰기를 막는다. 따라잡은 수는
`heymoa.live_context.index.relation_arrival`{outcome=answered·failed·deferred} 로 센다.

인스턴스가 둘이라 같은 회의를 겹쳐 들 수 있다. 색인은 `revision` 이 뒤로 가는 upsert 를 버리고, 관계
이력 덧붙이기는 길이 검사(409)가 겹친 쓰기를 막는다.

## 상태

AI 에 남는 실시간 상태는 노트당 `live_context_progress` 셋(워터마크·경계·lane 상태)과 시도 로그
`live_context_attempts` 하나다. 워터마크는 처리했거나 대기 칸으로 넘긴 마지막 sequence 다.

관계의 도착은 스냅숏의 열린 명제 중 관계 판정을 아직 안 받은 것이다(먼저 생긴 것부터 cycle 당
`relations.yml` 의 `max_arrivals`). 관계 이력(서버)에는 간선이 선 명제만 남으므로, 관계 없음으로
끝난 명제까지 `live_context_progress.relation_judged` 에 적어 다시 묻지 않는다. 직전 배치의 경계로
가르지 않아 재처리로 늦게 선 명제도 빠지지 않는다. cycle 은 이 목록을 잠근 뒤 읽는 진행 상태에서 받아 따로
조회하지 않는다.

관계 이력은 이어 받는 자리가 서버 계약에 없어, 이력 어댑터(`HttpRelationLedger`)가 회의별로 기억한다(최근
256 회의). 처음 한 번 받고 덧붙이기에 성공하면 그 응답(덧붙인 뒤의 전체)으로 갱신하며, 덧붙이기를 시작하면
기억을 버려 충돌·결과 불명 뒤에는 전체를 다시 받는다. 기억이 낡아도 덧붙이기가 읽은 길이로 막힌다.
관계 단계는 원장 적용 뒤라 취소를 막고 돌되, 판정 마감에 이력 몫 10초를 더한 상한을 단계 전체에 건다.

도착의 후보는 같은 cycle 의 도착·안건 전부에 검색 몫 `retrieval_candidates` 개를 더한 것이다. 검색 몫은
분류 선별과 같은 색인(`ShortlistIndex.measure_related`)·같은 RRF 가중치(`live.yml` 의 `retrieval`)로
도착마다 고르고, 질의는 도착의 본문과 근거 발화다. 색인 호출은 도착 수와 관계없이 관계 단계 한 번에
하나이고, 의미 축은 도착이 색인에 가진 임베딩을 써서 임베딩을 새로 사지 않는다. 색인이 실패하면 최근순으로
덮지 않고 관계 단계를 실패로 올려, 판정받은 것으로 기록되지 않은 도착을 다음 cycle(끝난 회의는 다음 색인
주기)이 다시 묻는다.

```
STARTED ──apply 결과──▶ PROCESSED
   └────실패 사유─────▶ FAILED ──next_attempt_at 뒤 폴링이 /transcript 로 다시 읽음──▶ STARTED …
```

실패한 배치는 워터마크가 그대로라 다음 tick 이 같은 구간을 다시 든다. 서버가 받지 못한 실패(스냅숏 5xx·
연결 실패, `UNDELIVERED_FAILURES`)는 배달 횟수에 들지 않는다. 모델이 다시 하라고 끝난 실패
(`LiveModelRetryableError`)는 든다 — 안 세면 모델이 계속 5xx 를 내는 동안 매 tick 모델을 다시 부른다. 배달 횟수가 `delivery_limit` 에
닿으면 `FAILED` 로 대기 칸에 옮기고 워터마크를 전진시켜 그 노트의 다음 배치를 막지 않는다. `FAILED`
는 버리는 칸이 아니다 — 로그가 재처리의 outbox 이고, `next_attempt_at` 이 지나면 그 tick 이 구간을
`/transcript` 로 다시 읽어 아직 처리 안 된 줄만, 앞에서부터 이어지는 만큼 재처리 배치로 든다. 드는
구간은 `relayed_at` 과 backoff 만큼 미룬 다음 확인 시각을 남기고, 재처리가 또 실패하면 새 대기 칸이
옛 칸을 덮는다. 구간을 못 읽으면 미루지 않아 다음 tick 이 다시 읽는다. 재처리 배치는 워터마크 규칙을
안 받아 회의가 끝난 뒤에도 같은 경로로 든다. **회의 종료를 처음 본 자리**(전사 페이지나 스냅숏이 경계를
알려 저장할 때)는 그 회의의 대기 칸을 지금으로 당긴다(`pull_waiting`) — 회의 뒤 분석의 준비 판정은
`readiness_wait` 만큼만 기다려서 backoff 를 다 채우면 분석이 먼저 끝난다. 준비 판정은 대기 칸이 뒤의
처리로 아직 안 덮였으면 `NOT_READY` 로 기다린다. 뒤의 `PROCESSED` 시도가 그 구간을 다 덮어야 닫히며
포기하는 선은 없다. **한 sequence 는
`PROCESSED` 시도 하나에만 든다**(`is_covered`) — 이미 처리된 줄은 다시 들지 않아 명제가 겹치지
않는다. 서버가 되묻기에 `IN_PROGRESS` 로 답하면 시도를 열어 둔 채 기다린다. 필터가 버린 명제와 변경
0 개 배치는 실패가 아니다.

운영자는 `scripts/live_reprocess.py --note <id> [--from N --to M]` 로 한 회의(또는 구간)의 대기 칸을 지금
다시 들게 당긴다. 명령은 회의 종료 때와 같은 `pull_waiting` 으로 `next_attempt_at` 만 바꾸고 재처리는 위 폴링이 한다. 이미 닫힌 구간은 안
당기고, 당길 것이 없거나 lane 이 서 있어 폴링이 안 볼 때는 종료 코드 1 이다.

lane 이 서는 자리: 인증 → `BLOCKED_AUTH`(재기동으로만 해제), 계약 → `BLOCKED_CONTRACT`(배포로만
해제), 노트 사라짐 → `STOPPED_NOT_FOUND`. 사라진 노트에 삭제 표식(APP-711)이 있으면 lane 을 세운 뒤 그
노트의 행을 다시 지우고 INFO 로, 표식이 없으면(삭제 메시지 전 경합) WARNING 으로 남긴다. 색인 작업의
스냅숏 404 도 같은 표식을 본다.

## 정책과 스위치

| `policies.live` | 무엇 | 기본 |
|---|---|---|
| `gate` · `gate_with_relations` | 배치 게이트(`token_threshold` / `time_threshold_seconds`). 조립이 `LIVE_RELATIONS_ENABLED` 로 고른다 ([ADR](../decisions/2026-09-29-live-batch-gate-without-relations.md)) | 300 / 25 · 150 / 30 |
| `poll_interval_seconds` | tick 주기 | 1 |
| `max_concurrency` | 태스크당 동시 cycle. 게이트웨이 기준이고 DB 몫과 무관하다 | 32 |
| `attempt_stale_seconds` | 열린 시도를 죽은 태스크의 것으로 보는 나이. 한 cycle 의 호출 마감 합(100초)보다 길게 둔다 | 180 |
| `delivery_limit` | 한 배치를 바로 다시 드는 횟수. 닿으면 `FAILED` 로 대기 칸에 옮긴다 | 3 |
| `reprocess_backoff_seconds` · `reprocess_backoff_max_seconds` | `FAILED` 구간을 다시 들기까지의 대기. 회차마다 두 배 | 30 / 1800 |
| `model_timeout_seconds` · `judge_timeout_seconds` | 호출 마감. 쓰기는 끝까지 간다 | 60 / 10 |
| `judge_enabled` | Jev 필터와 Jev 관계 판정. 회의 본문이 판정 제공자로 나간다(2026-09-29 결정). 짝 검사는 가짜 모델에 decisions 가 없어 끈다 | 켬 |
| `LIVE_RELATIONS_ENABLED`(env) | 관계 판정. 서버 관계 이력 API(APP-737) 배포 전이라 끈다. 켜면 게이트가 `gate_with_relations` 로 바뀐다 | 꺼짐 |

처리 지연 목표는 p95 15 초이고 지표이지 마감이 아니다. 15 초를 넘긴 배치는 느린 것이지 잃는 것이 아니며 손실 목표는 0 이다. 배치 대기를 더한 체감 지연(`heymoa.live_context.stage.duration` 의 stage `perceived`)의 목표는 p95 30 초다([ADR](../decisions/2026-09-28-live-stream-consumption.md)).

## 지표

`FAILED` 잔량과 같은 구간의 재처리 회차(`delivery=reprocess`) · `recover_run` 호출 수 · 판정 실패율 ·
처리 지연 p95 와 15 초 초과 비율 · 버림 비율(규칙·판정) · 분류 프롬프트 토큰 p95·최대 · 판정 질문 수와
잘린 수 · 관계 도착의 답함·실패·넘김(`relation_arrival`)과 관계 물음·잘림(`relation_question`) · `candidate_index` 와 서버 명제 수의 차이. 자리는 `observability/live_dispatch.py`.

## 아직 어긋난 자리

- `LiveSnapshot` 이 `from_sequence`·`to_sequence`·`meeting_ended`·`context_from_sequence` 를 필드로 든다. 전부 `batch`·`boundary_sequence`·`window` 에서 파생되는 값이라 property 로 바꾸면 불변식 검사 넷이 셋으로 준다.
- `application/dto/live/` 직속 파일이 13개다. 하위 폴더로 가를 자리.
- public smoke 가 한 회차 판정이라 추론 없는 모델에서 케이스 열 곳이 회차마다 뒤집힌다(`docs/issues/APP-554-live-inner-cleanup/docs/eval.md`). 다수결이나 회차 평균으로 바꿀 자리.
- `LiveContextState` 가 문자열 키라 어느 노드가 어느 키를 채우는지 타입으로 못 잡는다.
- `TranscriptAnalysis*` 가 회의 뒤 분석의 이름인데 서버 계약에서는 실시간 lane 을 그렇게 부른다. 뒤집으려면 ADR 과 별도 이슈.
