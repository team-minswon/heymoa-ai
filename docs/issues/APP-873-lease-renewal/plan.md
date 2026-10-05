# 분석 실행 임대 갱신 — 구현 순서

- 이슈: [APP-873](https://linear.app/minswon/issue/APP-873)
- spec: docs `docs/app-873/lease-renewal:projects/_미분류/APP-873/spec.md` @ `439c62d`
- 프로젝트 브랜치: 없음 (이슈에 프로젝트가 없다. `dev` 로 간다)
- APP 브랜치: `feat/app-873/lease-renewal` ← `feat/app-872/queue-call-timeouts-metrics @ cfe108c4`(APP-871 이 `dev` 에 들어간 뒤 감독이 872 를 재배치했고 873 도 그 위로 올렸다. 872 가 `dev` 에 squash 되면 `git rebase --onto origin/dev cfe108c4` 로 올린다)
- 병합: APP-872 가 `dev` 에 들어간 뒤 APP → `dev` PR squash. `MOA_VERIFY` 전문 통과 뒤 감독이 순서를 정한다
- 검증: `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest`

## spec 검토 결과

| 관점 | 물은 것 | 답 |
|---|---|---|
| 계약 | 우리가 발행한 약속과 어긋나나 | 어긋나지 않는다. DB 칸(`owner` · `lease_expires_at`, `migrations/0022_run_leases.py`)과 큐 메시지 · callback 형식은 그대로다. 바뀌는 것은 `lease_expires_at` 을 쓰는 횟수뿐이다 |
| 실측 | 근거로 댄 숫자가 실제로 잰 것인가 | 복구 시간(331~480 → 91~120초)은 `c2-calc/grid.py` 계산값이고 운영 사망은 0회다. DB 단절 48초 · 루프 지연 ≤0.5초는 p3 실측(한산 구간). TTL 75 · 주기 15 는 a3 가 48초 단절에서 만료 0% 로 계산한 값이고 정책 파일이 정본이다. 이 plan 은 값을 코드에 박지 않는다 |
| 경계 | 영향받는 호출자·마이그레이션·테스트 더블을 모두 확인했나 | 두 실행 서비스 생성은 `analysis_lanes.py` + 단위·통합 시험(회의 `test_execution_ownership.py` `_service` · `test_meeting_queued_execution.py` · `test_meeting_execution.py` · `test_meeting_source_binding.py`, 프로젝트 `test_project_execution.py` `build`) — 새 인자는 기본값 None 이라 안 고쳐도 지금 동작이다. `claimed_until` 을 쓰는 곳은 두 DTO 의 `claim` · `drop_claim` · `restart` · `unclaim` · `is_claimed` 와 `run_claim.py` 뿐(grep). 보관소 더블 `MemoryRuns` 는 DTO 규칙을 그대로 부르므로 `renew_claim` 이 자동으로 통한다. `tests/doubles/run_claims.py` 의 `drops()` 는 「같은 소유자가 기한을 바꿈」이라 갱신도 참이 된다 — 갱신 전용 판별 `renews()` 를 더한다. 마이그레이션 없음 |
| 되돌리기 | 복구 비용은 얼마인가 | `ANALYSIS_LEASE_RENEWAL_ENABLED=false` 로 코드 경로가 지금과 같다. 이미지 되돌림도 데이터 모양이 같아 그대로 된다 |
| 사람에게 물은 것 | spec 의 열린 질문에 답이 났나 | 열린 질문 없음. 「임대 여유는 간격 히스토그램에서 읽는다」 · 「`lease_seconds` 는 갱신을 끈 임대로 남긴다」는 spec 에 적었고 설계 변경 댓글로 남긴다 |

## 건드리는 것

| 파일 | 지금 무엇인가 | 무엇으로 바뀌나 |
|---|---|---|
| `src/heymoa/application/policies/runtime.py` | `AnalysisQueuePolicy` | `LeaseRenewalPolicy(ttl_seconds, every_seconds)` 추가, `AnalysisQueuePolicy.lease_renewal` 과 validator `ttl < visibility − extend_every` |
| `src/heymoa/infrastructure/policies/heymoa.yml` · `infra/policies/pair.yml` | `analysis_queue` 절 | `lease_renewal` 하위 절 |
| `src/heymoa/infrastructure/config/settings.py` | `RuntimeSettings` | `analysis_lease_renewal_enabled`(`ANALYSIS_LEASE_RENEWAL_ENABLED`, 기본 켜짐) |
| `src/heymoa/application/dto/meeting_analysis/run.py` · `project_analysis/run.py` | `claim` · `unclaim` … | `renew_claim(owner, until)` — `_require_owner` + RUNNING, 만료 여부는 묻지 않음. `claimed_until` docstring 정정 |
| `src/heymoa/application/services/run_claims.py` | `let_go` · `RunEvent` | `renewing_lease()` 비동기 컨텍스트(task group 안 갱신 루프), `LeaseUnconfirmedError`, `RenewalOutcome` |
| `src/heymoa/application/services/meeting_analysis/meeting_execution_service.py` · `project_analysis/project_execution_service.py` | `_run` 이 `_claim(lease_seconds)` 뒤 생성·전달 | `lease_renewal` 인자. 켜지면 claim 이 `ttl_seconds`, `_run` 의 생성·전달을 `renewing_lease` 안에서. Conflict 분기가 `LeaseUnconfirmedError` 도 받음. `report_renewal` 콜백 |
| `src/heymoa/application/policies/meeting_analysis.py` · `project_analysis.py` · 두 lane yml | `lease_seconds` docstring 「늘리지 않습니다」 | 「갱신을 끈 임대」로 정정. validator 는 그대로 |
| `src/heymoa/infrastructure/observability/analysis_runs.py` | `report_event` | `report_renewal(outcome, interval)` — 카운터 4 값 0 선등록 + 간격 히스토그램 |
| `src/heymoa/infrastructure/container/analysis_lanes.py` · `container/__init__.py` | 서비스 조립 | 플래그로 `lease_renewal` 을 넘김(`build_project_analysis` 가 `runtime` 을 받음) |
| `docs/decisions/2026-10-05-analysis-run-lease-renewal.md`(신규) · `2026-09-29-analysis-run-lease.md` · `docs/README.md` | 한 번 적는 임대 ADR active | 새 ADR active, 옛 ADR superseded, 색인 표 |
| `tests/doubles/run_claims.py` | `claim` · `drops` … | `renews(before, change)` |
| `tests/unit/application/policies/test_analysis_queue_policy.py` · `tests/unit/application/meeting_analysis/test_run.py` · `project_analysis/test_run.py` · `meeting_analysis/test_execution_ownership.py` · `tests/unit/infrastructure/observability/test_analysis_runs.py` · `tests/integration/test_meeting_queued_execution.py` · `test_project_execution.py` · `test_meeting_analysis_runs.py` | 기존 시험 | 불변식 거절, `renew_claim` 규칙, 소유권 상실 · 연속 실패 · 플래그 off · 사망 뒤 인수 시각 · 롤링 판정식 |

배치: 갱신 루프는 두 lane 이 같이 쓰므로 `run_claims.py`(지금 `let_go` 가 있는 자리). lane 의 Conflict 예외 타입은 인자로 받는다 — 규칙은 DTO `_require_owner` 하나이고 루프는 그 예외를 그대로 올린다.

## 순서

```mermaid
flowchart LR
    A[1 정책·플래그] --> C[3 갱신 루프·서비스]
    B[2 DTO renew_claim] --> C
    C --> D[4 지표·조립·ADR]
    C --> E[5 통합 시험]
```

### 1. 정책과 플래그

- 바꾸는 것: `LeaseRenewalPolicy` + `AnalysisQueuePolicy.lease_renewal` + validator, 두 manifest 절, `RuntimeSettings.analysis_lease_renewal_enabled`, 두 lane 의 `lease_seconds` docstring·yml 주석. 시험: `every×3 > ttl` 거절, `ttl ≥ visibility − extend_every` 거절
- 검증: `uv run pytest tests/unit/application/policies tests/unit/infrastructure/policies -m "not eval"` · `uv run mypy`
- 되돌리기: 이 커밋만 revert

### 2. DTO `renew_claim`

- 바꾸는 것: 두 run DTO 에 `renew_claim`, `tests/doubles/run_claims.py` 에 `renew` 규칙·`renews` 판별. 시험(`test_run.py` 둘): 만료된 임대라도 자기 소유면 갱신, 다른 소유자 · ACCEPTED · TERMINAL 은 Conflict
- 검증: `uv run pytest tests/unit/application/meeting_analysis/test_run.py tests/unit/application/project_analysis/test_run.py -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 3. 갱신 루프와 서비스 배선

- 바꾸는 것: `run_claims.py` `renewing_lease` · `LeaseUnconfirmedError` · `RenewalOutcome`, 두 서비스의 `_run` · `_claim` · Conflict 분기 · `report_renewal`. 시험(회의 `MemoryRuns` 단위): 소유권 상실이면 생성이 취소되고 거짓 + `lost`, 연속 실패가 `(ttl − every)` 에 이르면 취소 + `unconfirmed`(그 전은 `failed` 만), 플래그 off 면 claim 이 `lease_seconds` 이고 갱신 쓰기 0, 정상이면 `renewed` 가 오르고 종결 뒤 갱신이 멈춤, 관측 콜백 예외가 실행을 깨지 않음
- 검증: `uv run pytest tests/unit/application/meeting_analysis tests/unit/application/project_analysis -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 4. 지표·조립·ADR

- 바꾸는 것: `AnalysisRunObserver.report_renewal`(0 선등록 · 간격 히스토그램), `analysis_lanes.py` · `container/__init__.py` 플래그 배선, ADR 둘과 `docs/README.md`. 시험: 관측 클래스 생성만으로 `lease_renewal` 네 값 0
- 검증: `uv run pytest tests/unit/infrastructure/observability/test_analysis_runs.py tests/unit/infrastructure/test_container.py -m "not eval"`
- 되돌리기: 이 커밋만 revert

### 5. 통합 시험(DB)

- 바꾸는 것: `test_meeting_queued_execution.py` — 갱신 중 사망(취소 + 정리 실패)한 실행을 다른 일꾼이 `ttl` 전엔 busy · 뒤엔 재시작 인수. `test_project_execution.py` — 갱신 중 다른 owner 가 인수하면 원 소유자의 생성이 취소되고 거짓. `test_meeting_analysis_runs.py` — 옛 판정식(`reclaim_expired`)이 짧은 임대를 만료 뒤에만 인수(롤링 호환)
- 검증: `uv run pytest tests/integration/test_meeting_queued_execution.py tests/integration/test_project_execution.py tests/integration/test_meeting_analysis_runs.py -m "not eval"`
- 되돌리기: 시험만이라 revert 영향 없음

## 마지막 관문

5 까지 끝난 뒤 `uv run ruff check . && uv run mypy && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest` 를 통째로 한 번 돌린다. PR 은 APP-871 · APP-872 가 `dev` 에 들어간 뒤 감독이 연다.

## 안 하는 것

- SQS 가시성 · 연장 주기 · 한 판 기한 변경 — spec 「범위 밖」
- 갱신을 이벤트 루프 밖으로 — 포화 구간 실측 뒤
- 알람 규칙
