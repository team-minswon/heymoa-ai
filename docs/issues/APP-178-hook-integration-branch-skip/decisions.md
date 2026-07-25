# APP-178 무인 결정 원장

무인 구간에서 사용자 승인 없이 통과시킨 게이트를 남긴다(`autonomous-run`).

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 설계 승인 (brainstorming) | 이슈 제안(upstream 판정) 대신 이름 글롭 `*/main·*/dev`로 skip | 실측: 표준 흐름의 모든 작업 브랜치가 `origin/dev`를 추적해 upstream 판정은 작업 브랜치 전부를 건너뛴다. 글롭은 실측 사례(`LeeSwallow/dev`)만 덮고 작업 브랜치는 남긴다. 되돌릴 수 있는 결정이라 진행 | 글롭을 upstream 판정으로 되돌림 — 단 spec 결정표의 실측을 먼저 반박해야 함 |
| 설계 승인 (brainstorming) | ②를 코드 없이 README 문서로만 처리 | 워커에 hooksPath를 켜는 코드가 없다(수동 세션 동작). 코드로 막을 대상이 없어 문서가 유일한 지점. 변경 범위 제약(hook·README·테스트)과도 일치 | 워커에 hooksPath 검증 코드가 생기면 그 코드에서 `git -c`로 거는 방식 강제 |
| 계획 검토 (writing-plans) | pre-commit skip에 임시 저장소 통합 테스트 추가 | skip 로직이 지금 무커버리지. 회귀(①)와 과도한 넓힘을 한 테스트 쌍으로 잡는다. 추가는 되돌리기 쉬움 | 테스트가 flaky하면 사유 기록 후 제거 |
