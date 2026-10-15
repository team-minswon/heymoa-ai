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
    participant M as LLM(추출·정밀 판정)
    participant J as 판정(Jev)
    L->>S: discovery (진행 중 회의 ＋ 원장의 회의를 noteId 로)
    L->>S: /transcript (대기 칸 구간 또는 워터마크 다음)
    L->>L: 배치 게이트 (policies.live 토큰·시간·조용함·경계)
    L->>M: 추출 — 명제·종류·근거 (호출 1, model_timeout_seconds)
    L->>M: 정밀 판정 — 새 결정·할 일·현안 (호출 1, precision_judge.timeout_seconds)
    L->>L: 답변 규칙 (코드)
    L->>J: 필터 Noul × 새 명제 (judge_source: jev 일 때만, judge_timeout_seconds)
    L->>S: apply(runId)
    S-->>L: 적용 결과
    Note over L: 시도를 닫고 관계 흐름에 신호만 준다. 관계 판정을 기다리지 않는다(아래 「관계 흐름」)
    Note over L: 색인은 cycle 머리에서 스냅숏 명제로, 임베딩은 색인 작업이 (피드 루프 없음)
    Note over L: 실패는 워터마크를 두어 다음 tick 이 다시 들고, 상한을 넘으면 대기 칸에서 backoff 뒤 다시 든다
```

**회의 겹침은 회의당 열린 시도 하나로 막는다.** 시도 로그의 부분 유니크 인덱스(`ix_live_context_attempts_open`)가
곧 잠금이다. 모델을 부르기 전에 `STARTED` 를 넣고, 이미 열린 시도가 있으면 그 태스크는 멈춘다(`lock_missed`,
INFO 한 줄). 시도는 배치 기록까지 마친 뒤 닫는다. 열린 시도가 `attempt_stale_seconds` 보다 오래됐으면
죽은 태스크의 것으로 보고 기존 회수(`recover_run`)가 닫는다. cycle 동안 연결을 쥐지 않으므로 동시 cycle 수
(`max_concurrency`)는 DB 몫이 아니라 게이트웨이 기준이다([ADR](../decisions/2026-09-30-live-open-attempt-guard.md)).

**tick 은 회의를 기다리지 않는다.** 워커가 사는 동안 task group 하나(`LiveDispatchService.open_slots`)를
열어 두고 tick 은 거기에 회의를 넣고 돌아온다. 처리 중인 회의는 다음 tick 이 건너뛰고, 끝난 회의의 보고는
그 뒤 tick 이 낸다.

**처리 전에 거릅니다.** tick 머리에서 후보 회의의 상태를 한 번에 읽고(`load_states`), lane 이 선
회의, 다른 태스크가 연 시도가 있는 회의, 할 일이 없는 회의는 건너뜁니다. 다른 태스크가 처리 중인 회의는 보고도 처리하는 쪽이 냅니다. 할 일이 없다는 것은 끝났거나, 목록의 `maxSequence` 가
워터마크를 안 넘거나, 게이트를 기다리는 꼬리가 그대로인 것입니다. **재처리는 거르지 않습니다** —
열린 시도와 다시 들 때가 된 대기 칸(`LiveNoteState.waiting_due`)이 있는 회의는 끝났어도 잠급니다.
대기 칸을 얼마나 자주 보나는 대기 칸의 다음 확인 시각이 정합니다. 새 전사를 안 읽는 회의도 잠근
뒤에는 대기 칸을 봅니다(`NoteIntakeService.take(read_new=False)`).

**할 일 없다고 읽은 회의는 다시 읽지 않습니다**(`IdleNotes`, APP-922). 전사가 아예 없어 쉬는 회의는 목록의
`maxSequence`·종료 여부가 그대로이고 대기 칸이 다시 들 시각(`next_waiting_at`) 전이면 상태를 읽지 않고 쉬는 보고만
냅니다. 처음 본 회의, 번호가 오르거나 끝난 회의, 게이트를 기다리는 꼬리, 프로세스가 다시 뜬 뒤는 읽습니다.

**끝이 오지 않은 채 멈춘 회의는 lane 을 내립니다**(`STOPPED_IDLE`, APP-922). server 목록은 진행 중인 회의와,
우리가 따라가겠다고 알린 회의 중 남아 있는 것을 싣습니다 — 지워진 노트는 빠지고, 그 회의는 `/transcript`
가 404 를 내 `STOPPED_NOT_FOUND` 가 됩니다. 그래서 "목록에서 빠짐" 은 따로 보지 않고, 목록에 계속 실리면서
`meetingEnded` 가 오지 않고 전사도 늘지 않는 회의만 봅니다. 마지막으로 처리한 시각(없으면 진행 행을 세운
`created_at`)부터 `idle_lane_stop_seconds`(24 시간)가 지났고 열린 시도·대기 칸이 없으면 내립니다. 내린 회의는
밀린 회의와 목록 요청에서 빠지고, 뒤에 목록이 새 전사나 끝과 함께 실으면 `update_lane_active` 로 되살려 새
회의처럼 이어 봅니다.

## 자리

```
LiveDispatchWorker.tick()                       poll_interval_seconds 마다
└ LiveDispatchService.tick() → DispatchTickReport
  ├ discover_notes · IdleNotes                          application/services/live_dispatch/intake/
  ├ NoteIntakeService.take                              application/services/live_dispatch/intake/note_intake_service.py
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
| validate-resolve | `parse_output` → `ProposalOutput` → `derive_changes` → `ChangeDto`·`Dropped`. 인용 합계가 3 을 넘으면 참조를 뒤에서 자른다 | `resolve.py` → `application/services/live/derive_changes.py` |

