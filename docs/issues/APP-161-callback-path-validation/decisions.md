# APP-161 무인 구간에서 통과시킨 게이트

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| planner 투입 여부 | 생략, orchestrator가 spec·plan 직접 작성 | 설계가 검증기 하나 + 테스트 분량. 계약 대조는 이미 끝냄 | spec/plan을 planner가 재검토 |
| 설계 승인 (brainstorming 생략) | 검증 자리를 pydantic `model_validator`로 | analysisId·callbackUrl 둘 다 payload 안, settings 불필요, 기존 400 핸들러 재사용 | 라우트로 옮기면 origin 검증 옆에 병합 가능 |
| query·fragment 처리 | 있으면 400 | 계약이 URL 전체 형태를 고정, 허용할 근거 없음 | validator에서 query·fragment 검사 두 줄 삭제 |
| 기존 202 테스트 의미 변경 | analysisId 불일치 202 기대를 계약 일치 케이스로 교체 | 이 이슈의 목적 자체가 그 동작 제거 | git revert |
