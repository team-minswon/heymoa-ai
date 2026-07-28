# harness v003 (2026-07-25)

이슈 하나를 받아 PR까지 끝내는 데 필요한 것만 남긴 하네스입니다.
skill 8개, rule 6개, agent 8개, hook 1개입니다.

v002를 스냅샷으로 잇고, 하네스 자기수정 직군 하나와 skill 셋을 더했습니다. 신규는
`harness-workflow-engineer` agent와 completion-gate·decomposing-issues·diagnosing-bugs
skill입니다.

hook은 v002 그대로입니다. rule은 둘이 한 줄씩 바뀌었습니다 — `autonomous-run`과
`issue-tracking`의 codex 리뷰 명령이 `--base dev`에서 프롬프트를 넘기는 형태로 바뀌었습니다.
`--base`는 프롬프트와 같이 못 쓰는데 문서 네 곳이 그렇게 적고 있었고, 그 자리를 함께
정정했습니다(리뷰 회차 6).

시험으로 얹었던 skill 둘은 별도 skill로 남기지 않았습니다. `reviewing-before-commit`은
아무도 안 열어서 폐기했고, `explaining-with-artifact`는 폐기했다가 뒤집어
`working-an-issue` 5단계와 워커 프롬프트, `harness-work` 뒤 단계로 옮겼습니다. 근거는
[ADR](../../docs/decisions/2026-07-23-experimental-review-artifact-skills.md)에 적었습니다.

아티팩트는 이슈마다 한 장씩 남깁니다. 원본은 `docs/issues/APP-<번호>-<slug>/artifact.html`로
레포에 커밋하고, publish한 URL은 편의입니다. URL은 만료되지만 레포는 남습니다.

## 매 세션 읽히는 rule

| rule | 무엇 |
|---|---|
| [`docs-layout`](rules/docs-layout.md) | 설계와 계획을 어디에 쓰나. superpowers 기본 경로를 덮습니다 |
| [`visualize`](rules/visualize.md) | 문서·응답·리뷰에 mermaid를 먼저 씁니다. `AGENTS.md`의 리뷰 규칙을 나머지로 넓힙니다 |
| [`writing-issues`](rules/writing-issues.md) | 이슈는 설계 문서가 아닙니다. 네 덩어리로 짧게 쓰고 spec을 링크합니다 |
| [`issue-tracking`](rules/issue-tracking.md) | 상태 전이 시점과 댓글을 다는 다섯 순간 |
| [`autonomous-run`](rules/autonomous-run.md) | 사용자가 자리를 비운 구간에서 승인 게이트를 스스로 통과하고 기록합니다 |
| [`writing-code`](rules/writing-code.md) | Clean Architecture·SOLID·Clean Code 원전과 이 레포의 배치·쪼개는 기준 |

`.claude/rules/`는 CLAUDE.md와 같은 우선순위로 launch 때 전부 로드됩니다. 그래서 CLAUDE.md를
안 건드리고도 항상 걸리는 규칙을 하네스가 가질 수 있습니다. 대신 매번 컨텍스트를 먹으니
짧게 쓰고, 자세한 절차는 skill로 내립니다.

skill이 아니라 rule에 두는 기준은 skill을 안 열어도 걸려야 하는가입니다. 경로 규칙이
그렇습니다. `brainstorming`을 직접 부르면 `working-an-issue`를 안 거치기 때문입니다.

## 부를 때 읽히는 skill

