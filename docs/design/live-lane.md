# 실시간 lane — 흐름, 자리, 정책, 지표

회의 중 확정 전사를 배치로 묶어 모델에 보내고, 모델이 낸 명제 변경을 heymoa-server 원장에
적용하는 루프다. 루프는 하나다. 서버가 발행한 스트림 메시지로 깨어나 배치를 만들고, 분류 →
필터·판정 → apply → 색인 → ack 순으로 간다. 왜 이 모양인지는
[ADR 2026-09-28](../decisions/2026-09-28-live-stream-consumption.md)에 있다.

**경계.** 서버는 저장·멱등·원장 불변식·발행. AI 는 판정·배치 게이트·소비 커서. 서버 것을 AI 가
복제하지 않는다.

## 흐름

```mermaid
sequenceDiagram
    participant S as heymoa-server
    participant V as Valkey Stream heymoa:live:{noteId}
    participant L as live lane (consumer group)
    participant M as LLM(분류)
    participant J as 판정(Jev)
    S->>V: XADD 확정 전사 · 회의 종료 · 재처리 요청 (발행 표시 ＋ 스위퍼)
    L->>V: XREADGROUP (ack 안 한 메시지 = 진행 중 배치)
    L->>L: 배치 게이트 (policies.live 토큰·시간·경계)
    L->>M: 분리 — 명제·종류·근거 (호출 1, model_timeout_seconds)
    L->>L: 답변 규칙 (코드)
    L->>J: 필터 Noul × 새 명제 ＋ 관계 Noul × (판정 안 받은 도착 × 후보 × 관계) (호출 1, judge_timeout_seconds)
    L->>S: apply(runId) · relation-events
    S-->>L: 적용 결과
    Note over L: 색인은 cycle 머리에서 스냅숏 명제로, 임베딩은 cycle 끝에서 (피드 루프 없음)
    L->>V: XACK 배치의 메시지
    Note over L: 실패는 ack 없이 pending 에 남고 다음 tick 이 XAUTOCLAIM 으로 다시 든다
```

**잠그기 전에 거릅니다.** tick 머리에서 후보 회의의 상태를 한 번에 읽고(`load_states`), lane 이 선
회의와 할 일이 없는 회의는 잠그지 않습니다. 할 일이 없다는 것은 끝났거나, 목록의 `maxSequence` 가
워터마크를 안 넘거나, 게이트를 기다리는 꼬리가 그대로이거나, 목록 밖(녹음 멈춤)에서 빈 답 뒤 쉬는
중(`max_unlisted_skips`)인 것입니다. **재처리는 거르지 않습니다** — 열린 시도, 스트림에 남은 사건,
다시 들 때가 된 대기 칸(`LiveNoteState.waiting_due`)이 있고 재발행 주기가 된 회의는 잠급니다.
대기 칸이 없는 회의는 주기와 무관하게 거릅니다. 새 전사를 안 읽는 회의도 잠근 뒤에는 스트림의
재처리를 봅니다(`NoteIntake.take(read_new=False)`).

## 자리

```
LiveDispatchWorker.tick()                       스트림이 깨우거나 정합성 주기마다
└ LiveDispatchService.tick() → DispatchTickReport
  ├ NoteIntake.take                              application/services/live_dispatch/intake.py
  │   ├ LiveEvents.read_batch                      XAUTOCLAIM · XREADGROUP (pending → 새 것)
  │   ├ 종료 사건 → 경계 저장 · 재처리 요청 → relay · 지난 전사 → ack
  │   ├ 재처리 relay(정합성 주기·회의 종료 때): 확인 시각이 지난 대기 구간의 안 덮인 줄만 XADD, 확인 시각을 미룸. 다 덮였으면 닫음
  │   ├ 다시 넣은 전사가 있으면 그것을, 없고 consume_events 면 워터마크에 이어지는 새 전사를
  │   └ 이어지지 않거나 정합성 주기면 REST 로 (reconcile_poll_seconds)
  └ cycle(note, batch)                            application/services/live_dispatch/cycle.py
      ├ LiveRuns.load_snapshot                    GET …-snapshot
      ├ ContextClassifier.classify                LangGraph 4노드 (아래)
      ├ screening (답변 규칙) · PropositionJudge   코드 · Jev 한 호출
      ├ LiveRuns.apply_run(runId)                 PUT …/runs/{runId}  (결과 불명 → recover_run)
      ├ ProposalIndex.upsert · fill_embeddings    DB · 임베딩
      ├ LiveAttempts.record_processed / failed    시도 로그
      └ LiveEvents.acknowledge                    XACK
```

