# harness v001 — 2026-07-22

스캐폴드 단계의 하네스. **agent와 hook은 아직 비어 있다.**

## rule — 매 세션 읽힌다

| rule | 무엇 |
|---|---|
| [`docs-layout`](rules/docs-layout.md) | 설계·계획을 어디에 쓰나. superpowers 기본 경로를 덮는다 |
| [`visualize`](rules/visualize.md) | 문서·응답·리뷰에 mermaid를 먼저 쓴다. `AGENTS.md`의 리뷰 규칙을 나머지로 넓힌다 |
| [`writing-issues`](rules/writing-issues.md) | 이슈는 설계 문서가 아니다. 네 덩어리로 짧게 쓰고 spec을 링크한다 |
| [`issue-tracking`](rules/issue-tracking.md) | 상태 전이 시점과 댓글을 다는 다섯 순간 |
| [`autonomous-run`](rules/autonomous-run.md) | 사용자가 자리를 비운 구간에서 승인 게이트를 스스로 통과하고 기록한다 |

`.claude/rules/`는 CLAUDE.md와 같은 우선순위로 **launch 때 전부 로드된다.**
그래서 **CLAUDE.md를 안 건드리고도 항상 걸리는 규칙을 하네스가 가질 수 있다.**
대신 매번 컨텍스트를 먹으니 짧게 쓴다 — 자세한 절차는 skill로 내린다.

skill이 아니라 rule에 두는 기준: **skill을 안 열어도 걸려야 하는가.**
경로 규칙이 그렇다. `brainstorming`을 직접 부르면 `working-an-issue`를 안 거치기 때문이다.

## skill — 부를 때 읽힌다

| skill | 언제 |
|---|---|
| [`working-an-issue`](skills/working-an-issue/SKILL.md) | 이슈 하나를 시작할 때. 선택 → 브랜치 → 설계 → 구현 → 병합 |
| [`committing`](skills/committing/SKILL.md) | 커밋을 자를 때 |

둘 다 **실제로 밟은 지뢰만** 적혀 있다. 상상으로 쓴 규칙은 넣지 않는다 —
틀린 스킬이 나오고, 그건 없는 것보다 나쁘다.

## agent와 hook이 비어 있는 이유

superpowers(프로세스)와 ponytail(과설계 억제)이 지금 필요한 걸 덮는다.
그 위에 얹을 것은 이 도메인의 판단 기준인데, 무엇이 부족한지는 겪어봐야 안다.
넣을 후보와 각각의 트리거는 [`docs/roadmap.md`](../../docs/roadmap.md)에 있다.

## 어떻게 연결되나

| 종류 | 연결 |
|---|---|
| rule | `.claude/rules` → `harness/v001-2026-07-22/rules` 심링크 |
| skill | `.claude/skills` → `harness/v001-2026-07-22/skills` 심링크 |
| hook | `settings.json`에서 `${CLAUDE_PROJECT_DIR}/harness/v001-2026-07-22/hooks/...` 직접 지정 |
| agent | 첫 agent를 만들 때 심링크가 동작하는지 `claude --debug`로 먼저 확인한다 |

버전을 바꾸려면 심링크만 다시 건다.

```bash
ln -sfn ../harness/v002-<날짜>/rules  .claude/rules
ln -sfn ../harness/v002-<날짜>/skills .claude/skills
```

## 언제 v002가 되나

마일스톤마다. 다음 후보는 첫 그래프, 평가 도입, 배포.
오타나 문구 수정은 이 폴더 안에서 그대로 고친다 — git이 이미 추적한다.

설계 전문은 [지식 구조 재설계](../../docs/archive/2026-07-22-repo-knowledge-structure.md).
