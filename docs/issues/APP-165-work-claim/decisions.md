# APP-165 무인 구간 결정 기록

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| brainstorming 설계 승인 | 생략하고 spec 직행 | 이슈 본문이 "어떻게"(전이=선점, 실패 시 skip)까지 명시함 | spec.md 폐기 후 재설계 |
| planner 기용 여부 | 미기용, orchestrator가 spec·plan 직접 작성 | 변경이 두 파일 ~40줄. 위임 왕복 비용이 계획 가치를 넘음 | plan.md를 planner에게 다시 맡김 |
| 선점 방식 승인 | check-then-set (CAS 없음) | Linear GraphQL에 CAS가 없고, 이슈가 완전 원자성을 요구하지 않음 | claim에 별도 락 수단 추가 |
| claim 실패의 limit 소모 | 소모하지 않음 | 다른 run의 정상 진행을 이 run의 실패로 세면 리포트가 왜곡됨 | work()의 continue를 results 적재로 변경 |
