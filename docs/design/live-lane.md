# 실시간 lane — 흐름, 자리, 효율

회의 중 확정 전사를 배치로 묶어 모델에 보내고, 모델이 낸 명제 변경을 heymoa-server 원장에
적용하는 루프다. 루프가 둘이다. 분류 루프가 주인공이고, 피드 루프가 그 결과를 되받아 우리
색인을 채운다.

> **이 문서는 지금 도는 것을 적는다.** 여기를 어떻게 바꿀지는
> [APP-600 의 구조 제안](../issues/APP-600-live-proposition-retrieval/live-architecture.md)에 있다 —
> cycle 당 호출을 둘로 접고, 논의 주제를 안건 명제가 아니라 상태로 들고, 회의 진행 신호를
> 그 상태에서 코드로 판정하는 안이다. 무엇을 재서 그렇게 보는지는
> [실험 사양](../issues/APP-600-live-proposition-retrieval/experiment-charter.md)이 갖는다.
> **사람이 확인하기 전까지 제안이고, 운영 정본은 안 바뀐다.**

## 분류 루프 — 1초 주기, 회의별 동시

```
LiveDispatchWorker.tick()
└ LiveDispatchService.tick() → DispatchTickReport
  ├ discover_notes(LiveSource, LiveProgressRepository) → Discovery
  │   ├ LiveSource.discover_meetings()                     GET transcript-cursors
  │   └ LiveProgressRepository.pending_note_ids()          DB
  └ LiveDispatchService._tick_note(DiscoveredNote) → DispatchNoteReport
      ├ LiveProgressRepository.load_state(note_id) → LiveNoteState
      ├ [미해결 attempt] AttemptExecutor.recover_attempt(attempt)
      │   └ OutcomeWriter.recover_attempt → LiveRuns.recover_run   GET …/runs/{runId}
      └ [없음] LiveDispatchService._start_attempt
          ├ LiveSource.load_segments(note_id, after)               GET transcript?after=
          ├ select_batch(page, now, 문턱) → TOKEN · TIME · BOUNDARY  (없으면 이번 tick 은 쉼)
          └ AttemptExecutor.execute_attempt(pending, expected) → DispatchExecutionReport
              ├ LiveRuns.load_snapshot(note_id, from, to)          GET …-snapshot
              ├ ContextClassifier.classify(snapshot, run_key)      LangGraph 4노드 (아래)
              ├ ApplyRequestWriter.write(snapshot, result) → bytes  build_apply_request
              ├ LiveProgressRepository.save_prepared(attempt)      DB (durable payload + record)
              ├ OutcomeWriter.apply_prepared → LiveRuns.apply_run   PUT …/runs/{runId}
              │   └ record_apply_result → commit_terminal(status, watermark)   DB
              └ [PROCESSED] TranscriptUnits.record_batch           DB
```

전사를 읽기 전에 읽을 것이 있나부터 본다. 목록(discovery)은 녹음 세션이 살아 있거나 막 끝난
회의만 준다. 목록에 있는데 `maxSequence` 가 watermark 를 안 넘었으면 읽지 않는다(말 없는 녹음).
목록에 없이 원장에만 밀린 회의는 중지된 회의라, 빈 답이 이어지면 1·3·7… tick 을 건너뛰다
5분(`live.max_unlisted_skips`)에서 멈춘다. 쉬는 tick 은 잠금을 잡기 전에 센다.
녹음이 다시 시작되거나 종료되면 목록에 다시 올라 다음 tick 에 읽는다. 목록을 못 읽은 tick 은
건너뛰지 않는다.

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
다는 것은 문법에서 불가능하다. 연산별 인용 role 표(`domain/value_objects/change.py::_CITATION_ROLES`)는
여섯 연산 전부에 `REFERENCES` 를 허용한다 — `RETRACT` 만 빠져 있어 앞 맥락을 참조한 CLOSE 가 조용히
버려지던 것을 APP-539 가 열었다(`docs/issues/APP-539-retraction-threshold/docs/eval.md`). 스냅샷 불변식은 `LiveSnapshot` 이 만들 때 검사하고, 서버 응답이
어기면 어댑터가 `LiveContractError` 로 옮겨 lane 이 선다.

## 피드 루프 — 별도 주기, 상한 4로 동시

```
ProposalChangeWorker.tick()
└ ProposalChangeService.tick() → FeedTickReport
  ├ FeedPacing.select_due(positions)                        빈 답이 이어진 회의는 건너뜀
  └ SingleFlight.claim("proposal-feed:{note_id}")           못 잡으면 lock_missed, 실패 아님
    └ _drain_pages(FeedPosition) → FeedNoteReport
      ├ ProposalChangeFeed.changes(note_id, since, limit)   GET proposal-changes
      ├ ProposalIndex.upsert_proposals(note_id, revisions)   DB, 낡은 revision 은 안 덮음
      ├ LiveFeedProgress.save_cursor(note_id, cursor, previous)   남이 옮겼으면 거기서 멈춤
      ├ ProposalIndex.fill_embeddings(note_id, limit)        임베딩 API + DB
      └ [끝] LiveFeedProgress.stop_feed(note_id)
```

