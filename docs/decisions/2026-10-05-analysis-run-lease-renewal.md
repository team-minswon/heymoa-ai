---
date: 2026-10-05
scope: service
status: active
---

# 분석 실행 임대는 짧게 쥐고 실행하는 프로세스가 DB 시계로 갱신한다

2026-09-29 ADR 은 임대를 claim 때 한 번 적고 늘리지 않았다(회의 360초 · 프로젝트 150초). 일꾼이 죽으면
SQS 메시지는 마지막 가시성 연장 뒤 120초에 다시 보이지만 임대가 남아 있어 두 번째 수신자는 busy 로
돌아가고, 인수는 임대 만료 뒤 첫 수신(120초 격자)에야 일어났다 — 계산상 회의 331~480초(설계 검토 c2
§1-B). 그 ADR 이 적어 둔 「되돌리는 조건」(재실행이 server 기한을 넘겨 사용자가 실패를 봄)을 운영
사건 전에 닫는다(APP-873).

| 규칙 | 무엇 |
|---|---|
| 값 | `heymoa.yml` `analysis_queue.lease_renewal` 의 `ttl_seconds` · `every_seconds`. 불변식 `every × 3 ≤ ttl`(갱신 두 번을 놓쳐도 산다) · `ttl < 가시성 − 연장 주기`(첫 재가시에 인수된다)는 정책이 기동 때 거부한다 |
| 갱신 | `_run` 이 생성·전달과 나란히 주기마다 `renew_claim(owner, DB now + ttl)` 을 쓴다(`run_claims.renewing_lease`). 행 잠금 아래 `_require_owner` + RUNNING 만 보고 만료 여부는 묻지 않는다 — 아직 자기 소유면 되찾는다 |
| 상실 | Conflict(다른 소유자 · RUNNING 아님)면 생성을 취소하고 busy 로 끝난다. DB 오류는 다음 주기에 다시 가고, 연속 실패가 `ttl − every` 에 이르면 임대를 확인할 수 없으므로 같은 경로로 멈춘다 |
| 인수 | 판정식은 그대로다 — `claimed_until < DB now()` 를 행 잠금 아래에서. 옛 일꾼과 새 일꾼이 섞여도 같다 |
| 플래그 | `ANALYSIS_LEASE_RENEWAL_ENABLED=false` 면 claim 이 lane 정책의 `lease_seconds` 로 적고 갱신 태스크가 없다. 코드 경로가 이전과 같다 |
| 지표 | `heymoa.analysis_run.lease_renewal{outcome}` 과 갱신 간격 히스토그램. 임대 여유는 `ttl − 간격` 이다 |

## 대가

이벤트 루프가 `ttl` 넘게 멈추면 살아 있는 소유자의 임대가 만료된다. 인수는 복제 메시지 보유자가 있거나
연장도 멈춰 재가시됐을 때만 일어나고, ECS 헬스가 65~95초 정지에서 태스크를 교체하므로 그보다 긴
정지를 살려 둘 능력은 이전에도 없었다. 선점되면 재시작 예산 1 과 LLM 1판을 잃는다. 갱신 쓰기는 실행당
분당 4회 행 잠금이다.

## 되돌리는 조건

- 갱신 때문에 선점된 살아 있는 실행(`lease_renewal{outcome=lost}` 가 오르고 그 run 을 인수한 쪽이
  재시작한 경우)이 4주에 2건 이상이면 플래그를 끄고 값을 다시 본다
- 포화 구간 루프 정지 실측이 `ttl − every` 를 넘기면 값을 올리거나 갱신을 루프 밖으로 뺀다
