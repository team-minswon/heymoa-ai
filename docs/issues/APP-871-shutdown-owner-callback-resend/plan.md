# 종료 정리 자기 owner `unclaim` 과 만료 뒤 보관 결과 재전송 — 구현 순서

- 이슈: [APP-871](https://linear.app/minswon/issue/APP-871)
- spec: docs `docs/app-871/shutdown-owner-callback-resend:projects/_미분류/APP-871/spec.md` @ `5221551`
- 프로젝트 브랜치: 없음 (이슈에 프로젝트가 없다. APP-862 와 같이 `dev` 로 바로 간다)
- APP 브랜치: `fix/app-871/shutdown-owner-callback-resend` ← `dev`
- 병합: APP → `dev` PR squash. `MOA_VERIFY` 전문 통과 뒤 감독이 병합한다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. ai 가 발행하는 HTTP 표면·SQS 메시지는 안 바뀐다. 부르는 server callback 은 기존 엔드포인트 그대로이고 server 가 같은 본문에 204 로 멱등인 것은 `ReceiveMeetingAnalysisCallbackService.kt:44-50` · `ReceiveProjectSummaryCallbackService.kt:33-34` 에서 봤다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 운영 0건(재수신 · 인수)은 설계 검토 보고서 c2 의 Loki · Grafana 실측이고 이 plan 은 그 수치에 의존하지 않는다. 임대 길이는 `policies` 의 `lease_seconds` 를 가리키며 바꾸지 않는다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | `_release_after_shutdown` 호출자는 각 서비스 `_run` 하나. `MeetingAnalysisQueueService` · `ProjectAnalysisQueueService` 생성은 `container/analysis_lanes.py` 와 단위 시험 2곳. 보관소 더블은 `tests/unit/application/meeting_analysis/test_execution_ownership.py` 의 `MemoryRuns` 하나(프로젝트 단위 시험은 실 DAO 를 쓴다). 마이그레이션 없음. `ProjectStage` Literal 에 `release` 추가는 `report_stage` 의 라벨 값만 늘린다 |
| 되돌리기 | 복구 비용은 얼마인가 | 코드만 바뀐다. 이전 이미지로 돌리면 끝. 재전송이 server 에 저장한 늦은 callback 은 server 가 원래 수락하던 동작이라 되돌릴 데이터가 없다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 열린 질문 없음. callback 확인 표식을 두지 않는 결정은 댓글 ② 에 적었다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/interfaces/meeting_runs.py` · `interfaces/project_analysis.py` | 보관소 port. `find_by_id(run_id)` 만 | `find_by_request_id(request_id)` 추가 |
| `src/heymoa/infrastructure/persistence/runs/analysis_run_dao.py` | 두 DAO 의 몸통 | `find_by_request_id` 구현(PK 조회) |
| `src/heymoa/application/services/meeting_analysis/meeting_execution_service.py` | `_release_after_shutdown(run_id)` 가 행을 읽고 저장된 owner 로 `unclaim` | `_release_after_shutdown(run_id, owner)` 가 자기 owner 로 한 번 쓰고 Conflict 는 INFO + `report_release`. `resend_archived(request_id, target_for)` 추가, `_notify_result` 가 `CallbackTarget` 을 받음 |
| `src/heymoa/application/services/project_analysis/project_execution_service.py` | 같은 모양 | 같은 변경. 카운터는 `_measure("release", …)` |
| `src/heymoa/application/dto/project_analysis/report.py` | `ProjectStage` Literal | `release` 추가 |
| `src/heymoa/infrastructure/observability/meeting_analysis.py` | 영역 카운터 등 | `heymoa.meeting_analysis.release` 카운터와 `report_release(outcome)` |
| `src/heymoa/application/services/meeting_analysis/meeting_analysis_queue_service.py` · `project_analysis/project_analysis_queue_service.py` | `fetch` None 이면 INFO 후 참 | None 이면 `execution.resend_archived(request_id, callback_target)` |
| `src/heymoa/infrastructure/container/analysis_lanes.py` | 큐 서비스 조립 | `callback_origins.target_for` 와 `observer.report_release` 를 넘김 |
| `tests/unit/application/meeting_analysis/test_execution_ownership.py` · `test_queued_analysis.py`, `tests/unit/application/project_analysis/test_queued_analysis.py`, `tests/integration/test_meeting_queued_execution.py` · `test_project_execution.py` | 기존 시험 | 인수된 좀비 종료 · 본문 None 재전송 시험 추가, 더블에 `find_by_request_id` 추가 |

## 순서

```mermaid
flowchart LR
    A[1 port · DAO find_by_request_id] --> B[2 종료 정리 자기 owner]
    A --> C[3 본문 None 재전송]
    B --> D[4 통합 시험]
    C --> D
```

### 1. 보관소에 `request_id` 조회 추가

- 바꾸는 것: 두 port 에 `find_by_request_id`, `AnalysisRunDao` 에 구현, `MemoryRuns` 더블에 구현
- 검증: `uv run pytest tests/integration/test_meeting_analysis_runs.py tests/integration/test_project_analysis_runs.py -m "not eval"` 와 `uv run mypy`
- 되돌리기: 이 커밋만 revert 하면 된다

### 2. 종료 정리를 자기 owner 로

- 바꾸는 것: 두 실행 서비스의 `_release_after_shutdown` 에 `owner` 전달, Conflict 분기 INFO + 카운터, `ProjectStage` 에 `release`, `MeetingAnalysisObserver.report_release`, 컨테이너 배선. 단위 시험: 인수된 뒤 취소하면 현재 소유자 행이 그대로(회의 `MemoryRuns`, 프로젝트는 통합)
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/application/project_analysis -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 3. 본문 None 이면 보관 결과 재전송

- 바꾸는 것: 두 실행 서비스에 `resend_archived`, 큐 서비스가 None 분기에서 호출, 컨테이너가 `callback_origins.target_for` 를 넘김. 단위 시험: TERMINAL 이면 notifier 한 번 + 참, notifier 예외는 올라감, 없거나 미종결이면 INFO + 참
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_queued_analysis.py tests/unit/application/project_analysis/test_queued_analysis.py -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 4. 통합 시험

- 바꾸는 것: `test_meeting_queued_execution.py` · `test_project_execution.py` 에 인수된 좀비 종료(다른 owner 가 `claim` 한 뒤 취소 → 행 불변) 시험, 재전송 경로의 DAO 통합 시험
- 검증: `uv run pytest tests/integration/test_meeting_queued_execution.py tests/integration/test_project_execution.py -m "not eval"`
- 되돌리기: 시험만이라 revert 영향 없음

## 마지막 관문

4 까지 끝난 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로 한 번 돌리고, PR 의 CI 가 다시 돈다.

## 안 하는 것

- callback 확인 표식 칸 — spec 「검토한 다른 안」
- 임대 갱신 · 가시성 연장 — APP-872
- server 12분 만료 기록 — APP-874
- 옛 일꾼의 저장된 owner `unclaim` — 배포가 끝나면 사라진다