번호는 전부 지역 번호이고 되돌리는 표는 `ModelInput` 자체다(순서가 곧 번호).

| 모델이 보는 것 | 번호 공간 | 모델이 낼 수 있는 것 | 되돌림 |
|---|---|---|---|
| `WINDOW` 앞 맥락 | 1..N (자기 공간) | `references` — 번호만, role 없음 → `REFERENCES` 인용 | `window_at` |
| `BATCH_LINES` 이번 배치 | 1..M | `evidence` — 번호 + role | `utterance_at` |
| `candidates` 명제 | 슬롯 1..12 | `target`·`answers` | `proposal_at` |

명제를 뽑는 대상은 배치뿐이다. 앞 맥락 번호는 참조할 자리를 열 뿐이고, 앞 맥락에 근거 role 을
다는 것은 문법에서 불가능하다. 스냅샷 불변식은 `LiveSnapshotDto` 이 만들 때 검사하고, 서버 응답이
어기면 어댑터가 `LiveContractError` 로 옮겨 lane 이 선다.

## 색인

`candidate_index` 는 둘이 씁니다. apply 응답이 명제 id 를 안 싣기 때문에, cycle 머리에서 서버 스냅숏의
명제를 넣습니다(`ProposalIndex.upsert_proposals`). 나머지는 cycle 밖의 **색인 작업**(`LiveIndexService`,
`index_interval_seconds` 주기)이 합니다 — 임베딩 채우기(`embedding_batch`·`embedding_timeout_seconds`)와
끝난 회의의 마지막 명제 넣기입니다. 마지막 명제는 뒤따를 cycle 이 없어서, 진행 표의 `processed_at` 이
`indexed_at` 보다 늦은 끝난 회의를 앞 맥락 없는 스냅숏으로 한 번 읽어 넣고 `indexed_at` 을 올립니다.
실패하면 표시를 안 하므로 다음 주기가 다시 합니다. 임베딩은 외부 호출이라 잠금 경로에 두지 않습니다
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

## 두 단계 분류