전사를 읽기 전에 읽을 것이 있나부터 본다. 목록(discovery)은 녹음 세션이 살아 있거나 막 끝난
회의를 주고, 원장에 경계 없이 남은 회의를 `noteId` 로 넘기면 그 밖이어도 상태와 `maxSequence` 를
같이 준다(APP-710, 앞 응답이 답하지 않은 것만 200개씩 나눠 묻는다). 목록에 있는 회의는 끝났거나 `maxSequence` 가 watermark 를
넘을 때만 `/transcript` 를 읽는다 — 녹음을 멈춘 회의·말 없는 녹음은 읽지 않는다.
목록이 답하지 못한 회의(목록을 못 읽은 tick, `noteId` 를 모르는 옛 server, 사라진 노트)만 매 tick
회의별로 묻는다. 목록은 잠금 밖에서 읽어 낡을 수 있어, 경계를 저장한 뒤의 「안 끝남」은 바로 막지 않고
`/transcript` 로 가린다. 거기서도 안 끝났거나 끝난 경계가 바뀌었으면 계약 위반이다.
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
관계 단계가 켜져 있으면 같은 스냅숏으로 남은 관계 도착도 묻습니다(아래 「필터와 판정」). 실패하면 표시를 안 하므로 다음 주기가 다시 합니다. 임베딩은 외부 호출이라 잠금·ack 경로에 두지 않습니다
(`persistence.md` 「계산은 hot loop 밖」). cycle 머리의 색인 실패는 시도 결과와 갈라 `index_error_type` 으로 셉니다.

**조회는 증분입니다.** 앞 맥락(`max_context_segments`)은 AI 가 배치로 남긴 줄(`transcript_unit_segments`)로
채우고, 서버에는 배치와 명제만 묻습니다(`LiveRuns.load_batch_snapshot`). 남긴 줄이 구간을 빠짐없이 덮지
못하면 그 cycle 만 서버에 앞 맥락까지 묻습니다. 색인은 새 명제와 판이 오른 명제만 씁니다 — 판은 서버가
변경마다 올리는 낙관적 동시성 키라 같은 판이면 다시 쓸 것이 없습니다.

**서버를 다시 구현할 때 맞출 것(APP-737).** 스냅숏이 「이 판 이후 바뀐 명제만」을 주고, apply 응답이 새로
선 명제의 id·판을 싣습니다. 그러면 cycle 은 서버에서 전사를 다시 읽지 않고, 색인 작업의 끝난 회의 스냅숏 조회도
없어집니다. 전사 줄은 스트림으로 받으므로 REST 는 정합성 폴링과 빈칸 메우기로만 남습니다.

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
묻지 않도록 cycle 과 같은 회의별 advisory lock 을 잡고, 못 잡으면 그 주기는 건너뛴다. 따라잡은 수는
`heymoa.live_context.index.relation_arrival`{outcome=answered·failed·deferred} 로 센다.

인스턴스가 둘이라 겹침을 세 겹으로 막는다. 회의별 advisory lock 이 주기 하나 동안 한 인스턴스만
받게 하고, 뚫려도 커서는 읽은 값에서만 옮기며(불투명 문자열이라 비교 대신 compare-and-set),
색인은 `revision` 이 뒤로 가는 upsert 를 버린다.

