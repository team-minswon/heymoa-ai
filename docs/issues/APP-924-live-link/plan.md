# 실시간 연결 — 생성·색인·임베딩 뒤 안건 ∥ 관계 thread 의 구현 순서

- 이슈: [APP-924](https://linear.app/minswon/issue/APP-924)
- spec: docs `docs/app-924/live-link:projects/PRO-48-명제-관계-온톨로지-재정립/spec/APP-924/spec.md` @ `4e09c9c`(병렬 트랙 장치 확정 `ece26f3` 과 구현 차이 정리 포함)
- 프로젝트 브랜치: `pro-48/명제-관계-온톨로지-재정립` ← `dev`
- APP 브랜치: `feat/app-924/live-link` ← `pro-48/명제-관계-온톨로지-재정립`
- 병합: APP → PRO 는 검사 넷과 짝 검사 통과 뒤 squash(`merge-worktree.sh`), PRO → dev 는 PRO-48 의 남은 이슈가 들어온 뒤 rebase
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

**이번 plan 은 구조만 맞춘다(사용자 결정).** 지시문 문장·장치 조합·주기 기본값은 실험 트랙이 끝나면 프롬프트 버전 교체와 정책 값으로 들어간다. 그 전까지 안건은 지금 `agenda/settle` 문장을 이름도 그대로 쓰고(문장이 갈릴 때 `live/agenda` 로 나눈다 — 같은 문장 두 벌을 두지 않는다), 관계는 실험 기준선 판(`exp/live-link` 의 `relate_stance`)을 새 이름으로 옮겨 쓴다.

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. 쓰는 것은 server 계약의 `appendRelationEvents`(`HttpRelationLedger.save_all`, `infrastructure/server/relation_ledger.py:108`, `cycle_key` 멱등)·`getRelationEvents`(`find_history_by_note_id` :83)·`PUT …/agendas`(`HttpNoteAgendas.save_agendas`, `infrastructure/server/agendas.py:43`) 셋이고 지금도 그대로 쓴다. 빈 `events` 거절은 spec 의 「빈 덧붙이기」로 막는다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | spec 은 값을 옮기지 않고 실험 보고서와 병렬 트랙 회차를 가리킨다. 이번 plan 의 판정은 재생 수치가 아니라 구조 검사(트리거·checkpoint·멱등)라 실측 값에 기대지 않는다. 품질 재생은 실험 최적안을 꽂는 다음 단계의 일이다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 호출자: `cycle.py:234` 의 `start_relations`, `live_dispatch_service.py:163,218`, `container/live_lanes.py` 의 `live_dispatch`·`live_agendas`·`_relations`, `container/__init__.py:214-238` 의 워커 기동. 회의 뒤 확정(`meeting_settlement.py:21`)이 같은 `AgendaSettlePolicy`·settler 를 쓰므로 정책 칸을 지우면 거기도 바뀐다. 마이그레이션 최신은 `0030`, 새 것은 `0031`. 테스트 더블: `tests/doubles/ports.py`, `tests/replay/arms.py`·`lane.py`, `tests/unit/application/live/dispatch/fakes.py`. checkpoint serde 는 `_STATE_TYPES`(`checkpoint_saver.py:53`)에 없는 타입을 dict 로 되읽으므로 상태 칸은 기본 타입만 쓴다 |
| 되돌리기 | 복구 비용은 얼마인가 | 마이그레이션은 기본값 있는 칸 하나를 더하는 것뿐이라 이전 SHA 로 재배포하면 원상복구된다. 남는 것은 그사이 관계 thread 가 server 원장에 쓴 `SUPPORTS` 사건과 checkpoint 표의 `<noteId>:agenda`·`:relation` thread 행이다. 옛 코드는 그 thread 를 읽지 않는다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 좌표 단조성은 좌표를 커서로 안 쓰는 것으로 닫혔다. 저장기의 대기 쓰기 보존은 3단계 통합 테스트가 답한다. 관계 주기 기본값은 실험이 정하고, 그 전까지 안건과 같은 값으로 둔다(사용자: "실험중이니 이전에 할 수 있는 것부터") |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `migrations/versions/0031_relation_settle_cursor.py` | (신규) | `agenda_settle_progress.relation_settled_batches` int, 기본 0 |
| `infrastructure/persistence/agendas/records.py` | `AgendaSettleProgressRecord` | 관계 커서 칸 |
| `infrastructure/persistence/agendas/settle_queue_dao.py` | `find_due_notes`(안건 주기만), `claim`·`unclaim`·`mark_settled_batches` | 회의마다 두 thread 의 할 차례를 함께 돌려주고, 열린 명제의 임베딩이 PENDING 인 회의를 뺀다. 관계 커서 전진 메서드와 lease 갱신 메서드 |
| `application/interfaces/agendas.py` | `AgendaSettleQueue` | 위 메서드를 반영. 이름은 큐의 역할이 넓어져 `LinkQueue` 로 |
| `application/dto/agendas.py` | `DueNoteDto` | 두 thread 의 커서와 처리 묶음 수 |
| `application/policies/agendas.py` | `AgendaSettlePolicy`(`every_batches`·`evidence_chars`·`live` 등) | 호출 칸을 `live`(회의 중 안건)·`relation`(회의 중 관계)·`final`(회의 뒤 확정)로 나누고 관계 주기 칸을 더하며 `evidence_chars` 를 지운다. lease 검사는 회의 중 두 호출 중 긴 쪽 기준 |
| `infrastructure/policies/agendas.yml` | `live.effort: medium` | 회의 중 두 호출은 `effort: none`, 회의 뒤 `final` 은 지금 값 그대로 |
| `application/interfaces/live/link.py` | (신규) | port `LinkThreads`: 회의 하나의 안건·관계 thread 를 "밀렸으면 이어 돌리고 아니면 새 구간" 으로 한 번 돌린다 |
| `application/services/live_link/link_service.py` | (신규) | `LiveLinkService.tick`: 할 차례인 회의를 고르고, lease 를 잡고 갱신하며, 할 차례인 thread 를 병렬로 돌린 뒤 놓는다. `LiveAgendaSettleService` 의 tick·claim·release 를 옮긴다 |
| `application/services/live_link/relation_link.py` | (신규) | 관계 구간 하나: 새 명제(판정 목록 밖) 고르기 → `compose_candidates` 로 후보 → 호출 결과의 코드 판정 → 끝점 변화 반응(`lifecycle.py`)과 합친 사건. 판정은 `answers.py` 의 되돌리기를 다시 쓴다 |
| `application/services/agendas/live_settlement.py` | `settle_note` 가 확정·PUT·색인을 한 번에 | 확정(호출)과 적용(PUT·색인)을 두 함수로 나눠 노드 둘이 부른다 |
| `infrastructure/agent/live/link/agenda_graph.py` | (신규) | 안건 thread: 호출 → 담당 확인 → 적용 → 커서 전진. `RetryPolicy`, checkpointer, `durability="sync"` |
| `infrastructure/agent/live/link/relation_graph.py` | (신규) | 관계 thread: 호출 → 담당 확인 → 적용 → 커서 전진. 상태에 `cycleKey` |
| `infrastructure/agent/live/link/relate_call.py` | (신규) | 관계 호출의 입력 렌더와 출력 스키마(쌍마다 판단 칸). 프롬프트 이름 `live/relate` |
| `infrastructure/agent/live/link/threads.py` | (신규) | `LangGraphLinkThreads`: thread id `<noteId>:agenda`·`:relation`, `aget_state().next` 로 이어 돌리기 판단, 회의 끝에 `adelete_thread` |
| `infrastructure/llm/prompts.yml` | `agenda/settle` | `live/relate`(기준선 판) 폴백. 안건은 `agenda/settle` 을 그대로 쓴다 |
| `infrastructure/workers/live_link.py` | (신규, `live_agendas.py` 자리) | `LiveLinkWorker` |
| `infrastructure/container/live_lanes.py`, `container/__init__.py` | 관계 흐름·안건 워커 조립 | 연결 워커 하나로 교체. checkpointer 는 채팅과 같은 `PgCheckpointSaver` |
| `application/services/live_dispatch/cycle.py`, `live_dispatch_service.py` | 적용 뒤 `start_relations` | 신호를 지운다. 추출은 연결을 모른다 |
| `infrastructure/observability/live_link.py` | (신규, `live_agendas.py`·`live_relations.py` 자리) | thread 별 뒤처진 묶음 수·호출/적용 실패·회의당 호출 수 |
| 지우는 것 | — | `services/relations/live_relation_service.py`·`stage.py`·`live.py`, `agent/live/relations/`(그래프·Jev·LLM 판정자), `workers/live_relations.py`, `persistence/live/relation_queue_dao.py`·`relation_claim_dao.py`, `services/agendas/live_settle_service.py`, `workers/live_agendas.py`, 관계 `relation_mark` 올리기(`statements.py:110`, `proposal_index_dao.upsert_all`), 그 테스트와 대역 |

**배치 판단.** 커서·할 차례·lease 는 순서와 정책이라 application(`live_link/`)이다. 그래프·checkpointer·`RetryPolicy` 는 LangGraph 라 infrastructure 이고 port `LinkThreads` 뒤에 숨는다. 관계 코드 판정(유리면 `SUPPORTS`, 새 명제가 끼지 않은 간선 버림)은 모델 출력 번호 → 명제 되돌리기와 같은 자리라 application 이다. 끝점 변화 규칙은 domain 그대로다.

## 순서

```mermaid
flowchart LR
    S1[1 관계 커서 칸·연결 큐] --> S3[3 안건 thread]
    S2[2 정책: 두 호출·두 주기] --> S3
    S1 --> S4[4 관계 thread]
    S2 --> S4
    S3 --> S5[5 연결 서비스·워커로 교체]
    S4 --> S5
    S5 --> S6[6 옛 흐름 삭제]
    S6 --> S7[7 짝 검사]
    note1[3·4 까지는 운영 경로 무변경]:::n
    classDef n fill:#eee,stroke:#999
```

### 1. 관계 커서 칸과 연결 큐

- 바꾸는 것: `0031` 마이그레이션, 레코드, `settle_queue_dao` → 연결 큐(두 thread 의 할 차례, 임베딩 완료 조건, 관계 커서 전진, lease 갱신), interface·DTO 이름
- 검증: `uv run pytest tests/integration/test_agenda_settle_persistence.py tests/integration/test_migrations.py` (통합은 `TEST_POSTGRES_PORT` 로 직렬)
- 되돌리기: revert 하면 칸이 남지만 기본값이라 무해

### 2. 정책: 두 호출과 두 주기

- 바꾸는 것: `AgendaSettlePolicy` 의 관계 칸·`evidence_chars` 삭제·lease 검사, `agendas.yml` effort none, 정책 로딩 테스트
- 검증: `uv run pytest tests/unit/infrastructure/policies tests/unit/application/agendas -m "not eval"`
- 되돌리기: revert

### 3. 안건 thread

- 바꾸는 것: `live_settlement` 을 호출·적용으로 나눔, `agent/live/link/agenda_graph.py`·`threads.py`(안건만), port `LinkThreads`
- 검증: 단위(노드 순서·빈 답 재시도) + 통합 `PgCheckpointSaver` 로 "적용 실패 → 다음 실행이 같은 결과로 적용만" 과 "밀린 실행이 있으면 새 입력 없이 이어 돌림"
- 되돌리기: 아직 워커에 안 붙어 운영 경로를 안 바꾼다

### 4. 관계 thread

- 바꾸는 것: `relation_link.py`(새 명제·후보·코드 판정·끝점 반응), `relate_call.py`·`relation_graph.py`, `prompts.yml` 의 `live/relate`, `threads.py` 에 관계
- 검증: 단위(코드 판정 규칙, 빈 덧붙이기 생략, 후보 없으면 호출 없음) + 통합(적용 실패 뒤 같은 `cycleKey`, checkpoint 상태에 기본 타입만)
- 되돌리기: 아직 워커에 안 붙음

### 5. 연결 서비스와 워커로 교체

- 바꾸는 것: `LiveLinkService`·`LiveLinkWorker`·관측, 컨테이너 조립, `cycle.py` 의 관계 신호 삭제. 회의 끝 마무리 — 연결 큐가 end 가 찍히고 마지막 묶음까지 처리·색인·임베딩된 회의 중 안건·관계 커서가 남은 것도 고르고, 서비스는 그 회의에서 두 thread 를 주기와 무관하게 한 번씩 병렬로 돌린 뒤 지운다. 안건 PUT 이 409 면(server APP-1116 전) 적용 없이 끝낸다
- 검증: 단위(할 차례인 thread 만 병렬, 한쪽이 밀려도 다른 쪽 진행, lease 갱신, 끝난 회의는 두 thread 가 한 번씩 돌고 삭제), `uv run pytest tests/integration/test_live_context_dispatch.py tests/integration/test_agenda_settle_persistence.py`
- 되돌리기: revert 하면 옛 워커 둘로 돌아간다(5와 6을 따로 커밋해서)

### 5-2. 회의 뒤 확정의 기다림

- 바꾸는 것: `AgendaSettlePolicy` 에 기다림 칸, `MeetingAgendaSettlement` 가 server 안건 행이 회의 끝까지 반영될 때까지 그 시간만큼 다시 읽고(반영되면 호출 생략), 회의 뒤 단계 예산 검사(`loading.py` `Policies.__post_init__`)에 더함. server APP-1116 이 나가기 전엔 값 0 으로 둘 수 있게
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/infrastructure/policies tests/unit/infrastructure/config -m "not eval"`
- 되돌리기: revert, 또는 값 0

### 6. 옛 관계 흐름과 안건 tick 삭제

- 바꾸는 것: 위 「지우는 것」과 그 테스트·대역, `relation_mark` 올리기
- 검증: `uv run lint-imports --cache-dir .cache/import-linter && uv run mypy`, 단위 전체 `uv run pytest -m "not eval and not integration and not e2e and not benchmark"`
- 되돌리기: revert

### 7. 짝 검사

- 바꾸는 것: `tests/e2e/pair/` 에 연결 시나리오 — 발화를 넣어 주기를 넘기면 안건 PUT 과 관계 사건이 server 에 남고, 같은 `cycleKey` 재적용에 사건이 한 번만 남음
- 검증: `uv run pytest -m "pair and not eval"` (`heymoa-app:local` 이미지 필요, 없으면 실패로 본다)

## 마지막 관문

7단계 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 한 번 통째로 돌리고, `uv run ruff format --check .` 와 짝 검사를 같이 본다. 그 뒤 피어 리뷰(code-review 프로토콜)와 tester.

## 안 하는 것

- 실험 최적 지시문·장치 조합·주기 기본값: 트랙이 끝나면 프롬프트 버전과 정책 값으로(이 이슈의 다음 단계)
- 품질 재생(13회의): 최적안을 꽂은 뒤에 잰다
- 옛 칸 삭제 마이그레이션(`relation_events` 표, `relation_lease_*`·`relation_mark` 류): 다음 배포
- 반박 관계·정답 재현: APP-1107
- server 의 끝난 노트 안건 PUT 허용: APP-1116