분류 그래프는 추출과 정밀 판정 두 단계다(APP-773). 추출(`live/context`)은 재현율을, 정밀 판정(`live/precision`)은
정밀도를 맡는다. 한 프롬프트에 둘을 시키면 잡음과 없는 결정은 55~70% 줄었지만 놓친 결정·할 일이 2.4배였다.

```mermaid
flowchart LR
    A[맥락 만들기<br/>build-context] --> B[선별<br/>retrieve] --> C[추출 호출<br/>invoke-model] --> D[해석<br/>validate-resolve]
    D --> E[정밀 판정<br/>precision-judge]
    E -->|유지·종류 변경·버림| F[결과]
    E -.->|호출 실패·상한 초과| G[추출 결과 그대로]
    D -.->|판정 끔·jev| F
```

- 판정 대상은 새 명제 중 `judged_kinds`(결정·할 일·현안)이고, 한 호출에 `max_items` 까지 싣는다. 넘는 명제는 판정 없이 남는다
- 출력은 항목 번호(정책 상한까지의 enum)마다 `KEEP`·`RECLASSIFY`·`DROP` 이다. 스키마가 상수라 지시가 캐시된다. 틀린 항목만 버리고 그 명제는 남긴다. 항목이 전부 틀리면 호출 실패로 본다
- 버림은 `SCREENED_PRECISION` 으로 탈락에 남는다
- 기준은 「확신이 없으면 남긴다」, 「자기 약속과 진행자 배정은 할 일」, 그리고 진행 잡음·받아들이는 말 없는 외부 권유·허락하는 조언·투표 중 개인 선호를 버린다
- 정책은 `live.yml` 의 `precision_judge` 다(모델·강도·프롬프트·`timeout_seconds`·켬 여부·`judge_source`). `judge_source: model` 이고 켜져 있으면 Jev 는 새 명제를 거르지 않고 관계에만 쓴다. 끄거나 `jev` 면 지금처럼 Jev 가 거른다

## 필터와 판정

| 단계 | 무엇 | 자리 |
|---|---|---|
| 답변 규칙 | 근거 발화 바로 앞이 물음이고 근거 발화 자체는 물음이 아닌 명제를 버린다 | `application/services/live/screening.py` |
| 정밀 판정 | 위 「두 단계 분류」. 분류 그래프 안의 노드이고, 분류기는 노드가 끝날 때마다 결과를 낸다(`stream_results`: 추출 → 판정). cycle 은 `model_timeout_seconds` 안에 나온 마지막 결과를 쓴다 — 판정이 그 마감에 끊기면 추출 결과로 서고 `precision.skipped{reason=cancelled}` 로 센다. 추출 전에 끊기면 실패다. 판정 자체 상한(`precision_judge.timeout_seconds`)은 따로 건다 | `agent/live/precision.py` · `agent/live/classifier.py` · `application/services/live_dispatch/cycle.py` |
| Jev 필터 | `precision_judge` 가 모델 판정이 아닐 때만. 새 명제마다 Noul 하나. 문턱 아래는 `SCREENED_JUDGE` 로 버리고, 통과분 점수는 revision `metadata` 에 내부용으로만 싣는다. 점수는 확률이 아니라 순위다. 물음 상한(`max_questions_per_call`)을 넘은 명제는 싣지 않고 판정 없이 통과시키며, 그 수를 `heymoa.live_context.judge_truncated` 로 센다 | `PropositionJudge` port · `llm/decisions.py` |
| Jev 관계 | 도착 명제마다 Jev 한 호출, 그 안에서 관계 × 후보마다 Noul 하나. 필터 질문과는 따로 부른다(Jev 는 호출 예산에 안 센다, 09-28). 기준 문장은 `relations.yml` 의 `holds`·`not_holds`. 질문 하나의 후보 상한(`max_candidates_per_question`)에 잘려 못 물은 수를 `heymoa.live_context.relation_question`{outcome=truncated} 로 센다 | `agent/live/relations/jev_judge.py` |