인스턴스가 둘이라 겹침을 세 겹으로 막는다. 회의별 advisory lock 이 주기 하나 동안 한 인스턴스만
받게 하고, 뚫려도 커서는 읽은 값에서만 옮기며(불투명 문자열이라 비교 대신 compare-and-set),
색인은 `revision` 이 뒤로 가는 upsert 를 버린다.

server 는 회의를 저절로 끝내지 않는다. 녹음을 멈추고 아무도 종료를 안 누른 회의는 경계가 안 서서
피드 대상에 계속 남는다. 빈 답이 이어지면 건너뛰는 주기를 1·3·7… 로 늘려 `max_idle_skips`
(5초 주기에서 10분)에서 멈춘다. 피드 행은 apply 만 만들고 apply 뒤에 watermark 가 오르므로,
watermark·커서·처리 완료 여부 중 하나라도 바뀌면 곧바로 원래 주기로 묻는다.

## 상태

`AttemptStatus` 의 전이 규칙은 `domain/value_objects/live_dispatch.py` 가 갖는다 —
`is_unresolved`·`is_terminal`·`advances_watermark`, `next_retry_count`, `same_terminal_result`,
`next_watermark`. 저장소(`persistence/live/`)와 테스트 대역은 같은 함수를 부른다.

```
PREPARED ──apply──▶ PROCESSED · ABANDONED · STALE     (terminal, 앞 둘은 워터마크 전진)
    │  └─결과 불명─▶ UNKNOWN_APPLY_RESULT ─회수─▶ terminal
RETRYABLE_FAILURE ─payload 전 실패, 횟수만─▶ PREPARED 로 승격  (3회면 ABANDONED)
```

lane 이 서는 자리: 인증 → `BLOCKED_AUTH`(재기동으로만 해제), 계약 → `BLOCKED_CONTRACT`(배포로만
해제), 노트 사라짐 → `STOPPED_NOT_FOUND`. 일시 실패는 다음 tick 이 다시 받는다.

## 효율

| 항목 | 지금 | 값 |
|---|---|---|
| tick 당 바깥 왕복 (정상 경로) | 서버 GET 3 (cursors·transcript·snapshot) + PUT 1, 모델 1, 임베딩 1, DB 4~5 | 회의 수에 비례. 1초 주기라 회의 30개면 초당 서버 요청 120 |
| 스냅샷 재읽기 | 매 cycle 앞 맥락 40줄과 열린 명제 전부를 서버에서 | 명제 본문은 우리 색인에도 있어 두 경로. 서버가 정본이라 두는 것이지만 명제가 76개까지 쌓인 회의에서 응답이 커진다 |
| 문서 임베딩 | cycle 밖, 피드 tick 안 | cycle N 의 명제가 의미 축에 서는 것은 피드 한 tick 뒤. 그 사이 식별자 축이 메운다. 공백의 크기는 `ShortlistReport.unindexed` |
| 분류 대기 | 배치 문턱(토큰·시간·경계) | 짧은 발화가 이어지면 시간 문턱까지 기다린다. 문턱은 `policies.live` |

## 아직 어긋난 자리

- `LiveSnapshot` 이 `from_sequence`·`to_sequence`·`meeting_ended`·`context_from_sequence` 를 필드로 든다. 전부 `batch`·`boundary_sequence`·`window` 에서 파생되는 값이라 property 로 바꾸면 불변식 검사 넷이 셋으로 준다.
- `application/dto/live/` 직속 파일이 13개다. 하위 폴더로 가를 자리.
- `_Classified.started_at`·`completed_at` 을 읽는 곳이 없다. 지우려면 시계를 순서대로 흉내 내는 테스트 열 곳이 같이 움직인다.
- `live_context_attempts.snapshot_key`·`payload_hash` 칸은 새 앱이 안 쓴다. 되돌린 앱을 위해 한 배포 두고 다음 배포의 마이그레이션이 지운다.
- `live_context_attempts.record` 에 주기마다 모델 입력의 번호 표와 변경·탈락이 `CycleRecord`(`schema_version`) 로 남는다. 조립이 실패해도 주기는 가고 오류 종류만 남는다. 회의 하나를 되짚는 경로는 `scripts/live_cycles.py` 다.
- public smoke 가 한 회차 판정이라 추론 없는 모델에서 케이스 열 곳이 회차마다 뒤집힌다(`docs/issues/APP-554-live-inner-cleanup/docs/eval.md`). 다수결이나 회차 평균으로 바꿀 자리.
- `LiveContextState` 가 문자열 키라 어느 노드가 어느 키를 채우는지 타입으로 못 잡는다.
- `TranscriptAnalysis*` 가 회의 뒤 분석의 이름인데 서버 계약에서는 실시간 lane 을 그렇게 부른다. 뒤집으려면 ADR 과 별도 이슈.
