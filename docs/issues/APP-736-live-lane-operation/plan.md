# 실시간 명제 분리·연결 운영 — 구현 순서 (바닥부터)

- 이슈: [APP-736](https://linear.app/minswon/issue/APP-736) — 부모 [APP-600](https://linear.app/minswon/issue/APP-600)
- spec: docs `docs/app-736/live-lane-operation:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-736/spec.md` @ `68cf03a`
- 프로젝트 브랜치: `pro-48/명제-관계-온톨로지-재정립 ← dev` (아직 원격에 없음. 부모 APP-600 이 마감할 때 만든다)
- APP 브랜치: `feat/app-736/live-lane-operation` ← `feat/app-600/live-proposition-retrieval` (부모 APP 브랜치, `origin` 에 `8e41896c`)
- 병합: APP-736 → 부모 `feat/app-600/…` 로 PR 없이 squash(`merge-worktree.sh`), 부모 → `pro-48/…` squash, PRO → dev rebase. 마지막 관문과 짝 검사를 통과한 뒤
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. apply 의 `drops` 는 자유 형식 배열, revision `metadata` 는 서버가 해석하지 않는 JSONB(`V44__proposal_ledger.sql`). 서버 `runId` 멱등(ADR-0008)은 그대로 쓴다. 관계 사건은 `infrastructure/server/relation_ledger.py` 가 서버 임시 브랜치 API 를 상대로 짝 검사를 통과한 적이 있다. 새 채널 `heymoa:live:{noteId}` 는 `asyncapi-server-ai.yml` 에 없다 — 서버 임시 브랜치가 발행을 넣을 때 미러하고 그 전엔 소비자 스위치 꺼짐 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 전부 `docs/issues/APP-600-live-proposition-retrieval/worklog.md` 의 회차 파일(`~/heymoa-experiments/student/`)에서. 95 세션 재생은 `e1-95-B300-40-1.jsonl`(cycle 3,335, p95 7.4 초, 15 초 초과 0.39%). 구조 진단의 줄 수는 주석을 뺀 코드 줄이다(`service.py` 369 · `execution.py` 366 · 회수·정합 224) |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 호출자: `container/lanes.py` 의 `live_dispatch`·`_relations`·`proposal_changes`, `container/__init__.py` 의 `_build_valkey`, `workers/live_dispatch.py`·`workers/proposal_changes.py`, `main.py` 의 워커 기동. 저장소: `persistence/live/{rows,repository,statements,transitions,feed}.py`·`reconciliation/`. 마이그레이션 `0018`(attempts 열 삭제·`delivery_count` 추가, progress 의 `feed_cursor`·`feed_stopped` 삭제). 더블: `tests/doubles/ports.py`·`live_context.py`·`live_progress/`, `tests/replay/{session,ledger,cli}.py` 가 `select_batch`·상태 전이를 부른다. 짝 검사 `tests/e2e/pair/`(서버 임시 브랜치로 `heymoa-app:local` 빌드). 채팅 lane 의 `ValkeyTurnStream` 은 건드리지 않는다 |
| 되돌리기 | 복구 비용은 얼마인가 | 소비자·재처리·Jev·관계는 정책 스위치. 마이그레이션은 열 삭제라 down 가능하되 지운 payload 는 안 돌아온다(서버 run 이 정본이라 필요 없다). 피드 루프 제거는 되돌리지 않고 정합성 폴링이 색인 빈 자리를 채운다. TypeSafe 전송은 되돌릴 수 없어 열린 질문 답 뒤에만 켠다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | **둘 안 났다.** ① 회의 본문 TypeSafe 전송 — 6 단계 이후의 Jev 스위치를 그 답 뒤에 켠다. ② 서버 임시 브랜치의 스트림 발행(발행 표시 ＋ 스위퍼, V45 `published_at` 모양)·「적용 0」 시점과 메시지 필드 — 4 단계 소비자는 스위치 꺼짐으로 두고 정합성 폴링만으로 돌게 만들며, 필드는 `tests/e2e/pair` 에서 서버 임시 이미지와 맞춘다. 둘 다 구현 순서를 막지 않는다. 사용자가 더한 조건 둘 — 손실 0(실패는 반드시 재처리)·프롬프트와 질문 수 폭발 확인 — 은 4·8·9 단계에 들어 있다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/domain/value_objects/live_dispatch.py` | `AttemptStatus` 6 종, `next_retry_count`·`same_terminal_result`·`next_watermark` | 상태 셋(`STARTED`·`PROCESSED`·`FAILED`)과 `is_exhausted(delivery_count, limit)`·`next_attempt_at(round, base, cap)`(두 배 backoff)·`next_watermark` 만 남긴다 |
| `src/heymoa/application/dto/live/dispatch.py` · `transitions.py` | `PendingAttempt`·`PreparedAttempt`·durable 전이 6 종 | 시도 하나(`Attempt`: note·구간·상태·배달 횟수·실패 사유)로. 전이 dto 삭제 |
| `src/heymoa/application/interfaces/live/progress.py` · `events.py`(신규) | 진행 저장소 port | `save_started`·`record_processed`·`record_failed`·`find_failed`(로그) / 스트림 소비 port `LiveEvents`(`read_batch`·`acknowledge`·`claim_stale`·`publish_reprocess`) |
| `src/heymoa/application/policies/runtime.py` `LiveLanePolicy` | 게이트·폴링·`cycle_deadline_seconds`·`reconciliation_seconds`·`max_republish_failures` | 게이트·`model_timeout_seconds`·`judge_timeout_seconds`·`reconcile_poll_seconds`·`delivery_limit`·`reprocess_backoff_seconds`(시작·상한)·스위치 둘(events·judge. 관계는 `LIVE_RELATIONS_ENABLED` 가 이미 있다). 마감·재발행 필드는 읽는 코드가 사라지는 3·5 단계에서 삭제 |
| `src/heymoa/application/services/live_dispatch/service.py` · `execution.py` · `outcomes.py` · `deadlines.py` · `attempt.py` · `discovery.py` | tick·실행·회수·마감 재생·discovery 휴리스틱 | `service.py`(tick: 깨어난 노트 → 배치 → cycle → ack, 정합성 폴링) · `cycle.py`(스냅숏 → 분류 → 규칙 → Jev → apply → 색인, 호출 timeout 만) · `outcomes.py`(apply 결과 → PROCESSED/FAILED, 변경 0 은 ack). `deadlines.py`·`attempt.py` 삭제, `discovery.py` 는 정합성 폴링용으로 축소 |
| `src/heymoa/application/services/live/screening.py` | (신규) | 「바로 앞이 물음인 발화의 명제」 규칙과 물음 판정(순수 함수). 한 곳에서만 써서 한 모듈 |
| `src/heymoa/application/interfaces/live/judge.py` · `policies/judgement.py` | (신규) | 명제·관계 판정 port `PropositionJudge`(cycle 질문 묶음 → 점수) · 문턱·`max_targets`·`max_questions_per_call`·실패 기본값 |
| `src/heymoa/infrastructure/llm/decisions.py` · `startup.py` | (신규) · provider 허용 검사 | OpenRouter decisions httpx 클라이언트 `JevDecisions`(자기 timeout, 오류는 `Live*Error`) · 판정 자리도 허용 검사를 지난다 |
| `src/heymoa/infrastructure/agent/live/relations/jev_judge.py` · `relations/stage.py` | LLM 판정, 도착마다 호출 | `RelationJudge` 의 Jev 구현 · `stage.py` 를 `prepare(cycle)`·`settle(answers)` 로 쪼개 필터 질문과 한 호출에 싣는다 |
| `src/heymoa/infrastructure/persistence/live/{rows,repository,statements}.py` · `transitions.py` · `feed.py` · `reconciliation/` · `migrations/versions/0018_live_attempt_log.py` | 상태 기계 저장소·정합 | attempts 를 로그로(열 삭제·`delivery_count`), progress 에서 피드 열 삭제. `transitions.py`·`feed.py`·`reconciliation/` 삭제 |
| `src/heymoa/infrastructure/persistence/live_events.py`(신규) | — | `LiveEvents` 의 Valkey Streams 구현(`XREADGROUP`·`XACK`·`XAUTOCLAIM`·`XADD`). 채팅 `turn_stream.py` 와 같은 클라이언트를 받는다 |
| `src/heymoa/application/services/proposal_changes.py` · `workers/proposal_changes.py` · `container/lanes.py` `proposal_changes` | 피드 루프 | 삭제. 색인은 `cycle.py` 가 apply 응답으로 그 자리에서(`ProposalIndex` port 그대로) |
| `src/heymoa/infrastructure/server/apply_request.py` | changes·drops → wire | revision `metadata` 에 점수 필드. 버림 사유 `SCREENED_ANSWER`·`SCREENED_JUDGE`(서버 `drops` 는 자유 형식) |
| `src/heymoa/infrastructure/container/lanes.py` · `workers/live_dispatch.py` · `main.py` | 조립·1 초 tick | 소비자 있으면 이벤트로 깨움 ＋ 정합성 주기, 없으면 정합성 주기만. Jev·관계 스위치 조립 |
| `src/heymoa/infrastructure/observability/live_dispatch.py` · `live_classifier.py` | 지표 | 배달 횟수 초과·`recover_run`·pending 체류·판정 실패율·지연·버림 비율·15 초 초과 비율·run 없이 ack 한 배치 수 |
| `src/heymoa/infrastructure/policies/heymoa.yml` · `docs/decisions/<날짜>-live-stream-consumption.md` · `docs/README.md` · `docs/design/live-lane.md` | 정책 값·문서 | 새 값·ADR(되돌리기 조건 포함)·설계 문서 전면 갱신 |
| `tests/doubles/ports.py` · `tests/doubles/live_progress/` · `tests/replay/{session,ledger,cli}.py` · `tests/unit/application/live*` · `tests/unit/infrastructure/persistence/*live*` | 옛 상태 기계 기준 | 로그·스트림 대역으로 교체. 재생기는 스트림 대역 위에서 같은 cycle 코드를 돈다 |
| `tests/e2e/pair/test_live_lane.py` | (신규) | 발행 → 소비 → apply → ack, 소비자 재기동 뒤 pending 재처리, 변경 0 배치, Jev 끊김, 관계 켬 |
| `tests/unit/infrastructure/config/test_policies.py` · `tests/unit/benchmarks/experiment/test_candidate_governance.py` | 실패 2·mypy 6 | 1 단계에서 닫는다 |

배치 판단(`writing-code.md` 세 물음): 시도 상태와 소진 규칙은 프레임워크 없이 참이라 domain. 배치 게이트·필터·문턱·소비 순서는 정책과 port 호출이라 application. Valkey·OpenRouter·httpx 는 바깥 형식이라 infrastructure 어댑터. 스트림 소비 port 는 부르는 쪽이 쓰는 넷(`read_batch`·`acknowledge`·`claim_stale`·`publish_reprocess`)만 갖는다(I 원칙).

## 순서

각 단계는 스위치나 대역으로 독립 검증한다. 3~5 단계가 바닥이고, 이 셋이 끝나면 옛 상태 기계와 피드 루프가 사라진다.

### 1. 브랜치 결함 정리

- 바꾸는 것: `test_policies.py` 실패 둘, `test_candidate_governance.py` mypy 6 건
- 검증: `uv run pytest tests/unit/infrastructure/config -q -p no:cacheprovider && uv run mypy`
- 되돌리기: 커밋 revert

### 2. 정책 값·ADR·설계 문서

- 바꾸는 것: `LiveLanePolicy` 새 필드(호출 timeout 둘·정합성 주기·배달 상한·스위치 셋), `heymoa.yml`, ADR 한 장(스트림 소비·시도 로그·마감 분리의 되돌리기 조건), `docs/README.md` 결정 표, `docs/design/live-lane.md` 를 새 흐름으로
- 검증: `uv run pytest tests/unit/infrastructure/config tests/unit/application/live -q -p no:cacheprovider`
- 되돌리기: 커밋 revert

### 3. 시도를 로그로 — domain·dto·저장소·마이그레이션

- 바꾸는 것: `live_dispatch.py` 상태 셋과 `is_exhausted`, `Attempt` dto, 저장소 port·`repository.py`·`statements.py`·`rows.py`, 마이그레이션 `0018`, `transitions.py`·`reconciliation/` 삭제, 대역 교체. 이 단계에서 `service.py`·`execution.py` 는 새 저장소 위에서 돌도록 최소로만 고친다(마감 재생 장치 제거)
- 검증: `uv run pytest tests/unit/application/live_dispatch tests/unit/infrastructure/persistence -q -p no:cacheprovider` 와 `TEST_POSTGRES_PORT=… uv run pytest tests/integration -m "integration and not eval" -q`
- 되돌리기: 마이그레이션 down ＋ 커밋 revert. 지운 payload 는 안 돌아오지만 서버 run 이 정본
- 구현에서 정한 것(리뷰 뒤): 0018 은 배포 시점에 끝까지 처리하지 못한 회의의 옛 실패만 재처리 시각을 채운다 — 끝난 회의는 회의 뒤 분석이 이미 돌아 `MIGRATED` 기록으로 둔다(사용자 결정, 손실 0 은 새 lane 부터). downgrade 는 처리된 행의 payload 를 빈 값으로 채운 뒤 옛 제약을 건다(옛 앱은 payload 를 미해결 회수에만 읽음). [리뷰](review.md) 3·5 회차

### 4. 스트림 소비 port·Valkey 어댑터·정합성 폴링

- 바꾸는 것: `interfaces/live/events.py`, `persistence/live_events.py`, `service.py` 의 tick 을 「깨어난 노트 처리 ＋ 정합성 폴링 ＋ 재처리 relay」로, `discovery.py` 축소, `workers/live_dispatch.py`·`lanes.py`·`main.py` 조립. 재처리 relay 는 `FAILED` 로그(outbox)에서 `next_attempt_at` 이 지난 구간을 **원래 메시지 단위**로 다시 XADD 하고 `republished_at` 을 표시한다 — 게이트가 다시 자르게 하고, 폴링이 겹쳐도 한 창에 한 번만. 회의 종료 메시지는 같은 relay 를 한 번 더 부른다. 소비자 스위치 기본 꺼짐(서버 발행 전). 테스트는 스트림 대역(메모리)과 실제 Valkey(통합)
- 검증: 단위 ＋ `TEST_POSTGRES_PORT=… uv run pytest tests/integration -m "integration and not eval" -q -k live_events`
- 되돌리기: 스위치 끔이면 정합성 폴링만으로 지금과 같다
- 구현에서 정한 것: 사건 필드는 `kind`·`sequence`·`segmentId`·`text`·`finalizedAt`·`reprocess`·`boundarySequence`·`fromSequence`·`toSequence`(`persistence/live_events.py` 의 `encode_*`). 발행하는 쪽은 노트를 `heymoa:live:pending` 집합에도 올린다 — 끝난 회의는 서버 목록에도 밀린 진행에도 없어서 이것 없이는 그 노트의 스트림을 아무도 안 읽는다. 재처리 relay 는 `intake.py` 가 갖고 스트림이 있으면 소비자 스위치와 무관하게 돈다(우리 스트림에 우리가 넣는다). **워커를 스트림으로 깨우는 것(XREAD BLOCK)은 서버 발행이 들어올 때 함께 넣는다** — 그 전엔 1 초 tick 이 Valkey 를 읽고 REST 는 정합성 주기에만 나간다

### 5. cycle 정리와 피드 루프 삭제

- 바꾸는 것: `execution.py` → `cycle.py`(스냅숏 → 분류 → apply → 색인, 호출 timeout 만), `outcomes.py` 를 apply 결과 셋으로, 변경 0 배치는 ack 만(정책 스위치, 서버 임시 브랜치가 「적용 0」을 받으면 보냄), `proposal_changes.py`·`workers/proposal_changes.py`·`feed.py` 삭제, progress 피드 열 삭제(3 단계 마이그레이션에 포함), `deadlines.py`·`attempt.py` 삭제
- 검증: 단위 ＋ `tests/replay/cli.py` 재생(`e1-sessions-12.jsonl`)이 같은 cycle 코드로 돌고 명제 수가 `e1-A-1.jsonl` 과 같은 자릿수, 통합
- 되돌리기: 어렵다. 이 커밋은 사람이 diff 를 보고 넘긴다(`dividing-the-work.md`)
- 구현에서 정한 것: apply 응답은 명제 id 를 안 싣는다. 그래서 색인은 cycle 머리에서 **서버 스냅숏의 명제**로 쓰고, 마지막 배치 뒤 재조회와 임베딩은 처음엔 cycle 끝에 두었다가 cycle 밖 색인 작업으로 옮겼다(아래 「색인 분리」). 변경 0 배치는 apply 를 생략하지 않는다 — 서버는 변경 0·버림 있는 run 을 `REJECTED_OUTPUT` 으로 닫고 run 을 남기므로, AI 가 그것을 「적용 0」(처리)으로 읽고 회의 뒤 준비 판정도 그 run 을 성공 반영으로 센다. 생략하면 서버에 run 이 없어 준비 판정이 구간을 못 덮는다. 재생은 `tests/replay/lane.py` 가 `LiveDispatchService` 를 서버 자리 대역(벤치마크 원장) 위에서 그대로 돈다
- 구현에서 정한 것(dev 반영 뒤, 증분 조회): 앞 맥락은 AI 가 배치로 남긴 줄로 채우고 서버에는 배치와 명제만 묻는다(`load_batch_snapshot`). 남긴 줄이 구간을 못 덮으면 그 cycle 만 전처럼 묻는다. 색인은 새 명제와 판이 오른 명제만 쓴다 — 실제 회의 12 개에서 매 cycle upsert 가 최종 명제의 32 배였다
- 구현에서 정한 것(리뷰 뒤, 색인 분리): 마지막 배치 뒤 재조회와 임베딩을 cycle 밖 색인 작업(`LiveIndexService`·`LiveIndexWorker`, `index_interval_seconds`)으로 옮겼다 — 위 줄의 재조회·임베딩을 대신한다(사용자 결정). 끝난 회의는 진행 표 `processed_at`·`indexed_at` 으로 찾고 실패하면 다음 주기가 다시 한다. 0018 에 부분 색인 셋(따라잡을 회의, 두 테이블의 미임베딩 행)을 더했다. 이유는 [리뷰](review.md) 1 회차 P1·P2(마지막 배치 뒤 색인 영구 누락, 임베딩이 잠금·ack 경로 안). 흐름은 `docs/design/live-lane.md` 「색인」

### 6. 답변 규칙·명제 판정 port·Jev 클라이언트·허용 provider

- 바꾸는 것: `screening.py`, `interfaces/live/judge.py`, `policies/judgement.py`, `llm/decisions.py`, `startup.py`, `heymoa.yml` `allowed_providers` 에 `typesafe`, 대역, httpx MockTransport 단위 테스트(정상·실패·timeout). **Jev 스위치 기본 꺼짐**(열린 질문 ① 답 뒤에 켬)
- 검증: `uv run pytest tests/unit/application/live tests/unit/infrastructure/llm tests/unit/infrastructure/container -q -p no:cacheprovider && uv run lint-imports --cache-dir .cache/import-linter`
- 되돌리기: 스위치 끔
- 구현에서 정한 것: 판정 port 는 이름 붙은 재료(`state`)와 물음 묶음을 받는다. 물음 규칙(`is_question`)은 domain, 답변 규칙은 application, 판정자 재료의 모양은 어댑터가 정한다. `allowed_providers` 는 건드리지 않았다 — decisions 엔드포인트는 채팅 provider 라우팅을 안 탄다. 판정자는 `judge_enabled` 가 켜져 있을 때만 조립한다

### 7. Jev 필터 적용과 점수 metadata

- 바꾸는 것: `cycle.py` 에서 새 명제를 한 질문 묶음으로 판정, 문턱 아래는 `SCREENED_JUDGE`, 통과분 점수를 `apply_request.py` 가 metadata 에. 실패는 전부 통과
- 검증: 단위 ＋ 재생으로 통과 칸 −40%, g8 살릴 것 손실(`handwork.py`) < 10%
- 되돌리기: 문턱 0 이면 전부 통과. 스위치 끔
- 구현에서 정한 것: 점수는 apply wire 의 `metadata` 가 아니라 시도 로그의 주기 기록(`screening`)에 남긴다 — 내부 학습용이라 서버에 보낼 이유가 없다. 답변 규칙은 판정 정책의 스위치(`answer_rule`, 기본 켬)다
- 구현에서 정한 것(물음): 한 문장으로 다섯 종류를 묻던 물음을 종류마다 이름과 기준 둘(`live.yml` `judge.criteria`)로 나눴다. 판정 축은 「일반 지식인가, 이 팀의 것인가」 — 이 팀의 계획·기능, 질문에 답하며 밝힌 방향은 남기고 강의 지식·다른 회사 일화·화면 항목 읽기는 버린다. 기준이 없는 종류는 묻지 않고 통과. 같은 모델 출력에 옛·새 물음을 물어 갈린 명제를 읽어서 정했고, 수치는 조정에 쓴 96 건 위라 낙관된 값이다
- 구현에서 정한 것(인사이트): 인사이트는 수업·멘토링에서 설명한 지식·조언과 다른 회사 사례의 교훈도 받는다(사용자 결정). 결정·할 일·현안·현황은 그대로 「이 팀의 것인가」로 가린다. 같은 출력으로 재면 인사이트 180 건이 새로 남고 결정·할 일 판정은 그대로다
- 남은 것: 결정이 적은 원인은 필터가 아니라 모델이다(결정·할 일을 안 거른 조건도 회차당 약 15, 거름 없음 약 29). 분류 프롬프트에 같은 축을 넣는 조건과 모델에게 보이는 기존 명제만 바꾸는 조건을 필터를 끈 채 따로 재야 원인이 갈린다. 수업·멘토링 지식은 인사이트로 받기로 정했다(아래 「인사이트」)
- 구현에서 정한 것(dev 반영): APP-600 과 함께 dev 위로 옮겼다. dev 의 실시간 lane 고침은 새 구조로 옮겼다 — 잠그기 전 거르기(APP-741)·녹음 멈춘 회의 쉬기·게이트 기다리는 꼬리·검증 한 겹·실패 표 하나(`lane_status_for`, cycle 의 표도 이것으로)·격리 로그 접기(`RepeatedFailureLog`)·로그 레벨(`FAILED` 는 WARNING). 거르기는 재처리를 막지 않게 좁혔다(위 설계 문서 흐름 절). 피드 전용 고침(`feed_pacing`·피드 정책)은 피드와 함께 지웠다. 0018 이 옛 `ABANDONED` 를 `FAILED` 로 옮기므로 준비 판정은 `REJECTED_OUTPUT`×`FAILED` 도 읽힌 구간으로 센다(APP-637)
- 구현에서 정한 것(dev 반영 뒤): 잠그기 전 거르기가 재발행 주기만 보고 할 일 없는 회의를 30 초마다 잠갔다. 상태 일괄 읽기에 다시 들 때가 된 대기 칸(`waiting_due`)을 싣고, 대기 칸이 없는 회의는 주기와 무관하게 잠그지 않는다

### 8. 관계 판정 Jev 와 한 호출 묶기

- 바꾸는 것: `relations/stage.py` 를 `prepare`·`settle` 로, `jev_judge.py`, `relations.yml`·`policies/relations.py` 스위치·문턱·`max_targets`, `cycle.py` 에서 필터 질문과 관계 질문(직전 배치 도착)을 한 `JevDecisions` 호출에, `_relations` 조립 스위치, `LIVE_RELATIONS_ENABLED` 기본 켬
- 검증: 단위(질의 조립·답 분배·실패 시 관계 없음·**질문 수가 `max_questions_per_call` 을 넘으면 `priority` 순으로 잘리고 잘린 수가 보고에 남는다**) ＋ 실험 실행기 `REL_JUDGE=jev` 와 `calls.py`(LLM 1)·`graph_stats.py`(커버리지 ≥ 55%)·cycle 당 질문 수 분포(상한 값을 여기서 정한다)
- 되돌리기: 스위치를 `llm` 으로
- 구현에서 정한 것: 필터 물음과 한 호출로 묶지 않고 도착 명제마다 Jev 호출 하나로 둔다(`JevRelationJudge`). Jev 호출은 LLM 예산에 안 들므로(09-28) 묶는 이득이 호출 수가 아니라 지연뿐이고, `stage` 를 가르는 변경보다 작다. 관계 단계는 1 초 기록 상한이 아니라 자기 상한(`relation_timeout_seconds`)으로 돈다. `LIVE_RELATIONS_ENABLED` 기본값은 판정자 스위치와 함께 켠다(본문 전송 결정 뒤)

### 9. 짝 검사와 성공 기준

- 바꾸는 것: `tests/e2e/pair/test_live_lane.py` 여섯 시나리오(발행 → 소비 → apply → ack · 소비자 재기동 뒤 pending 재처리 · **모델 호출을 강제로 실패시킨 배치가 배달 상한 뒤 `FAILED` 로 옮겨지고 backoff 뒤 relay 가 재발행해 `PROCESSED` 가 된다** · 변경 0 배치 · Jev 끊김 · 관계 켬), 서버 임시 브랜치로 `heymoa-app:local` 빌드 절차 한 줄, 스트림 메시지 필드를 서버 임시 이미지와 맞추고 `asyncapi-server-ai.yml` 미러는 spec 열린 질문 ②로
- 검증: `uv run pytest -m "pair and not eval"` 와 95 세션 재생의 p95·15 초 초과 비율(지표)·회의 종료 뒤 `FAILED` 잔량 0·분류 프롬프트 토큰 최대·Jev 질문 수와 잘린 수, `live_dispatch`·`persistence/live` 코드 줄 수
- 되돌리기: 테스트만

## 마지막 관문

9 단계 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로 한 번, 이어서 `uv run pytest -m "pair and not eval"` 를 서버 임시 이미지로. 자식 이슈는 부모 브랜치로 PR 없이 squash 하므로 **이 관문과 피어 리뷰(`code-review` skill)가 유일한 관문**이다. 5 단계는 되돌리기 어려우니 그 커밋은 사람이 diff 를 본 뒤 넘긴다.

## 안 하는 것

- 서버 본 구현(relation-events·스트림 발행·「적용 0」)과 그 뒤 AI 어댑터 이관 — [APP-737](https://linear.app/minswon/issue/APP-737)
- SQS — Valkey 로 가고 소비자를 port 뒤에 둔다(spec 대안 표)
- 확정 칸·문턱 재적합 — 승인 기록 뒤, 부모 APP-600
- 종류 정의 문장 — 부모 APP-600
- 화면 — [APP-607](https://linear.app/minswon/issue/APP-607)
- 회의 뒤 분석·채팅 lane 의 같은 정리 — 별도 이슈
- 실험 실행기(`exp_run_hard.py`·`teacher_model.py`) 정리 — git 이 무시하는 파일

---

<!--
규약
- 날짜를 쓰지 않는다. 순서는 이슈 번호가, 시점은 git 과 Linear 가 안다.
- 상태·진행률을 쓰지 않는다.
- 설계 근거를 다시 쓰지 않는다. spec 을 가리킨다.
-->