판정 실패·timeout 은 전부 통과이고 lane 은 계속 돈다.

## 관계 흐름

관계는 분류 cycle 과 따로 도는 LangGraph 그래프다(APP-775, [ADR](../decisions/2026-10-01-dag-flows-use-langgraph.md)).
관계 판정 시간이 그 회의의 다음 분류 cycle 을 막지 않는다.

```mermaid
flowchart LR
    A[적용 성공 직후 신호<br/>적용 전 스냅숏 · 원장 변경] --> F{같은 회의가<br/>이 프로세스에서 도는가}
    P[폴링 tick<br/>`relation_poll_seconds`] -->|색인에 판정 안 받은 열린 명제| L[스냅숏 다시 읽기<br/>변경 없음] --> F
    F -->|예 · 신호| M[회의별로 합쳐 둠<br/>끝나면 한 번 더] --> G
    F -->|예 · 폴링| S[건너뜀]
    F -->|아니오| G
    subgraph G[그래프 `agent/live/relations/graph.py`]
      C[도착 모으기<br/>`build_relation_cycle` · `begin_round`] --> J[도착마다 판정 Send<br/>`ask_arrival` · `relation_max_concurrency`] --> R[원장 반영<br/>`finish_round`]
    end
```

- 시작은 두 자리다. 적용 직후 cycle 의 신호(`LiveRelationService.start_relations`)와, 판정 안 받은 열린
  명제가 색인(`candidate_index`)에 남은 회의를 집는 폴링(`find_unjudged_notes`). 신호를 놓치거나 프로세스가
  죽어도 폴링이 잇는다. **끝난 회의도 남은 도착분을 끝까지 판정한다**(APP-922).
- 폴링은 판정 대기로 표시된 회의만 본다. 색인에 열린 명제를 넣는 트랜잭션이 진행 행의 `relation_mark` 를
  올리고(`relation_marked_at` 도 그 시각으로), 폴링은 `relation_mark > relation_drained_mark` 인 ACTIVE 회의를
  오래 기다린 것부터 부분 색인(`ix_live_context_progress_relation_pending`)으로 집는다. 남은 것이 없으면
  읽은 번호까지 지웠다고 적는다 — 그사이 다시 표시됐으면 번호가 달라 지우지 않는다. 0028 은 진행 중인 회의만
  표시해 배포 때 지난 회의를 소급 판정하지 않는다.
- 흐름이 실패하면 그 회의는 `relation_backoff_seconds` 부터 두 배씩 `relation_backoff_max_seconds` 까지 물러나고
  판정 대기 순서를 지금으로 미룬다(`defer_mark`) — 물러나는 회의가 폴링 몫의 앞자리를 차지하지 않는다.
  물러나는 동안 온 신호의 끝점 변화는 합쳐 두고 폴링도 그 회의를 건너뛴다(`skipped`{reason=backoff}). 일시
  장애(원장 5xx·시간 초과·연결·401/408/429·읽지 못한 응답, 서버 읽기·DB 연결 장애)는 버리는 까닭이 아니다. 401 은
  내부 토큰 설정이라 `RelationLedgerAuthError` 로 올려 `ERROR` 로 남긴다.
  그 밖의 오류(결함 따위)는 `delivery_limit` 번만 다시 돈다. 버리는 것은 원장 거절(400·404 `NOTE_NOT_FOUND`·원장이 받지 않는
  사건 종류·정책에 없는 관계, `RelationLedgerRejectedError`)과 첫 실패부터 `relation_retry_window_seconds`(6 시간)가
  지났을 때뿐이고, 그때 남은 도착은 판정받은 것으로 적고 표시를 지운다(`skipped`{reason=exhausted}). 끝난 회의마다 남은 도착 수는
  `heymoa.live_context.relation_ended_unjudged` 로 그린다.