server 는 회의를 저절로 끝내지 않는다. 녹음을 멈추고 아무도 종료를 안 누른 회의는 경계가 안 서서
피드 대상에 계속 남는다. 빈 답이 이어지면 건너뛰는 주기를 1·3·7… 로 늘려 `max_idle_skips`
(5초 주기에서 10분)에서 멈춘다. 피드 행은 apply 만 만들고 apply 뒤에 watermark 가 오르므로,
watermark·커서·처리 완료 여부 중 하나라도 바뀌면 곧바로 원래 주기로 묻는다.

## 상태

AI 에 남는 실시간 상태는 노트당 `live_context_progress` 셋(워터마크·경계·lane 상태)과 시도 로그
`live_context_attempts` 하나다. 워터마크는 마지막 ack 한 sequence 다.

관계의 도착은 스냅숏의 열린 명제 중 관계 판정을 아직 안 받은 것이다(먼저 생긴 것부터 cycle 당
`relations.yml` 의 `max_arrivals`). 관계 이력(서버)에는 간선이 선 명제만 남으므로, 관계 없음으로
끝난 명제까지 `live_context_progress.relation_judged` 에 적어 다시 묻지 않는다. 직전 배치의 경계로
가르지 않아 재처리로 늦게 선 명제도 빠지지 않는다.

도착의 후보는 같은 cycle 의 도착·안건 전부에 검색 몫 `retrieval_candidates` 개를 더한 것이다. 검색 몫은
분류 선별과 같은 색인(`ShortlistIndex.measure_related`)·같은 RRF 가중치(`live.yml` 의 `retrieval`)로
도착마다 고르고, 질의는 도착의 본문과 근거 발화다. 색인 호출은 도착 수와 관계없이 관계 단계 한 번에
하나이고, 의미 축은 도착이 색인에 가진 임베딩을 써서 임베딩을 새로 사지 않는다. 색인이 실패하면 최근순으로
덮지 않고 관계 단계를 실패로 올려, 판정받은 것으로 기록되지 않은 도착을 다음 cycle(끝난 회의는 다음 색인
주기)이 다시 묻는다.

```
STARTED ──apply 결과──▶ PROCESSED
   └────실패 사유─────▶ FAILED ──backoff 뒤 relay 가 다시 XADD──▶ STARTED …
```

실패한 배치는 ack 되지 않아 pending 에 남고 다음 tick 이 다시 든다. 배달 횟수가 `delivery_limit` 를
넘으면 `FAILED` 로 옮기고 ack 해 그 노트의 다음 배치를 막지 않는다. `FAILED` 는 대기 칸이다 — 로그가
재처리의 outbox 이고, 정합성 폴링이 relay 로서 `next_attempt_at` 이 지난 구간을 원래 메시지 단위로
다시 넣고 `republished_at` 과 다음 확인 시각을 남긴다. 넣은 줄이 스트림에서 사라져도 다음 확인 때 다시 넣는다. 뒤의 `PROCESSED` 시도가 그 구간을 다 덮어야 닫히며 포기하는 선은 없다. **한 sequence 는 `PROCESSED` 시도 하나에만 든다**(`is_covered`) — 다시 든 줄이 이미 처리됐으면 ack 만 하고, 같은 줄의 중복은 하나만 들되 둘 다 ack 해서 명제가 겹치지 않는다. 서버가 되묻기에 `IN_PROGRESS` 로 답하면 시도를 열어 둔 채 기다린다.
회의 종료 메시지는 같은 relay 를 한 번 더 시키는 계기다. 필터가 버린 명제와 변경 0 개 배치는 실패가
아니다.

lane 이 서는 자리: 인증 → `BLOCKED_AUTH`(재기동으로만 해제), 계약 → `BLOCKED_CONTRACT`(배포로만
해제), 노트 사라짐 → `STOPPED_NOT_FOUND`.

## 정책과 스위치

