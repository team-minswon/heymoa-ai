# APP-1253 독립 tester 검증

- 작업 경로: `/home/min/Projects/HeyMoa/heymoa-ai-app-1253`
- 검사 시작 HEAD: `9e055c40678dd7f1eeebc9cfea622261912c77eb` (제품 변경 끝 `dd271a42c9697b1a2577a90586fcf7add4746314`)
- 기준 dev: `d44b14a758b9d6e4aa11f34cdc42e2990bba7c8f`
- spec: docs `6897324:projects/PRO-48-명제·관계-온톨로지와-AI-workflow-품질-고도화/spec/APP-1253/spec.md`
- Server 계약: docs `c2dd8ab638209de3b9aae89e0a60d65cb3620b31:contracts/server-ai.md`
- plan: `docs/issues/APP-1253-note-deletion-cleanup/plan.md`
- 결과: 독립 실행 범위에서 제품 결함은 발견하지 못했습니다. 추가한 테스트 4케이스는 정상 코드에서 통과하고 메모리 변이에서 실제 실패했습니다.
- 테스트 커밋: `b6926b2` (`test(note-deletion): 삭제 재연결 실패 경계 검증 추가`). 제품 파일·하네스·규칙·권한·다른 worktree는 수정하지 않았습니다. 테스트 파일 1개만 커밋했습니다.

## 검증표

| 대상 | 검출 결함 | 제품 동작 |
|---|---|---|
| `NoteReconnectionService.__call__` + `HttpNoteReconnectionRequests.fetch` (추가 GET 1케이스) | GET 연결 예외를 삼키고 `True`로 종결하여 SQS 재배달 기회를 잃는 변경을 검출합니다. | 제품 |
| `NoteReconnectionService.__call__` + `HttpNoteReconnectionRequests.submit` (추가 POST 1케이스) | 결과 POST 연결 예외를 성공으로 숨겨 결과 미적용 요청을 큐에서 지우는 변경을 검출합니다. | 제품 |
| `NoteReconnectionService._judge` (추가 다중 그룹 1케이스) | 첫 그룹 정상·둘째 그룹 source revision 불일치일 때 검증을 생략하고 일부/전체 성공을 보내는 변경을 검출합니다. | 제품 |
| `NoteReconnectionService._judge` (추가 기한 1케이스) | 모델이 끝나지 않을 때 요청 실행 기한을 무시하거나 정상 빈 성공으로 바꾸는 변경을 검출합니다. | 제품 |
| `NoteDeletedHandler` DTO 변환 | 구/신 삭제 봉투를 어긋나게 읽거나 프로젝트 승인 판의 boolean·음수·부분 입력을 허용하는 변경을 검출합니다. | 제품 |
| `DeletedNoteDao.delete_by_note` + `ProjectKnowledgeDao` | 다른 프로젝트 삭제, 옛 판의 늦은 재삽입/advance 허용, 중복 삭제의 새 판 제거, 삭제 중 실패의 부분 커밋을 검출합니다. | 제품 |
| `TranscriptIndexDao.replace_all`, `TranscriptUnitDao.save_batch`, `ProposalIndexDao.upsert_all`, `AgendaIndexDao.save_titles` | 삭제 표식 확인이나 회의 lock을 제거해 삭제 뒤 색인을 되살리는 변경을 실제 PG에서 검출합니다. | 제품 |
| 임베딩 await 뒤 저장 경계 | 전사/안건 임베딩 응답 중 삭제된 회의를 다시 삽입하는 변경을 실제 PG에서 검출합니다. | 제품 |
| `MeetingAnalysisRunDao.get_or_create` + `DeletedNoteDao` | 소유 회의만 지우고 생존 회의 prior_notes 복사본을 남기거나 삭제 표식 뒤 저장/재진입을 허용하는 변경을 검출합니다. | 제품 |
| snapshot save/delete 양방향 경합 | 삭제와 참조 보관의 공통 advisory lock을 제거해 삭제 참조를 남기는 변경을 실제 PG의 대기 관측으로 검출합니다. | 제품 |
| `DeletedNoteDao.delete_recently_marked` | 구 프로세스가 다시 만든 참조 snapshot을 sweep에서 놓치거나 무관 실행을 삭제하는 변경을 검출합니다. | 제품 |
| `validate_input`, `validate_result` | 그룹 누락/중복/범위 이탈·판 불일치·revision·시간 역전·근거 불일치와 fan-in/out 직렬화 손실을 검출합니다. | 제품 |
| `HttpNoteReconnectionRequests.fetch/submit` | 알려진 endpoint별 404/409만 종결해야 하는 분류를 HTTP 코드만으로 넓히는 변경을 검출합니다. | 제품 |
| `NoteReconnectionService` no-op·실패·취소 | 후보 없는 모델 호출, 모델 실패/그룹 누락의 빈 성공 변환, 취소의 FAILED callback 변환을 검출합니다. | 제품 |
| `LangChainNoteReconnector.reconnect` | 불완전 응답 수락, 입력 예산 무시, 숨은 재시도, 모델 호출 기한 제거, 전용 입력/출력 전달 손실을 검출합니다. | 제품 |
| `AnalysisQueueConsumer` 두 이벤트 라우팅 | 전용 이벤트를 미등록 이벤트로 삭제하거나 실패 하나가 다음 일반 분석을 막는 변경을 검출합니다. | 제품 |