- 같은 회의는 이 프로세스에서 하나만 돈다. 도는 동안 온 신호는 대기열 없이 회의별로 합쳐 두고 실행이
  끝나면 한 번 더 돌린다. 같은 명제의 변경은 마지막 것이 이기고, 앞 신호에만 있던 명제는 닫힌 것으로 남겨
  끝점 반응에 판을 댈 수 있게 한다. 도는 동안 온 폴링은 건너뛴다. 합쳐 둔 것은 메모리에만 있어 프로세스가
  죽으면 폴링이 도착만 잇고 **그 끝점 변화는 잃는다.** 폴링은 변경 없이 돈다.
- 판정은 도착마다 따로 돌고 호출 하나에 `relation_timeout_seconds` 를 건다. 실패·시간 초과는 그 도착의
  관계 없음이고 재시도는 없다. 사유는 `heymoa.live_context.relation_judge_failure`{error_type} 로 센다.
- 반영은 판정을 도착 순서대로 사건으로 옮겨 한 번에 덧붙이고, 그 뒤에 물은 도착을 `relation_judged` 에 적는다.
  도착 모으기와 반영에는 단계마다 `relation_ledger_seconds` 를 건다. 이력을 못 읽으면 그 바퀴를 판정하지 않고,
  못 쓰면 흐름이 실패하고 적지 않아 다음 흐름이 원장을 다시 읽어 묻는다. 원장이 사건 하나를 거절하면 그
  사건만 빠지고 사유를 `heymoa.live_context.relation_ledger_rejection`{reason} 로 센다.
- 색인은 열렸다는데 다시 읽은 스냅숏에 없는 명제는 그사이 닫힌 것이라 판정받은 것으로 적는다. 안 적으면
  폴링이 그 회의를 매번 집는다.

인스턴스가 둘이라 같은 회의를 겹쳐 들 수 있다. 색인은 `revision` 이 뒤로 가는 upsert 를 버린다. 관계 흐름은
판정 **전에** 회의 임대(`live_context_progress.relation_lease_*`, `relation_lease_seconds`)를 짧은 트랜잭션으로
잡고 끝나면 놓는다. 남이 쥐고 있으면 건너뛰고 `heymoa.live_context.relation_flow.skipped`{reason=leased} 로 센다.
막힌 신호의 끝점 변화는 회의별로 합쳐 두었다가 다음 tick 에 다시 임대를 잡는다 — 폴링은 판정 안 받은 명제만
집어 끝점 변화를 다시 찾지 못한다. 합쳐 둔 것과 같이 메모리에만 있어 프로세스가 죽으면 잃는다
(이 프로세스에서 도는 중이면 `running`). 판정 동안 연결을 쥐지 않으려고 세션 advisory
lock 대신 행 임대를 쓴다(APP-766). 원장은 길이 검사를 하지 않으므로 한 회의를 쓰는 쪽은 이 임대 하나다.

## 상태

AI 에 남는 실시간 상태는 노트당 `live_context_progress` 셋(워터마크·경계·lane 상태)과 시도 로그
`live_context_attempts` 하나다. 워터마크는 처리했거나 대기 칸으로 넘긴 마지막 sequence 다.

관계의 도착은 스냅숏의 열린 명제 중 관계 판정을 아직 안 받은 것이다(먼저 생긴 것부터 cycle 당
`relations.yml` 의 `max_arrivals`). 관계 이력에는 간선이 선 명제만 남으므로, 관계 없음으로
끝난 명제까지 `live_context_progress.relation_judged` 에 적어 다시 묻지 않는다. 직전 배치의 경계로
가르지 않아 재처리로 늦게 선 명제도 빠지지 않는다. 관계 흐름이 도착을 모을 때 읽는다.

