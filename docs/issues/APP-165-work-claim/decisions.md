# APP-165 무인 구간 결정 기록

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| brainstorming 설계 승인 | 생략하고 spec 직행 | 이슈 본문이 "어떻게"(전이=선점, 실패 시 skip)까지 명시함 | spec.md 폐기 후 재설계 |
| planner 기용 여부 | 미기용, orchestrator가 spec·plan 직접 작성 | 변경이 두 파일 ~40줄. 위임 왕복 비용이 계획 가치를 넘음 | plan.md를 planner에게 다시 맡김 |
| 선점 방식 승인 | check-then-set (CAS 없음) | Linear GraphQL에 CAS가 없고, 이슈가 완전 원자성을 요구하지 않음 | claim에 별도 락 수단 추가 |
| claim `False`의 limit 소모 | 소모 안 함, results 미집계 | 다른 run의 정상 선점을 이 run의 실패로 세면 리포트가 왜곡됨 | work()의 continue를 results 적재로 변경 |
| claim 예외의 집계 | results에 실패로 집계(복귀·댓글 없음) | 미집계면 전건 실패 시 all([]) 참으로 exit 0 오보. 전이 성공 불확실·Linear 장애 중이라 복귀·댓글은 위험 | 예외도 미집계 skip으로 되돌림 |
| 실패 시 Todo 복귀 주체 | 드라이버 단독(work 워커 세션은 프롬프트로 금지) | 두 곳이 복귀하면 다른 run B의 재선점을 뒤늦게 풂 | 세션 프롬프트의 복귀 금지 줄 제거 |
