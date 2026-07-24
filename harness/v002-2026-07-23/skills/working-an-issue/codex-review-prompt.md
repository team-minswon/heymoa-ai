`dev` 브랜치 대비 이 브랜치의 커밋 변경(diff)을 리뷰해 주세요. 이 레포는 heymoa-ai(FastAPI + LangGraph, 내부 전용)입니다.

**먼저 `harness/v002-2026-07-23/skills/code-review/SKILL.md`를 읽고 그대로 따르세요.**
심각도(P1/P2/P3)와 위험도(blast/blocking/local/speculative) 라벨, 먼저 훑을 되풀이된 결함,
"찾은 것을 전부 한 번에" 규칙, 출력 형식이 전부 거기 있습니다.

리뷰 기준의 원본은 `AGENTS.md`와 `CLAUDE.md`입니다. 레이어 방향
(domain ← application ← infra/presentation), `toolCredentials` 유출,
계약 원본(`../docs`의 `origin/main`), 한국어 존댓말(문서·spec·ADR까지 전부)을 봅니다.

추측이면 `speculative`로 표시해 주세요. 확인 안 된 지적을 단정으로 쓰면
없는 함정을 피하는 구조가 생기고, 그건 되돌리기 비쌉니다.
