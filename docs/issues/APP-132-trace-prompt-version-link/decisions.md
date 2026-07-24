# 무인 구간에서 대신 내린 결정 (APP-132)

| 게이트 | 내가 고른 것 | 왜 | 되돌리려면 |
|---|---|---|---|
| 설계 승인 | `resolve_prompt`가 (텍스트, PromptClient)를 함께 돌려주고, 그래프는 client가 있을 때만 `ChatPromptTemplate`(메시지 인스턴스) 경로로 링크 | SDK 소스(v4.14.1) 확인 결과 링크 등록은 `on_chain_start`에서만 일어남. LLM invoke config metadata로는 링크 안 됨. 템플릿에 문자열을 넣으면 전사 속 `{}`가 f-string 변수로 해석돼 터짐 → 메시지 인스턴스 + `.metadata` 후행 세팅으로 회피(런타임 검증 완료) | 그래프의 조건 분기를 지우고 direct invoke로 복귀 |
| 링크 없는 경로 유지 | client가 없으면(키 없음·fallback) 기존 direct `ainvoke` 경로 그대로 | 문서가 "fallback은 링크 안 됨"이라 명시. 테스트의 `FakeModel`이 Runnable이 아니라 파이프(`template \| model`)가 안 돎 — 링크가 없는데 템플릿을 끼울 이유도 없음 | 테스트 모델을 Runnable로 바꾸고 경로 단일화 |
| 브랜치 slug | `feat/app-132/trace-prompt-version-link` | 원래 slug(`trace-prompt-link`)가 try-01 worktree에 잡혀 있어 checkout 불가 | try-01 정리 후 브랜치명 통일 |
| 문서 폴더 | `docs/issues/APP-132-trace-prompt-version-link/` | 이슈 본문은 APP-129 하위라 했지만 `docs-layout` 규칙(이슈 하나 = 폴더 하나, slug는 브랜치와 동일)과 아티팩트 지시가 APP-132 폴더를 가리킴 | 문서를 APP-129 폴더로 이동 |
| eval 미실행 | `pytest -m eval`을 돌리지 않음 | 프롬프트 내용이 안 바뀜(링크 배선만 추가) — 재검증 대상이 없고 과금됨 | 프롬프트 내용을 바꾸는 순간 실행 |