| skill | 언제 | 상태 | 폐기 조건 |
|---|---|---|---|
| [`working-an-issue`](skills/working-an-issue/SKILL.md) | 이슈를 시작할 때 | 안정 | 없음 |
| [`committing`](skills/committing/SKILL.md) | 커밋을 자를 때 | 안정 | 없음 |
| [`creating-issues`](skills/creating-issues/SKILL.md) | 후속이나 블로커를 발견해 이슈를 만들 때 | 안정 | 없음 |
| [`code-review`](skills/code-review/SKILL.md) | 리뷰할 때 (codex와 리뷰 subagent가 같이 씁니다) | 안정 | 없음 |
| [`harness-work`](skills/harness-work/SKILL.md) | 키 없이 바깥 루프를 세션이 돌릴 때 | 안정 | 없음 |
| [`completion-gate`](skills/completion-gate/SKILL.md) | 이슈를 done으로 옮기기 전, 성공 기준을 명령으로 판정할 때 | 신규 | 성공 기준 판정을 드라이버 코드로 승격하면 |
| [`decomposing-issues`](skills/decomposing-issues/SKILL.md) | 이슈가 PR 하나로 안 끝나 blocking 순서로 쪼갤 때 | 신규 | 분해 판단이 반복 패턴으로 굳어 코드가 대신하면 |
| [`diagnosing-bugs`](skills/diagnosing-bugs/SKILL.md) | 버그·테스트 실패를 재현부터 고정 절차로 잡을 때 | 신규 | systematic-debugging이 이 레포와 크게 어긋나 같은 이름으로 덮으면 |

여기 있는 skill은 실제로 밟은 지뢰만 담습니다. 겪어보지도 않고 쓴 규칙은 없는 것보다
나쁩니다. 시험으로 얹었던 skill 둘을 그 이유로 뺐습니다. 신규 셋은 이 이슈에서 리뷰를
통과했고, 첫 실사용이 끝나면 상태를 '안정'으로 올립니다.

> ⚠️ "안정"은 리뷰를 통과했다는 뜻이고, 실제로 돌려봤다는 뜻이 아닙니다.
> `harness-work`와 바깥 루프는 아직 한 번도 실제 이슈로 돌려본 적이 없습니다
> (`.cache/harness-loop/`에 실행 기록이 없습니다). 원장의 지적은 전부 하네스 코드를
> 리뷰해서 나온 것입니다. 첫 실행이 끝나면 이 문단을 지웁니다.

## orchestrator가 고르는 agent

반드시 맡겨야 하는 직군은 reviewer 하나입니다. 나머지는 워커 세션이 이슈를 읽고 고릅니다.

| 구분 | agent | 언제 부르나 | 어떻게 검증하나 |
|---|---|---|---|
| 반드시 | [`reviewer`](agents/reviewer.md) | 모든 PR. codex를 돌리고 무엇을 고칠지 가립니다 | PR에 회차 코멘트가 있는지 봅니다. 없으면 결함입니다 |
| 선발 | [`planner`](agents/planner.md) | spec이나 plan이 필요할 때 | 아래 공통 |
| 선발 | [`implementer`](agents/implementer.md) | plan의 태스크 하나를 구현할 때 | 아래 공통 |
| 선발 | [`qa-engineer`](agents/qa-engineer.md) | 테스트가 산출물이거나 실패가 안 풀릴 때 | 아래 공통 |
| 선발 | [`langgraph-engineer`](agents/langgraph-engineer.md) | 그래프·상태·checkpointer·SSE를 건드릴 때 | 아래 공통 |
| 선발 | [`llmops-engineer`](agents/llmops-engineer.md) | 프롬프트·Langfuse·평가·비용을 건드릴 때 | 아래 공통 |
| 선발 | [`issue-writer`](agents/issue-writer.md) | 후속이나 블로커를 발견한 그 자리에서 | 아래 공통 |
| 선발 | [`harness-workflow-engineer`](agents/harness-workflow-engineer.md) | 하네스(rules·skills·agents·hooks·드라이버)를 고칠 때 | PR 본문에 직군 기록 + 사람 병합 게이트 |

검증하는 방법이 다릅니다. reviewer는 불렀는지를 봅니다. 구현한 쪽이 리뷰하면 자기 채점이
되니까요. 빠지면 결함입니다.

나머지 직군은 안 불렀다고 결함이 아닙니다. 누구를 왜 썼는지 PR 본문에 한 줄이 없으면
결함입니다. 잘 골랐는지는 그 기록으로만 알 수 있습니다.