관계 이력은 서버 관계 원장(`POST`·`GET /internal/v1/notes/{noteId}/relation-events`, `HttpRelationLedger`)에
쓴다(APP-922). 판정 바퀴 하나가 요청 하나이고 바퀴 식별자(`cycleKey`)가 멱등 키다. 실패한 묶음은 그대로 다시
보내지 않는다 — 다음 바퀴가 원장을 다시 읽고 이미 들어간 도착을 건너뛴다. 어댑터는 회의별 이력을
기억하고(최근 256 회의) 다음에는 마지막 순번 뒤(`since`)만 이어 받는다. heymoa-ai DB 의 `relation_events` 는
쓰지 않고 표만 남는다([ADR](../decisions/2026-10-06-relation-ledger-on-server.md)).

도착의 후보는 같은 cycle 의 도착·안건 전부에 검색 몫 `retrieval_candidates` 개를 더한 것이다. 검색 몫은
분류 선별과 같은 색인(`ShortlistIndex.measure_related`)·같은 RRF 가중치(`live.yml` 의 `retrieval`)로
도착마다 고르고, 질의는 도착의 본문과 근거 발화다. 색인 호출은 도착 수와 관계없이 관계 흐름 한 번에
하나이고, 의미 축은 도착이 색인에 가진 임베딩을 써서 임베딩을 새로 사지 않는다. 색인이 실패하면 최근순으로
덮지 않고 관계 흐름을 실패로 올려, 판정받은 것으로 기록되지 않은 도착을 다음 흐름(폴링)이 다시 묻는다.
도착과 열린 관계로 이미 이어진 명제는 방향과 관계없이 후보에서 뺀다 — 같은 쌍에 관계는 하나다(APP-922).
같은 바퀴의 앞 도착이 이미 가리킨 도착의 반대 방향 답은 반영할 때 `ALREADY_LINKED` 로 버린다. 원장에서 읽은
이력이 생애주기 규칙을 어기면 그 사건만 빼고 접어 `heymoa.live_context.relation_history_dropped` 로 센다.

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
| `gate` | 배치 게이트(`token_threshold` / `time_threshold_seconds` / `quiet_seconds`). 마지막 발화 뒤 `quiet_seconds` 가 지나면 시간 상한 전에 선다(APP-761, 재생에서 체감 p95 29→24초). 관계 판정이 cycle 밖이라 `LIVE_RELATIONS_ENABLED` 와 무관하다 ([ADR](../decisions/2026-09-29-live-batch-gate-without-relations.md)) | 300 / 20 / 6 |
| `poll_interval_seconds` | tick 주기 | 1 |
| `max_concurrency` | 태스크당 동시 cycle. 게이트웨이 기준이고 DB 몫과 무관하다 | 32 |
| `attempt_stale_seconds` | 열린 시도를 죽은 태스크의 것으로 보는 나이. 한 cycle 의 호출 마감 합(70초)보다 길게 둔다 | 180 |
| `delivery_limit` | 한 배치를 바로 다시 드는 횟수. 닿으면 `FAILED` 로 대기 칸에 옮긴다 | 3 |
| `reprocess_backoff_seconds` · `reprocess_backoff_max_seconds` | `FAILED` 구간을 다시 들기까지의 대기. 회차마다 두 배 | 30 / 1800 |
| `model_timeout_seconds` · `judge_timeout_seconds` | 호출 마감. 쓰기는 끝까지 간다 | 60 / 10 |
| `relation_timeout_seconds` · `relation_ledger_seconds` | 관계 판정 호출 하나의 상한 · 도착 모으기와 반영 한 단계의 상한 | 30 / 10 |
| `relation_max_concurrency` · `relation_poll_seconds` · `relation_notes_per_tick` | 흐름 하나의 동시 판정 · 폴링 주기 · 폴링 한 번이 띄우는 흐름 수 | 4 / 5 / 8 |
| `idle_lane_stop_seconds` | 끝이 오지 않은 채 전사가 멈춘 회의를 `STOPPED_IDLE` 로 내리기까지 | 86400 |
| `relation_backoff_seconds` · `relation_backoff_max_seconds` · `relation_retry_window_seconds` | 실패한 회의의 첫 물러남 · 상한 · 일시 장애를 다시 돌리는 창 | 5 / 300 / 21600 |
| `relation_lease_seconds` | 관계 흐름의 회의 임대. 흐름이 끝나면 놓으므로 태스크가 죽었을 때 그 회의의 관계가 멈추는 시간이다 | 300 |
| `judge_enabled` | Jev 필터와 Jev 관계 판정. 회의 본문이 판정 제공자로 나간다(2026-09-29 결정). 짝 검사는 가짜 모델에 decisions 가 없어 끈다 | 켬 |
| `LIVE_RELATIONS_ENABLED`(env) | 관계 흐름. 이력은 서버 관계 원장에 쓴다. 꺼지면 흐름을 세우지 않는다. 게이트는 바꾸지 않는다. 관계 흐름 실패·명제 수 급변 때만 끈다 | 켬 |

