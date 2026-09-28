# 실시간 lane·에이전트 채팅 코드 정리 — heymoa-ai 순서

- 이슈: [APP-747](https://linear.app/minswon/issue/APP-747)
- spec: docs `origin/docs/app-747/code-cleanup:projects/PRO-51-실시간-전사-끊김-복구/spec/APP-747/spec.md` @ `2852b03`
- 프로젝트 브랜치: 없음
- APP 브랜치: `refactor/app-747/code-cleanup` ← `dev`
- 병합: 메인 세션이 squash 로 `dev` 에 올린다
- 검증: `uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 안 어긋난다. 채팅 사건 JSON·지표 이름·로그 이벤트·DB 스키마를 안 건드린다. live 는 GET transcript 호출 횟수만 준다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 재요청은 코드 경로로 확인했다(`service._nothing_new` 가 `max_sequence <= watermark` 만 본다). 1.24 req/s 는 검토 원문의 운영 실측이고 이 plan 은 그 수치에 기대지 않는다 |
| 경계 | 영향받는 호출자·테스트 더블을 모두 확인했나 | `select_batch` 는 service·`tests/replay/session.py` 둘이 부른다. `validate_*` 는 service·discovery 만. 가드는 `loop`·`nodes/tools`·테스트 셋이 import 한다. `NodeRoles` 는 builder·runner·events·테스트 셋 |
| 되돌리기 | 복구 비용은 얼마인가 | squash 하나의 revert. 데이터 모양을 안 바꾼다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 열린 질문 없음. `turn_runs` 의 이벤트마다 취소 확인은 동작을 바꾸는 판단이라 이번에 안 바꾼다(아래 「안 하는 것」) |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `application/policies/live_batching.py` | 배치 선택 + 페이지 재검증 | 배치 선택 + 「안 찬 꼬리」 판정(`WaitingTail`). 페이지 재검증은 뺀다 |
| `application/services/live_dispatch/service.py` | tick 순서·잠금·거르기 두 벌·에러 사다리 | 꼬리 기억을 들고, 거르기는 한 판정을 잠그기 전·후가 같이 쓴다. `_Dependencies` 를 푼다 |
| `application/services/live_dispatch/outcomes.py` | 원장 전이 + 에러 사다리 둘 | lane 을 세우는 실패 → 상태 표 하나(`lane_status_for`)를 여기 둔다 |
| `application/services/live_dispatch/execution.py` | 에러 사다리 둘 | 표를 읽는다 |
| `application/services/live_dispatch/reports.py` | 보고 타입 + 전이 역읽기 | `DispatchNoteReport` 조립을 한 곳으로 |
| `application/services/live_dispatch/attempt.py` | 죽은 `ExecutionCycle`·복사된 허용 목록 | 지운다 |
| `application/services/live_dispatch/validation.py` | discovery 를 노트마다 세 번 | 모양은 목록을 읽을 때 한 번, 노트마다는 저장된 경계만 |
| `infrastructure/server/live_client.py`, `live_mapping.py` | discovery·segments 모양을 안쪽과 겹쳐 검사 | 겹치는 검사를 지운다(안쪽 `validation` 하나가 계약 경계) |
| `infrastructure/agent/chatbot/providers/{guard,registry,github,linear}.py` | 가드 네 파일 | `providers/guards.py` 하나 |
| `infrastructure/agent/chatbot/providers/__init__.py` | 전달만 하는 `build_provider_graph` | 지우고 builder 가 `build_provider_loop` 를 부른다 |
| `infrastructure/agent/chatbot/stream/roles.py` | 인스턴스 하나짜리 `NodeRoles` | 지우고 `GraphEvents` 가 노드 이름 집합 둘을 받는다 |
| `application/dto/turn_events.py`, `orchestrator/routing.py` | 고아 docstring·도달 못 하는 `or` | 지운다 |
| live·채팅 전반 | 경위·이슈 번호·굵게·★ 주석 | 불변식만 남긴다 |

## 순서

### 1. 안 찬 꼬리 재요청 결함 수정

- 바꾸는 것: `live_batching.WaitingTail` 순수 판정, service 가 `select_batch` 가 None 을 낸 판의 `(watermark, max_sequence, 첫 finalized_at)` 을 기억해 `_nothing_new` 에서 쓴다. 시간 조건(`lane.time_threshold_seconds`)이 차면 다시 읽는다
- 테스트 먼저: 같은 discovery 로 두 tick → GET 한 번(빨강 확인), 시간이 차면 다시 읽음, 순수 판정 단위 테스트
- 검증: `uv run pytest tests/unit/application/live -n auto`
- 되돌리기: 이 커밋만 revert

### 2. 죽은 코드 삭제

- 바꾸는 것: `ExecutionCycle`, `attempt._OBSERVABLE_ERROR_TYPES`, `turn_events` 고아 docstring, `routing` 의 `or refusal.name`, `_Dependencies`
- 검증: 단위 전부

### 3. 에러 → lane 상태 표 하나

- 바꾸는 것: 사다리 다섯 곳이 `lane_status_for` 를 읽는다. 각 자리가 잡는 예외 종류는 그대로 둔다(`_classify`·apply·회수는 `LiveSnapshotStoppedError` 를 안 잡는다). `in_flight.current` 를 await 전에 세우는 순서 유지
- 검증: `tests/unit/application/live` 전부

### 4. 거르기 판정 하나, 보고 조립 하나

- 바꾸는 것: `_tick_note` 가 `_idle_report` 를 먼저 부르고 나머지만 본다. `DispatchNoteReport` 를 시도·실행 보고에서 만드는 자리를 하나로
- 검증: `test_prefilter`, `test_idle_notes`, `test_reporting`

### 5. 검증 한 곳으로

- 바꾸는 것: discovery 모양 검사는 `_discover` 한 번, 노트마다는 저장된 경계 대조만. 어댑터의 discovery·segments 모양 검사와 `select_batch` 의 페이지 재검증을 지운다. 지운 검사만 보던 테스트는 안쪽 검사 테스트로 옮긴다
- 검증: `tests/unit/infrastructure/server`, `tests/unit/application/live`

### 6. 채팅 가드 한 파일, `NodeRoles` 풀기

- 바꾸는 것: `providers/guards.py`, builder 가 노드 이름 집합을 넘긴다
- 검증: `tests/unit/infrastructure/agent/chatbot`

### 7. 주석 정리

- 바꾸는 것: live·채팅 파일의 경위·이슈 번호·굵게·★·코드 재낭독·파일 길이 변론. 「건드리면 위험한 것」 여덟 자리의 불변식 주석은 남긴다
- 검증: 검증 전문

## 마지막 관문

단계 7 뒤에 검증 전문 + 통합(`TEST_POSTGRES_PORT=55447 docker compose -p app747-ai-test -f infra/compose.test.yml up -d --wait` 뒤 `TEST_DATABASE_URL=… uv run pytest tests/integration`). 그다음 sol6 적대적 리뷰.

## 안 하는 것

- `turn_runs` 이벤트마다 Valkey EXISTS 를 감시 루프 플래그로 바꾸기: 중지 뒤 최대 1초 프레임이 더 나간다. server 가 중지 뒤 프레임을 무시하는지 확인 전이라 동작 변경을 하지 않는다
- 결과 타입 넷 통합: 타임아웃 재생 경로가 전이 역읽기를 필요로 하고 테스트 픽스처가 생성자 모양에 묶여 있다. 1~6 뒤 여력이 되면 따로 본다
- 테스트 파일 이름(`cases_1..4`, `fix/test_review_fix.py`) 바꾸기
- `DispatchService`·`DispatchObserver` Protocol 정리
