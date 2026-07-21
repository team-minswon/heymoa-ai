# 05 지금 단계는 구현을 위한 표준화, 기반 설계 + PRD 및 개발 문서 작성이야

## 요청

지금 단계는 구현을 위한 표준화, 기반 설계 + PRD 및 개발 문서 작성이야

## 응답

이해했어. 이번 단계 산출물은 **문서와 규약 파일**이고 코드는 A1 이슈로 넘어간다.

## 이번 단계에 쓸 문서 세트 (7개, 중복 0)

| 파일 | 독자 | 담는 것 | 안 담는 것 |
|---|---|---|---|
| `docs/prd.md` | 사람 | 이 서비스의 유일한 사용자(heymoa-server), 책임 경계, 비기능 요구(멱등·지연·토큰 취급), A1~A5 인수 기준, 스코프 아웃 | 3-서비스 아키텍처 근거 → `../docs` 스펙 링크 |
| `docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md` | 사람 + 에이전트 | 오늘 확정한 9섹션 (레이어·테스트·SOLID 장치·병렬·harness·이슈 루프) | 태스크 단위 계획 → writing-plans |
| `docs/development.md` | 사람 + 에이전트 | 셋업, 명령어, 테스트 전략, CI 6잡, 계약 동기화, 브랜치·PR·이슈 루프 실무 | 설계 근거 → design 문서 |
| `CLAUDE.md` (200줄 미만) | 매 세션 자동 로드 | 명령어 5개, 레이어 그림, 불변 규칙 4개, **문서 지도** | 절차·근거 (그건 위 문서들) |
| `.claude/rules/{domain,application,presentation,tests}.md` | 해당 경로 편집 시만 | 경로별 규칙 (`paths:` frontmatter) | 전역 규칙 |
| `contracts/*.yml` + `README.md` | 에이전트 | `../docs/contracts` 미러 + "손수정 금지" 표시 | 원본 |
| `README.md` | 처음 오는 사람 | 5줄 + 문서 지도 | 나머지 전부 |

`.claude/skills/next-issue/`는 **이번에 안 만든다** — Linear 인증 전이라 쿼리를 검증할 수 없다. 검증 못 한 스킬은 쓰레기.

## 미답 항목은 기본값으로 확정하고 문서에 박는다 (틀리면 말해줘)

- 뒤집힌 3가지 → **채택** (서브에이전트 자작 0 / import-linter / 구현 병렬 금지)
- 훅 차단층 → **넣는다.** PreToolUse deny, domain·application에 프레임워크 import 차단
- 동시 worktree 상한 → **2**
- Linear 접근 → **`LINEAR_API_KEY` + GraphQL**. 나중 자동 루프까지 살아남는 쪽

## 한 가지만 물을게

툴 설정(`pyproject.toml`의 ruff/mypy/pytest/importlinter 섹션, `.pre-commit-config.yaml`)을 —

**A. 지금 실제 파일로 쓴다** — 표준이 즉시 강제됨. 단 코드가 0줄이라 `lint-imports`가 가리킬 패키지가 없어 **검증 불가**. 빈 `__init__.py` 4개를 같이 만들면 검증되지만 그건 구현 시작.

**B. `docs/development.md` 안에 복붙 가능한 블록으로 둔다** — A1 이슈의 첫 태스크가 그대로 옮겨 붙이고 그 자리에서 검증. 죽은 설정 파일이 안 생김.

기본은 **B**로 갈 생각이야. A를 원하면 빈 패키지 골격까지 같이 만들지 여부도 알려줘.
