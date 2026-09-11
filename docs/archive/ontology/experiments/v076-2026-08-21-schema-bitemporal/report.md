# v076 — schema · append bitemporal

작성: 2026-08-21 · 상태: **완료 · append-bitemporal 유지**

## 0 회차 요약

동일한 시간 사건을 마지막 값만 남기는 overwrite-current와 valid/recorded 시간을 함께
보존하는 append-bitemporal에 적용해 과거 답 보존을 비교한다. 제품 user flow는 바꾸지 않는다.

## 1 들어갈 때의 가설

정상 대체·미래 효력·지연 도착·사후 정정·valid 순서 역전·철회 각 40개, 총 240개에서
append-bitemporal이 240/240을 보존해야 유지한다. 제품 계약으로 만든 `[silver/ours]` 판이다.

## 2 수행할 실험

각 probe는 `valid_at`과 `known_at(recorded time)`을 독립적으로 주고 기대 revision을 갖는다.
두 팔에 동일 사건과 probe를 적용한다. OpenAI 호출은 없다.

## 3 관측

| 팔 | 보존 scenario | scenario rate | 맞은 probe | probe rate |
|---|---:|---:|---:|---:|
| overwrite-current | 0/240 | 0% | 240/480 | 50% |
| append-bitemporal | 240/240 | 100% | 480/480 | 100% |

여섯 패턴 모두 overwrite-current `0/40`, append-bitemporal `40/40`이었다. 기대 산출물
240개와 실제가 일치했고 OpenAI 비용은 0 USD다.

## 4 반영

사전등록 기준 240/240을 충족했으므로 append-only 이중시간 팔을 유지한다. 현재값을 갱신하는
projection은 둘 수 있지만, 정본에서 이전 사실 행을 덮어쓰면 안 된다. `valid_at`과 시스템이
알게 된 `recorded_at/created_at`을 독립적으로 보존한다.

## 5 기각·정정

overwrite-current를 과거 답·지연 도착을 다루는 정본으로 쓰는 선택을 기각한다. 다만 이 결과는
실제 사용자 분포가 아니라 제품 계약으로 만든 `[silver/ours]` 판이다. 두 probe 중 하나는
의도적으로 과거/지연 상태를 묻기 때문에 50% 격차 자체를 외부 효능 수치로 일반화하지 않는다.

## 6 다음 회차로

다음 제품 migration에서 append-only fact/version 행과 현재 projection을 분리하고, 늦게 도착한
옛 사건이 최신 결정을 되돌리지 않는 PostgreSQL 통합 시험을 추가한다. 기존 승인 묶음 흐름은
변경하지 않는다.