## 명령과 결과

모든 pytest 명령에 `not eval`을 명시했습니다. 유료 eval·실모델 호출은 0회입니다. 아래 개수는 이 tester의 직접 실행이며 구현자/다른 에이전트의 결과를 합치지 않았습니다.

관련 단위 명령 U:

```sh
rtk proxy sh -c 'uv run pytest tests/unit/application/test_note_deletion.py tests/unit/application/test_note_reconnection_validation.py tests/unit/infrastructure/server/test_note_reconnections.py tests/unit/infrastructure/agent/meeting_analysis/test_note_reconnection.py tests/unit/infrastructure/test_analysis_queue_consumer.py tests/unit/infrastructure/test_deleted_note_sweep_worker.py -m "not eval" -q > /tmp/app1253-tester-unit-after-1.log 2>&1; result=$?; printf "EXIT_CODE=%s\n" "$result" >> /tmp/app1253-tester-unit-after-1.log; tail -n 6 /tmp/app1253-tester-unit-after-1.log; exit "$result"'
```

- 최종 1회: 160 passed / 13.22s / shell 종료 코드 0. 로그 `/tmp/app1253-tester-unit-after-1.log`.
- 최종 2회: 같은 명령의 로그명만 `after-2`로 변경. 160 passed / 13.36s / shell 종료 코드 0. 로그 `/tmp/app1253-tester-unit-after-2.log`.
- 보강 전 탐색 1회: 같은 6개 파일 156 passed / 13.81s. `/tmp/app1253-tester-unit-before.log`. 최초 실행의 session ID/최종 shell 종료 코드를 보존하지 못했으므로 최종 통과 근거는 위 독립 재실행 2회입니다.
- 추가한 파일 단독 1회: `rtk proxy uv run pytest tests/unit/infrastructure/server/test_note_reconnections.py -m 'not eval' -q` → 24 passed / 0.26s / 종료 코드 0.

PG 명령 P(실제 pgvector PostgreSQL 17):

```sh
rtk proxy sh -c 'uv run pytest tests/integration/test_deleted_note_index_writes.py tests/integration/test_deleted_note_snapshots.py tests/integration/test_deleted_note_snapshot_races.py tests/integration/test_note_deletion_project_index.py tests/integration/test_deleted_notes.py -m "not eval" -q > /tmp/app1253-tester-pg-1.log 2>&1; result=$?; printf "EXIT_CODE=%s\n" "$result" >> /tmp/app1253-tester-pg-1.log; tail -n 12 /tmp/app1253-tester-pg-1.log; exit "$result"'
```

- 기본 Testcontainers DockerCompose 탐색 1회: 43 passed / 7.68s / 종료 코드 0. 종료 뒤 compose 컨테이너가 정리되었습니다.
- 동일 DB 잔류 검사는 `rtk proxy uv run python /tmp/app1253-tester-repeat-pg.py`로 별도 Testcontainers `PostgresContainer('pgvector/pgvector:pg17', driver='psycopg')` 1개를 열고 임의 포트에서 실행했습니다. 이 스크립트는 `vector`·`pg_trgm`을 설치하고, 동일 `TEST_DATABASE_URL`로 아래 명령을 2회 실행합니다. 스크립트 종료 코드 0, 컨테이너 정리 완료입니다.

```sh
uv run pytest tests/integration/test_deleted_note_index_writes.py tests/integration/test_deleted_note_snapshots.py tests/integration/test_deleted_note_snapshot_races.py tests/integration/test_note_deletion_project_index.py tests/integration/test_deleted_notes.py -m 'not eval' -q -s
```

| 동일 DB 실행 | 결과 | pytest 종료 코드 | 참조 snapshot 1,000개 | 프로젝트 항목 1,000개 |
|---|---|---|---|---|
| 1회 | 43 passed / 4.27s | 0 | 0.0242s | 0.0133s |
| 2회 | 43 passed / 4.52s | 0 | 0.0261s | 0.0160s |

로그는 `/tmp/app1253-tester-pg-repeat-1.log`, `/tmp/app1253-tester-pg-repeat-2.log`입니다. 삭제 lock 경합 8개, 임베딩 지연 2개, 삭제 후 쓰기 4개가 43개에 포함됩니다. 테스트별 fixture 정리를 사용하되 두 pytest 프로세스 사이 DB 컨테이너는 그대로 유지했습니다.

