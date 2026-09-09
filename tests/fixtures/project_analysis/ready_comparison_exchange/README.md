# 준비된 비교 원문 교환

2026-09-09 APP-462 server PG export 원문이다. 실제 APPLIED 종결 순서와 화자 처리 대상 ID, 검토 citation과 승인 근거가 포함된다. `server-facts.json`은 export 시점의 저장 사실 기록이다.

AI 테스트는 원문 run/구간과 같은 PROCESSED 소비 이력을 자기 테스트 DB에 구성한다. 합성 모델의 MENTIONS 결과를 실제 번호 복원·의미 검증·실행 저장·callback으로 연결한다. 재언급 효과는 근거 추가만이며 승인 정본은 수정하지 않는다. 실모델의 의미 판정 품질은 검증하지 않는다.
