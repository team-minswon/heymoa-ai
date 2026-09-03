# 실시간 lane — 흐름, 자리, 효율

회의 중 확정 전사를 배치로 묶어 모델에 보내고, 모델이 낸 명제 변경을 heymoa-server 원장에
적용하는 루프다. 루프가 둘이다. 분류 루프가 주인공이고, 피드 루프가 그 결과를 되받아 우리
색인을 채운다.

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
              ├ ApplyRequestWriter.write(...) → PreparedApply       build_apply_request
              ├ LiveProgressRepository.save_prepared(attempt)      DB (durable payload)
              ├ OutcomeWriter.apply_prepared → LiveRuns.apply_run   PUT …/runs/{runId}
              │   └ record_apply_result → commit_terminal(status, watermark)   DB
              └ [PROCESSED] TranscriptUnits.record_batch           DB
```

분류 노드 넷 (`agent/live/graph.py`). 노드 사이는 `LiveContextState` 딕셔너리로 넘어간다.

| 노드 | 무엇 | 자리 |
|---|---|---|
| build-context | 스냅샷 → `ModelInput(window, batch)`. 앞 맥락은 300토큰 예산 | `inputs/context.py` (infra glue) |
| retrieve | `build_retrieval_query` → `ShortlistIndex.measure_axes` → `retrieve_proposals` (RRF, 12칸·1,500토큰) | `application/services/live/retrieval.py` |
| invoke-model | `render_model_input` → 프롬프트, `build_output_schema` → 구조화 출력 | `inputs/render.py`, `model_io/` |
| validate-resolve | `parse_output` → `ProposalOutput` → `derive_changes` → `Change`·`Dropped` | `resolve.py` → `application/services/live/derive_changes.py` |

## 피드 루프 — 별도 주기, 상한 4로 동시

```
ProposalChangeWorker.tick()
└ ProposalChangeService.tick() → FeedTickReport
  └ _drain_pages(FeedPosition) → FeedNoteReport
      ├ ProposalChangeFeed.changes(note_id, since, limit)   GET proposal-changes
      ├ ProposalIndex.upsert_proposals(note_id, revisions)   DB
      ├ LiveFeedProgress.save_cursor(note_id, cursor)
      ├ ProposalIndex.fill_embeddings(note_id, limit)        임베딩 API + DB
      └ [끝] LiveFeedProgress.stop_feed(note_id)
```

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

- `ClassificationSnapshot`·`CandidateHead` 가 남아 있어 `inputs/context.py` 와 `server/live_mapping.py` 가 옛 모양(`snapshot_key` 자리 채움, `ordinal` 목록 순서)을 만든다. `Utterance`·`Proposal` 로 갈아끼우면 둘 다 사라진다.
- `LiveContextState` 가 문자열 키라 어느 노드가 어느 키를 채우는지 타입으로 못 잡는다.
- `TranscriptAnalysis*` 가 회의 뒤 분석의 이름인데 서버 계약에서는 실시간 lane 을 그렇게 부른다. 뒤집으려면 ADR 과 별도 이슈.
- 서버 #193 이 내려오면 회수 GET 이 거절 run 에 200 + `rejectionReason` 을 준다. `RunBody`·`recover_run` 이 그때 바뀌어야 새 서버에서 lane 이 안 선다.