harness-workflow-engineer는 자기 하네스 PR을 스스로 병합하지 않습니다. `land.py`의
`pr_touches_harness`가 무인 병합에서 제외하고, 편집 시점의 hook이 워커 편집을 막습니다.
reviewer가 자기 채점을 못 하는 것과 같은 이유입니다.

어느 경로면 어느 직군이라는 표는 만들지 않습니다. 그렇게 미리 정하면 겪어보지도 않고 쓴
규칙이 됩니다. 로스터에 없는 직군은 사람이 승인한 PR로만 늘어납니다. 왜 이렇게 정했고
언제 되돌리는지는 [전문가 로스터 ADR](../../docs/decisions/2026-07-25-specialist-roster.md)에
있습니다.

## 말 대신 막는 hook

| hook | 언제 | 무엇을 |
|---|---|---|
| [`block-harness-edits`](hooks/block-harness-edits.sh) | `PreToolUse(Write\|Edit)` | 무인 워커가 `harness/`·`.claude/`·`.codex/`·`CLAUDE.md`·`AGENTS.md`를 고치려 하면 막습니다 |

이 hook은 `Write`·`Edit`만 봅니다. **Bash로 파일을 쓰면 지나갑니다.** 그래도 하네스가 무인으로 병합되지는 않습니다 — `land`의 사람 게이트는 도구가 아니라 **PR의 파일 경로**로 판정하기 때문입니다(`scripts/harness_loop/land.py`의 `_HARNESS_PREFIXES`). hook은 워커가 실수로 손대는 것을 앞에서 줄이는 장치이고, 실제 차단은 병합 게이트가 합니다. 두 겹 중 뒤엣것이 우회 불가능한 쪽입니다.

이 hook은 v002에서 그대로 복사했습니다. 신규 작성이 아닙니다. 워커만 막습니다. 지금 있는
곳이 워커 worktree(`harness-loop/<이슈>-try-NN`)인지로 가릅니다. 사람이나 orchestrator는
메인 워크트리에서 일하니 안 걸립니다. 이 hook 자신을 고치는 PR도 막히지 않습니다.

원래는 프롬프트로 금지했는데 리뷰가 같은 것을 두 번 지적했습니다. "도구를 열어둔 채 못
한다고 주장한다"는 지적이었습니다. 말로 하는 것은 강제가 아닙니다.

나머지 hook 후보와 트리거는 [`docs/roadmap.md`](../../docs/roadmap.md)에 있습니다.

## 심링크 연결

| 종류 | 연결 |
|---|---|
| rule | `.claude/rules` → `harness/v003-2026-07-25/rules` 심링크 |
| skill | `.claude/skills` → `harness/v003-2026-07-25/skills` 심링크 |
| skill (codex) | `.codex/skills` → 같은 폴더 심링크. 리뷰어도 같은 문서를 읽습니다 |
| agent | `.claude/agents` → `harness/v003-2026-07-25/agents` 심링크. 동작 확인했습니다 |
| hook | `settings.json`에서 `${CLAUDE_PROJECT_DIR}/harness/v003-2026-07-25/hooks/...` 직접 지정 |

버전을 바꾸려면 심링크만 다시 겁니다.

```bash
ln -sfn ../harness/v003-2026-07-25/rules  .claude/rules
ln -sfn ../harness/v003-2026-07-25/skills .claude/skills
ln -sfn ../harness/v003-2026-07-25/agents .claude/agents
ln -sfn ../harness/v003-2026-07-25/skills .codex/skills
```

## 다음 버전으로 올리는 시점

마일스톤마다 올립니다. 다음 후보는 첫 그래프, 평가 도입, 배포입니다. 오타나 문구 수정은 이
폴더 안에서 그대로 고칩니다. git이 이미 추적합니다.

설계 전문은 [지식 구조 재설계](../../docs/archive/2026-07-22-repo-knowledge-structure.md)에
있습니다.
