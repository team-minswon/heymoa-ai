# .harness — 개발 하네스 원장

**설정 파일 원본은 여기 없다** — Claude Code가 `.claude/`에서만 읽기 때문이다. 옮기면 조용히 안 돈다.
여기 있는 것은 하네스의 **운영**이다: 어떤 구성으로 돌고 있고(README), 무엇이 왜 바뀌었고(CHANGELOG),
어떻게 깎으며(discipline), 각 턴이 어떤 하네스로 실행됐나(sessions).

| 파일 | 역할 |
|---|---|
| [CHANGELOG.md](CHANGELOG.md) | 버전 + 날짜. **첫 `## v` 줄이 현재 버전의 단일 출처** |
| [discipline.md](discipline.md) | 하네스를 어떻게 깎고 유지하는가 — 증상별 처방, 세 가지 테스트 |
| `sessions/<user>/<yyyy-mm-dd>/NN-slug.md` | 요청·응답 전문. 헤더에 `하네스 vX.Y.Z · <git SHA>` 스탬프 |
| `sessions/<user>/<yyyy-mm-dd>/NN-slug.sdd/` | 그 턴의 SDD 산출물 — brief · report · review · progress |
| `.last-*` | 세션 포인터 (gitignore) |

## 하네스 구성요소 (원본 위치)

| 파일 | 무엇 |
|---|---|
| `.claude/settings.json` | 훅 등록 (UserPromptSubmit, Stop) |
| `.claude/hooks/harness_log.py` | 기록·수거 |
| `CLAUDE.md` | 매 세션 로드되는 규약 |
| `contracts/` | 계약 미러 — 에이전트가 구현 기준으로 삼는 것 |
| `docs/superpowers/specs/` | 설계 결정 |
| superpowers 6.1.1 (플러그인) | brainstorming → writing-plans → SDD. **서브에이전트 프롬프트도 여기 것을 쓴다** |

`.claude/agents/`는 없다 — 자작 0개가 설계 결정이다.
근거: [foundation design §7](../docs/superpowers/specs/2026-07-21-heymoa-agent-foundation-design.md)

## 바꿀 때

위 구성요소를 고치면 `CHANGELOG.md`에 한 줄 + 버전 올림. 그래야 과거 턴의 스탬프가 의미를 갖는다.

## 주의

요청·응답 전문이 그대로 들어간다. **리포는 private을 유지한다.**