| `policies.live` | 무엇 | 기본 |
|---|---|---|
| `gate` · `gate_with_relations` | 배치 게이트(`token_threshold` / `time_threshold_seconds`). 조립이 `LIVE_RELATIONS_ENABLED` 로 고른다 ([ADR](../decisions/2026-09-29-live-batch-gate-without-relations.md)) | 300 / 25 · 150 / 30 |
| `consume_events` | 스트림으로 깨어나나. 끄면 `poll_interval_seconds` 폴링만 | 꺼짐(서버 발행 전) |
| `reconcile_poll_seconds` | 스트림을 켠 뒤 놓친 이벤트를 줍는 주기 | 30 |
| `delivery_limit` | 한 배치를 pending 에서 `FAILED` 로 옮기는 배달 횟수 | 3 |
| `reprocess_backoff_seconds` · `reprocess_backoff_max_seconds` | `FAILED` 구간을 다시 넣기까지의 대기. 회차마다 두 배 | 30 / 1800 |
| `model_timeout_seconds` · `judge_timeout_seconds` | 호출 마감. 쓰기는 끝까지 간다 | 60 / 10 |
| `judge_enabled` | Jev 필터와 Jev 관계 판정. 회의 본문이 판정 제공자로 나간다(2026-09-29 결정). 짝 검사는 가짜 모델에 decisions 가 없어 끈다 | 켬 |
| `LIVE_RELATIONS_ENABLED`(env) | 관계 판정. 서버 관계 이력 API(APP-737) 배포 전이라 끈다. 켜면 게이트가 `gate_with_relations` 로 바뀐다 | 꺼짐 |

처리 지연 목표는 p95 15 초이고 지표이지 마감이 아니다. 15 초를 넘긴 배치는 느린 것이지 잃는 것이 아니며 손실 목표는 0 이다. 배치 대기를 더한 체감 지연(`heymoa.live_context.stage.duration` 의 stage `perceived`)의 목표는 p95 30 초다([ADR](../decisions/2026-09-28-live-stream-consumption.md)).

## 지표

`FAILED` 잔량과 같은 구간의 재처리 회차 · `recover_run` 호출 수 · pending 체류 p95 · 판정 실패율 ·
처리 지연 p95 와 15 초 초과 비율 · 버림 비율(규칙·판정) · 분류 프롬프트 토큰 p95·최대 · 판정 질문 수와
잘린 수 · 관계 도착의 답함·실패·넘김(`relation_arrival`)과 관계 물음·잘림(`relation_question`) · 정합성 폴링이 이벤트 없이 새 전사를 찾은 횟수 · `candidate_index` 와 서버 명제 수의 차이. 자리는 `observability/live_dispatch.py`.

## 아직 어긋난 자리

- `LiveSnapshot` 이 `from_sequence`·`to_sequence`·`meeting_ended`·`context_from_sequence` 를 필드로 든다. 전부 `batch`·`boundary_sequence`·`window` 에서 파생되는 값이라 property 로 바꾸면 불변식 검사 넷이 셋으로 준다.
- `application/dto/live/` 직속 파일이 13개다. 하위 폴더로 가를 자리.
- public smoke 가 한 회차 판정이라 추론 없는 모델에서 케이스 열 곳이 회차마다 뒤집힌다(`docs/issues/APP-554-live-inner-cleanup/docs/eval.md`). 다수결이나 회차 평균으로 바꿀 자리.
- `LiveContextState` 가 문자열 키라 어느 노드가 어느 키를 채우는지 타입으로 못 잡는다.
- `TranscriptAnalysis*` 가 회의 뒤 분석의 이름인데 서버 계약에서는 실시간 lane 을 그렇게 부른다. 뒤집으려면 ADR 과 별도 이슈.
- 스트림 채널 `heymoa:live:{noteId}` 가 `asyncapi-server-ai.yml` 에 없다. 서버 임시 브랜치가 발행을 넣을 때 미러한다([APP-737](https://linear.app/minswon/issue/APP-737)).
