# APP-600 S1 smoke 실험 보고서

## 결론

APP-600 `live.s1` 후보는 동결 bundle
`f9dd8aabdf66252b4e1743b47ffbfa50c78728680e2b2bdfa24ea1d091b10dbf`로
smoke 1 → 2 → 4 실행을 모두 정상 종료했다. 그러나 smoke 4의 동결
expectation 재검증에서 4건 중 2건만 통과했다. 후보는 recall 품질 관문을
통과하지 못했으므로 holdout A/B를 열지 않고 중단한다.

이 문서는 제품 S1 smoke 결과만 다룬다. 이후 사용자가 별도로 승인한 공개·개발 데이터 검색
pilot은 제품 candidate 실행과 분리했으며, 결과·PostgreSQL 제약·비용식은
[`retrieval-pilot-report.md`](retrieval-pilot-report.md)에 기록한다. 검색 pilot은 이 S1 후보의
`REDESIGN_REQUIRED` 판정을 뒤집거나 새 bundle 승인으로 간주하지 않는다.

## 실행 조건

- workflow / lane: `live` / `live.s1`
- dataset: `synthetic-live-power-226`
- data class: `synthetic`
- mode: provider `record`
- remote 결과 업로드: 비활성
- 실제 회의 본문 사용: 없음
- 후보 bundle 승인: 동일 사용자 review의 `APPROVE`
- 실행 순서: `smoke_1` → `smoke_2` → `smoke_4`

## 실행 결과

| 단계 | run | 실행 | expectation | 실제 비용 | 추정 비용 |
|---|---|---:|---:|---:|---:|
| smoke 1 | `e002-app-600-live-s1-smoke-1-retry-1-2026-09-15-live` | 1/1 성공 | 1/1 통과 | $0.00067565 | $0.00135130 |
| smoke 2 | `e003-app-600-live-s1-smoke-2-2026-09-15-live` | 2/2 성공 | 2/2 통과 | $0.00083915 | $0.00167830 |
| smoke 4 | `e004-app-600-live-s1-smoke-4-2026-09-15-live` | 4/4 성공 | 2/4 통과 | $0.00175966 | $0.00351932 |
| 합계 |  | 7/7 성공 | 5/7 통과 | $0.00327446 | $0.00654892 |

성공한 세 실행은 모두 실행 원장에 `STARTED` 뒤 `FINISHED`로 남았다.
총 product call은 7회다. smoke 4의 productive latency는 3,098.57ms,
3,368.82ms, 2,108.60ms, 2,336.52ms였다.

## 실패 분석

`syn-power-003`과 `syn-power-004`는 provider 호출과 output schema 검증에는
성공했지만 `changes=[]`를 반환했다.

- `syn-power-003`: sequence 2의 “고객 상담 야간 처리 작업에서 미처리 항목
  6건”을 `ISSUE/CREATE`로 남겨야 했지만 명제를 만들지 않았다.
- `syn-power-004`: sequence 2의 “재고 보충 야간 처리 작업의 완료율은 59%”를
  `STATUS_REPORT/CREATE`로 남기고 보류된 “10월 15일” 정정은 제외해야 했지만
  명제를 만들지 않았다.

두 case 모두 EVENT는 위반, FINAL은 `not_applied`, FORBID는 통과했다. 즉,
예상 밖 명제를 만든 precision 실패가 아니라 적격 명제를 누락한 recall 실패다.
현재 근거만으로 cross-batch reference와 late correction 가운데 어느 요소가
주원인인지는 분리할 수 없으며, 이는 다음 prompt 보완에서 검증할 hypothesis다.

```mermaid
flowchart LR
    A["동결 bundle 승인"] --> S1["smoke 1: 1/1"]
    S1 --> S2["smoke 2: 2/2"]
    S2 --> S4["smoke 4: 실행 4/4"]
    S4 --> Q{"expectation 품질"}
    Q -->|"2/4 통과"| R["후보 재설계"]
    Q -.->|"통과 못함"| H["holdout A/B"]
```

## 선행 실패와 원장 보존

첫 smoke 1 시도
`e001-app-600-live-s1-smoke-1-2026-09-15-live`는 worktree에 provider 환경
연결이 없어 인증 거부로 실패했다. 이 시도는 성공으로 덮지 않았고 실행 원장에
`STARTED` → `FAILED`, 비용 원장에 usage 판독 불가 호출로 보존했다. 같은 실험
이름을 재사용하지 않고 새 사전등록 이름 `smoke-1-retry-1`과 새 bundle hash로
다시 승인받은 뒤 실행했다.

## 판정과 다음 관문

- 판정: `REDESIGN_REQUIRED`
- holdout A/B: 미실행·미소진
- pair 및 제품 통합 benchmark: 미실행
- 운영 기본 `live.s0`: 변경 없음
- APP-601 기준선 사용: 금지 유지

다음 candidate는 누락 두 case를 직접 정답으로 학습시키는 식의 예시 추가를
피하고, 확정된 관찰·지속 장애의 적격성 및 보류된 정정과 원래 상태의 관계를
일반 규칙으로 보강해야 한다. bundle이 바뀌면 hash를 새로 계산하고 review를
다시 `REQUEST_CHANGES`에서 시작한 뒤 smoke 1 → 2 → 4를 새 실행 이름으로
재수행한다.
