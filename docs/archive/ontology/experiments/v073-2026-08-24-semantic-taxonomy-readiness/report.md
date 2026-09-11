# v073 — semantic taxonomy readiness

작성: 2026-08-24 · 상태: **사전등록·AI silver 유형판 완료, quota 보강 대기**

## 0 회차 요약

APP-452의 durable semantic taxonomy가 6개 실제 회의 유형에서 사람에게 재현 가능하고,
미지원 durable 의미의 유병률이 V2 진입선을 넘는지 본다. APP-466 분류기 품질이나 live dispatch
준비도를 주장하는 회차가 아니다.

## 1 들어갈 때의 가설

`docs/protocol/hypotheses.md` H-21. 사람 7일 재주석 신뢰도와 evidence exact coverage를 먼저
통과해야 taxonomy completeness를 해석한다.

## 2 수행할 실험

6개 유형 각 calibration 2세션 뒤 artifact를 동결한다. locked는 유형별 10세션에서 시작해
불확정이면 유형별 2세션씩 최대 120까지 늘린다. locked의 20%를 7일 뒤 사람·모델 각각
재주석/재실행한다. 모델은 `gpt-5.6-sol`, high, Batch, strict JSON, `store=false`, no tools,
truncation disabled이며 회차 상한은 USD 15다.

## 3 관측

88세션 전체를 AI 단일판정 `[silver/ours]`로 유형화했다. 사람 판정이나 human gold로 보지
않는다. 업무회의로 포함 가능한 세션은 35개였고 brainstorming 12, interview 12,
planning/status 9, retrospective 2, negotiation 0, operations/incident 0이었다. 승인 receipt는
정확한 dataset hash에 묶어 private 경로에 만들었지만, 6유형 quota가 충족되지 않아 유료
Batch는 제출하지 않았다. 현재 API 지출은 USD 0이다.

## 4 반영

⬜ 실제 verdict 뒤 기록

## 5 기각·정정

⬜ 실제 verdict 뒤 기록

## 6 다음 회차로

현재 실행 순서: 부족 유형 승인 수집·silver 유형 판정 → calibration → artifact hash 동결 →
locked 60 → 7일 repeat → 필요 시 순차 확대. 현재 최소 추가 수집량은 planning/status 3,
retrospective 10, negotiation 12, operations/incident 12세션이다. 선행조건 전에는 유료 Batch를
제출하지 않는다.
