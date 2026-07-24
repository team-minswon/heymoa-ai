# harness v002 — 2026-07-23

v001에 **리뷰·설명 단계**를 얹은 하네스. agent와 hook은 아직 비어 있습니다.
새로 얹은 skill 둘(`reviewing-before-commit`·`explaining-with-artifact`)은
**선제적이라 시험 skill로 표시**합니다 — 값을 못 하면 쳐냅니다. 근거와 되돌림 조건은
[ADR](../../docs/decisions/2026-07-23-experimental-review-artifact-skills.md).

## rule — 매 세션 읽힌다

| rule | 무엇 |
|---|---|
| [`docs-layout`](rules/docs-layout.md) | 설계·계획을 어디에 쓰나. superpowers 기본 경로를 덮습니다 |
| [`visualize`](rules/visualize.md) | 문서·응답·리뷰에 mermaid를 먼저 씁니다. `AGENTS.md`의 리뷰 규칙을 나머지로 넓힙니다 |
| [`writing-issues`](rules/writing-issues.md) | 이슈는 설계 문서가 아닙니다. 네 덩어리로 짧게 쓰고 spec을 링크합니다 |
| [`issue-tracking`](rules/issue-tracking.md) | 상태 전이 시점과 댓글을 다는 다섯 순간 |
| [`autonomous-run`](rules/autonomous-run.md) | 사용자가 자리를 비운 구간에서 승인 게이트를 스스로 통과하고 기록합니다 |

`.claude/rules/`는 CLAUDE.md와 같은 우선순위로 **launch 때 전부 로드됩니다.**
그래서 **CLAUDE.md를 안 건드리고도 항상 걸리는 규칙을 하네스가 가질 수 있습니다.**
대신 매번 컨텍스트를 먹으니 짧게 씁니다 — 자세한 절차는 skill로 내립니다.

skill이 아니라 rule에 두는 기준: **skill을 안 열어도 걸려야 하는가.**
경로 규칙이 그렇습니다. `brainstorming`을 직접 부르면 `working-an-issue`를 안 거치기 때문입니다.

## skill — 부를 때 읽힌다

| skill | 언제 | 상태 | 폐기 조건 |
|---|---|---|---|
| [`working-an-issue`](skills/working-an-issue/SKILL.md) | 이슈를 시작할 때 | 안정 | — |
| [`committing`](skills/committing/SKILL.md) | 커밋을 자를 때 | 안정 | — |
| [`creating-issues`](skills/creating-issues/SKILL.md) | 후속·블로커를 발견해 이슈를 만들 때 | 안정 | — |
| [`code-review`](skills/code-review/SKILL.md) | 리뷰할 때 (codex·리뷰 subagent 공용) | 안정 | — |
| [`harness-work`](skills/harness-work/SKILL.md) | 키 없이 바깥 루프를 세션이 돌릴 때 | 안정 | — |
| [`reviewing-before-commit`](skills/reviewing-before-commit/SKILL.md) | 커밋 직전 | **시험** | 3이슈 연속 Critical/High 0건, 또는 codex가 잡은 걸 사전에 못 잡음 |
| [`explaining-with-artifact`](skills/explaining-with-artifact/SKILL.md) | merge 전 (런타임 변경 시) | **시험** | 5 PR 동안 아무도 아티팩트를 참조·언급 안 함 |

`working-an-issue`·`committing`은 **실제로 밟은 지뢰만** 적혀 있습니다.
시험 skill 둘은 아직 안 밟은 지뢰를 선제적으로 다룹니다 — 그래서 시험입니다.
폐기 조건에 걸리면 SKILL.md와 심링크에서 빼면 끝납니다(자체 코드 없음).
상상으로 쓴 규칙은 없는 것보다 나쁘므로, 재검토일(2026-08-23)에 승격하거나 되돌립니다.

## agent — orchestrator가 선발한다

| agent | 언제 부르나 |
|---|---|
| [`planner`](agents/planner.md) | spec·plan이 필요할 때. 편집 도구가 없어 코드를 못 건드립니다 |
| [`implementer`](agents/implementer.md) | plan의 태스크 하나를 구현할 때 |
| [`qa-engineer`](agents/qa-engineer.md) | 테스트가 산출물이거나 실패가 안 풀릴 때 |
| [`reviewer`](agents/reviewer.md) | codex 리뷰 회차를 돌리고 수용·반려를 가를 때 |
| [`langgraph-engineer`](agents/langgraph-engineer.md) | 그래프·상태·checkpointer·SSE를 건드릴 때 |
| [`llmops-engineer`](agents/llmops-engineer.md) | 프롬프트·Langfuse·평가·비용을 건드릴 때 |
| [`issue-writer`](agents/issue-writer.md) | 후속·블로커를 발견한 그 자리에서 |

**선발 규칙 표는 만들지 않습니다** — orchestrator(워커 세션)가 이슈를 읽고 정합니다.
로스터에 없는 직군은 사람 승인 PR로만 늘어납니다. 근거·되돌림 조건은
[전문가 로스터 ADR](../../docs/decisions/2026-07-25-specialist-roster.md).

## hook이 비어 있는 이유

superpowers(프로세스)와 ponytail(과설계 억제)이 지금 필요한 걸 덮습니다.
넣을 후보와 각각의 트리거는 [`docs/roadmap.md`](../../docs/roadmap.md)에 있습니다.

## 어떻게 연결되나

| 종류 | 연결 |
|---|---|
| rule | `.claude/rules` → `harness/v002-2026-07-23/rules` 심링크 |
| skill | `.claude/skills` → `harness/v002-2026-07-23/skills` 심링크 |
| skill (codex) | `.codex/skills` → 같은 폴더 심링크 — 리뷰어도 같은 방법을 읽습니다 |
| agent | `.claude/agents` → `harness/v002-2026-07-23/agents` 심링크 — **동작 확인했습니다** |
| hook | `settings.json`에서 `${CLAUDE_PROJECT_DIR}/harness/v002-2026-07-23/hooks/...` 직접 지정 |
| agent | 첫 agent를 만들 때 심링크가 동작하는지 `claude --debug`로 먼저 확인합니다 |

버전을 바꾸려면 심링크만 다시 겁니다.

```bash
ln -sfn ../harness/v002-2026-07-23/rules  .claude/rules
ln -sfn ../harness/v002-2026-07-23/skills .claude/skills
ln -sfn ../harness/v002-2026-07-23/agents .claude/agents
ln -sfn ../harness/v002-2026-07-23/skills .codex/skills
```

## 언제 v003이 되나

마일스톤마다. 다음 후보는 첫 그래프, 평가 도입, 배포.
오타나 문구 수정은 이 폴더 안에서 그대로 고칩니다 — git이 이미 추적합니다.

설계 전문은 [지식 구조 재설계](../../docs/archive/2026-07-22-repo-knowledge-structure.md).