처리 지연 목표는 p95 15 초이고 지표이지 마감이 아니다. 15 초를 넘긴 배치는 느린 것이지 잃는 것이 아니며 손실 목표는 0 이다. 배치 대기를 더한 체감 지연(`heymoa.live_context.stage.duration` 의 stage `perceived`)의 목표는 p95 30 초다([ADR](../decisions/2026-09-28-live-stream-consumption.md)).

## 지표

`FAILED` 잔량과 같은 구간의 재처리 회차(`delivery=reprocess`) · `recover_run` 호출 수 · 판정 실패율 ·
처리 지연 p95 와 15 초 초과 비율 · 버림 비율(규칙·판정) · 분류 프롬프트 토큰 p95·최대 · 판정 질문 수와
잘린 수 · `candidate_index` 와 서버 명제 수의 차이. 자리는 `observability/live_dispatch.py`.

정밀 판정은 `observability/live_classifier.py` 가 그린다 — 판정 수(`live_context.precision.verdict`{verdict=kept·changed·dropped}) ·
실패(`live_context.precision.failure`{error_type}) · 호출 지표(`live_context.model.*`{call=precision}). 로그는 `실시간 정밀 판정:` 한 줄이다.

관계 흐름은 따로 그린다(`observability/live_relations.py`) — 흐름 지연(`relation_flow.duration`{trigger,outcome}) ·
합쳐 둔 신호(`relation_flow.coalesced`) · 건너뛴 폴링(`relation_flow.skipped`) · 흐름 실패(`relation_flow.failure`{stage,error_type}) · 도착의 답함·실패·넘김
(`relation_arrival`) · 관계 없음으로 닫은 사유(`relation_judge_failure`) · 관계 물음·잘림(`relation_question`).
관계 판정 모델 호출은 `heymoa.model.call`·`tokens`·`cost` 에 프롬프트 라벨 `none`(코드가 만든 지시)으로 셈해진다.

## 아직 어긋난 자리

- `LiveSnapshotDto` 이 `from_sequence`·`to_sequence`·`meeting_ended`·`context_from_sequence` 를 필드로 든다. 전부 `batch`·`boundary_sequence`·`window` 에서 파생되는 값이라 property 로 바꾸면 불변식 검사 넷이 셋으로 준다.
- `application/dto/live/` 직속 파일이 14개다. 하위 폴더로 가를 자리.
- public smoke 가 한 회차 판정이라 추론 없는 모델에서 케이스 열 곳이 회차마다 뒤집힌다(`docs/issues/APP-554-live-inner-cleanup/docs/eval.md`). 다수결이나 회차 평균으로 바꿀 자리.
- `LiveContextState` 가 문자열 키라 어느 노드가 어느 키를 채우는지 타입으로 못 잡는다.
- `TranscriptAnalysis*` 가 회의 뒤 분석의 이름인데 서버 계약에서는 실시간 lane 을 그렇게 부른다. 뒤집으려면 ADR 과 별도 이슈.
