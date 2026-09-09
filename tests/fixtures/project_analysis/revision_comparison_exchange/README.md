# 승인항목 revision 변경 뒤 비교 입력

APP-462의 실제 PG `WriteApprovedKnowledgeItemHandler` → `CaptureProjectComparisonRequestService` 저장 원문이다. 전후 승인 판은 2→3, 항목 revision은 1→2이며 옛 관계는 끝점 그대로 current=false로 저장되고 다음 입력에서 제외된다. `server-facts.json`의 SHA와 원문을 대조했다. 서버 checkpoint는 `feature/app-462-approved-knowledge@899cf2da`, owner 문서는 `docs/app-462/approved-knowledge@648e8a3`이다.

상위 승인 판 증가는 fixture가 같은 프로젝트 잠금 트랜잭션에서 수행했다. 전체 승인 API·사용자 승인 권한 검증이나 실모델 품질의 증명이 아니다. 회의의 실제 APPLIED/화자 처리 사실을 유지하고 AI 진행 fixture만 그 run/range에 맞춘다.

원본: `/tmp/pro-34-app462-revision-comparison-exchange/`. 기존 ready comparison 교환은 변경하지 않는다. AI 테스트는 두 요청을 그대로 접수하고 합성 모델로 생성·보관·재전달을 실행한다.

`before/after.callback.json`과 두 receipt는 최초 AI HTTP·PG 실행의 보관 원문이다. 재실행은 새 run/resultVersion을 만들며 원본 requestId와 입력 버전의 대응·정확한 참조·보관 결과 재전달을 검증한다.

`server-receipt.json`은 전달한 after callback의 실제 서버 HTTP·PG 수신 기록이다. 보관 요청·callback 바이트와 중복 204를 대조했다. 수신 fixture의 approvedCounts=0이며 승인 적용 검증과 구분한다.
