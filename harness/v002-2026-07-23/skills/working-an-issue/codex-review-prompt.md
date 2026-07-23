`dev` 브랜치 대비 이 브랜치의 커밋 변경(diff)을 리뷰해 주세요. 이 레포는 heymoa-ai(FastAPI + LangGraph, 내부 전용)입니다.

리뷰 기준은 `AGENTS.md`·`CLAUDE.md`가 원본입니다 — 그대로 따르세요.
레이어 방향(domain ← application ← infra/presentation), `toolCredentials` 유출,
계약 원본(`../docs`의 `origin/main`), 한국어 존댓말, 지적은 무엇·어떻게·왜.

정적 분석으로는 안 보이는 맥락을 알려 드립니다.

- `harness/`의 skill·rule은 **에이전트 실행 지시 마크다운**입니다. "코드 버그"가 아니라
  **지시가 일관되고 실행 가능한지**로 봐 주세요. 특히 **문서·skill 사이 모순** —
  같은 규칙이 두 곳에서 다르게 말하거나, 한 문서가 다른 문서를 무효로 만드는 자리.
- `Artifact` 툴과 `artifact-design` skill은 이 하네스 런타임에 **존재합니다.**
  프로젝트 `settings.json`이나 플러그인 목록에 없다고 부재로 판단하지 마세요.
- 한국어 규칙은 **문서·spec·ADR까지 전부 존댓말**입니다(평어는 위반).

심각도(P1/P2), 파일:줄, 무엇·어떻게·왜로 적어 주세요. 추측이면 추측이라고 밝혀 주세요.
확인 안 된 지적을 단정으로 쓰면 없는 함정을 피하는 구조가 생깁니다.