변경 파일 검사(최종 각 1회):

```sh
rtk proxy uv run ruff check tests/unit/infrastructure/server/test_note_reconnections.py
rtk proxy uv run ruff format --check tests/unit/infrastructure/server/test_note_reconnections.py
rtk proxy uv run mypy tests/unit/infrastructure/server/test_note_reconnections.py
rtk proxy git diff --check
```

모두 종료 코드 0입니다. 처음 추가 직후 ruff check는 0, format --check는 1이었습니다. `rtk proxy uv run ruff format tests/unit/infrastructure/server/test_note_reconnections.py`(종료 코드 0)로 새 추가분을 포맷한 뒤 위 최종 검사를 통과했습니다. 첫 format 실패 뒤 연결된 pytest는 실행되지 않았습니다(`/tmp/app1253-tester-added.log`의 EXIT_CODE=1은 형식 검사 실패입니다).

## 새 단언의 실제 결함 검출

제품 파일에는 쓰지 않았습니다. `/tmp/app1253-tester-mutate.py`가 `inspect.getsource`로 읽은 서비스 소스 문자열을 바꾸고 해당 Python 프로세스의 모듈 사전에만 `exec(compile(...))`했습니다. 각 pytest는 원본 테스트를 실행했습니다. mutation runner는 예상한 pytest TESTS_FAILED(1)일 때만 자체 종료 코드 0을 반환합니다.

| 실행 명령 | 메모리 변이 | 결과 |
|---|---|---|
| `rtk proxy uv run python /tmp/app1253-tester-mutate.py swallow_transport` | GET/POST 예외를 잡고 True 반환 | 새 GET/POST 2개 실패, pytest 종료 코드 1, runner 0 |
| `rtk proxy uv run python /tmp/app1253-tester-mutate.py skip_result_validation` | `validate_result(inputs, result)` 호출 생략 | 새 다중그룹 단언 실패 1개, pytest 종료 코드 1, runner 0 |
| `rtk proxy uv run python /tmp/app1253-tester-mutate.py ignore_service_deadline` | 서비스 기한 대신 30초 사용 | 새 기한 검사가 자체 1초 상한에서 실패 1개, pytest 종료 코드 1, runner 0 |

세 명령은 각각 1회입니다. 실제 shell 호출은 출력을 `/tmp/app1253-tester-mutation-{transport,validation,deadline}.log`로 리다이렉트하고 마지막 8줄을 출력했습니다. 이후 원본 소스로 실행한 최종 U 2회는 다시 정상 통과했습니다.

## 추가·삭제

- 추가: 테스트 함수 3개 / parametrization 포함 4케이스 / +56줄. 파일 `tests/unit/infrastructure/server/test_note_reconnections.py`만 변경했습니다.
- 삭제: 함수 0개 / 케이스 0개 / -0줄. 따라서 삭제 커밋은 없습니다. 추가 커밋과 삭제를 섞지 않았습니다.
- 기존 DTO 검증, snapshot 수명/경합, 모델 파싱/취소, 큐 실패 격리는 입력·실패 단계가 달라 하나로 합치면 서로 다른 결함 신호를 잃습니다. 확실히 무가치한 테스트를 발견하지 못해 삭제하지 않았습니다.
- `test_server_확정_fixture를_그대로_받습니다`, `test_확정_안건에_속한_명제도_그룹_범위로_인정합니다`는 명시적인 assert가 없어도 정상 계약 입력이 검증기에서 거절되면 실패하므로 제품 호환성 검사로 유지했습니다.
- 기존 config의 `_used_prompts` 목록에 추가된 전용 프롬프트 항목은 이번에 만든 검사가 아닙니다. 기존 정책 테스트 전체 삭제는 전용 삭제 정리/재연결 범위를 넘으므로 건드리지 않았습니다. 이 항목 자체를 새 제품 테스트로 계산하지 않습니다.

## 범위와 남은 검증

- 독립 최종 범위는 관련 단위 160개와 실제 PG 43개입니다. 이를 전체 pytest 완료로 표현하지 않습니다.
- 실제 SQS·실 Server GET200/POST204·공개 조회·승계 행 불변 pair는 이 tester가 실행하지 않았습니다. 전달된 `/tmp/app1253-pair-run`도 독립 실행의 근거로 세지 않았습니다. 주 세션이 별도로 진행할 pair/full suite와 구분합니다.
- 모델 품질과 그룹 의미 판단의 실모델 eval은 실행하지 않았습니다. 이 보고서의 모델 관련 검증은 실제 어댑터를 실행하되 RunnableLambda를 모델 경계 대역으로 사용한 결정적 실패/예산/파싱 검사입니다.
- 이 tester는 새 이슈·외부 서비스 쓰기·배포·병합을 수행하지 않았습니다.
