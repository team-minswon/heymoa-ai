# APP-131 무인 구간에서 대신 내린 결정

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 이슈 대조 | "챗봇 케이스 추가"를 스코프에서 뺌 | 이미 있음 (`tests/eval/chat_data/` 7건, note 4·workspace 2·mixed 1). 성공 기준 "최소 3건" 충족 | 케이스가 부족하다고 판단되면 골든셋 브리프 방식으로 추가 |
| 설계 승인 | v3 `item.run()` 대신 v4 `dataset.run_experiment` + 별도 수동 스크립트 | 레포가 langfuse 4.14.1(v4)이고 `item.run()`은 v4에서 제거됨. pytest hook 방식이 성립 안 함 | v4가 pytest 통합 경로를 다시 열면 스크립트를 접고 fixture로 회귀 |
| 설계 승인 | 규칙 9개를 `tests/eval/analysis_rules.py` 순수 함수로 추출, pytest 게이트와 평가자가 공유 | 규칙을 두 곳에 복사하면 갈라짐. LLM 없이 유닛 테스트 가능해짐 | 챗봇 이관 때 구조가 안 맞으면 evaluators를 따로 팜 |
| 설계 승인 | LLM-as-judge(선택 항목) 안 함 | `docs/llmops/eval.md`가 roadmap 트리거로 이미 미룸 | 규칙이 통과하는데 나쁜 요약이 나올 때 |
| 문서 위치 | 설계를 `docs/issues/APP-131-eval-langfuse-datasets/`에 둠 (이슈 본문은 APP-129 하위를 가리킴) | 이슈 작성 시점보다 docs-layout 규칙(이슈 하나 = 폴더 하나)이 나중에 확정됨 | 안 되돌림 |
| 과금 실행 | 데이터셋 실행 실측은 키가 있으면 1회만 | autonomous-run 규칙 (과금 실행은 한 번만) | 사람이 수동으로 재실행 |
