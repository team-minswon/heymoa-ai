# harness v005 (2026-08-19) — 구현 단계만 담당합니다

v004 는 러너였습니다. 셸 2,700 줄이 설계·계획·구현·테스트·리뷰의 순서를 강제했습니다.
v005 는 러너가 없습니다. **앞의 절반을 [heymoa-harness 플러그인](https://github.com/team-minswon/heymoa-harness)
이 이미 갖고 있어서**, 중복된 기능을 제거하니 남은 흐름이 하나뿐이었습니다.

플로우가 하나면 화면 선언·중첩 소유권·게이트·워크트리 자동 생성을 유지할 실익이 없습니다.
워크트리 자체는 그대로 씁니다 — 러너가 자동으로 만들지 않고 `implementing-an-issue`의 지침에 따라 만듭니다.

```mermaid
flowchart LR
    subgraph P["heymoa-harness 플러그인"]
        A["/moa:decide"] --> B["/moa:prd"] --> C["/moa:project"]
        C --> D["/moa:issue"] --> E["/moa:spec"] --> F["/moa:plan"]
    end
    F -->|"`plan.md`"| G
    subgraph H["여기 (v005)"]
        G["/implement APP-n"] --> I[implementer] --> J[tester]
        J --> K[검사 넷] --> PR["PR"] --> L["교차 피어 리뷰"] --> M["landing-a-pr"]
    end
```

## 어디에 무엇이 있나

```
harness/current -> v005-2026-08-19     codex(`.agents/skills/`)가 따르는 링크
.claude/{rules,agents,skills}/*        v005-2026-08-19 를 직접 가리킨다. 판을 바꾸면 이것도 같이 바꾼다

agents/<직군>/AGENT.md    Claude Code 서브에이전트 정의. `.claude/agents/` 가 심링크로 건다
skills/<이름>/SKILL.md    절차와 형식
rules/<이름>.md           매 세션 읽히는 것
hooks/                    직군이 하네스를 못 고치게 막는 훅 하나
scripts/                  rules 사전 검사와 Codex 스킬 연결 검사
```

**러너는 없습니다.** `bin/`·`lib/`·`board/`가 v005에 없습니다. 검사 넷은 명령
한 줄이고, 캐시는 러너가 직군마다 검사를 세 번 돌려서 있던 것이라 이유가 사라졌습니다.

## 돌리는 법

Codex도 같은 스킬을 사용합니다. `.agents/skills/`의 Git 관리 상대 링크가
`harness/current/skills/`를 가리키며, 규칙·tester 호출은
[`AGENTS.md`](../../AGENTS.md)와 [Codex 연결 안내](../../.agents/README.md)가 잇습니다.
Claude 전용 훅은 Codex에 이식된 것이 아닙니다. 연결을 바꾸면
`python3 harness/current/scripts/check-codex-harness.py`로 모델 호출 없이 발견 여부를 검사합니다.

```bash
/implement APP-<번호>     설계가 선 이슈를 코드로. plan.md 가 없으면 멈춥니다

uv run ruff check . && uv run ruff format --check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

## 직군 둘

직군 하나마다 `AGENT.md` 하나를 둡니다. `run.sh` 가 없는 것은 `Agent` 도구가 직접 부르기
때문입니다.

| 직군 | 어디서 부르나 | 무엇을 내나 |
|---|---|---|
| `implementer` | **`implementing-an-issue` 에서는 안 부릅니다.** 단계가 아니라 이슈 하나가 통째로 프롬프트일 때만 | 코드 · 문서 · 커밋 |
| `tester` | `implementing-an-issue` 의 tester 단계 | 경계와 실패를 덮는 테스트 |

구현은 세션이 직접 씁니다. 단계마다 사람이 diff 를 읽기로 하면서 subagent를 호출할 실익이
줄었습니다 — 이유는 [`implementing-an-issue/references/rules.md`](skills/implementing-an-issue/references/rules.md)
에 설명되어 있습니다.

피어 리뷰는 반대 제공자의 CLI가 맡습니다. Claude 작성은 Codex, Codex 작성은 Claude가
읽습니다. 실행과 실패 판정은 [교차 리뷰 실행](skills/code-review/peer-review.md)에 있습니다.

## 계측은 플러그인에서 담당합니다

v004 의 `hooks/record.sh` 와 플러그인의 `scripts/transition.sh` 가 둘 다 돌았습니다.
원장이 두 벌이면 반드시 어긋나므로 플러그인 쪽 하나로 접었습니다.

```text
~/.heymoa/workflow/measurements.tsv     상태 구간마다 한 줄 (시간 · 토큰)
```

`/moa:metrics` 로 봅니다. **직군별 토큰 귀속은 잃었습니다** — state 구간 단위로만 남습니다.
그것이 다시 필요해지면 `SubagentStop` 훅을 하나 다는 자리가 되돌리는 지점입니다.

## v004 에서 지운 것

| 무엇 | 왜 |
|---|---|
| `bin/`·`lib/`·`board/` 2,700 줄 | 흐름이 하나뿐이라 러너를 유지할 실익이 없습니다 |
| `workflows/` 넷 | `ideate`·`diagnose` 는 구현이 아니고, `work-an-issue` 는 skill 이 됐습니다 |
| `planner`·`scout`·`analyst`·`approver` | 앞 셋은 `/moa:*` 가, `approver` 는 무인 게이트가 사라져서 |
| `skills/writing-a-spec`·`creating-issues`·`decomposing-issues` | `/moa:spec`·`/moa:writing-an-issue`·`/moa:split` |
| `skills/tuning-the-harness` | 러너의 손잡이를 재던 skill 입니다. 잴 러너가 없습니다 |
| `rules/writing-workflows`·`issue-tracking`·`writing-issues`·`autonomous-run` | 앞 셋은 플러그인 rule 과 겹치고, 무인 실행은 없앴습니다 |
| 원장 셋 (`findings-ledger`·`gates-ledger`·`metrics.tsv`) | 러너가 쓰던 것입니다. 히스토리는 git 에 남습니다 |

무인 실행(`work-an-issue-auto`)이 사라졌습니다. 게이트가 사실상 하나뿐이라 사람이 앉는
편이 낫다고 판단했습니다.

## 되돌리는 조건

`harness/current` 를 `v004-2026-08-01` 로 돌리고 `.claude/` 심링크와 `settings.json` 의
훅 등록을 되살리면 끝입니다. v004 는 손대지 않았습니다.

되돌릴 만한 신호는 [ADR](../../docs/decisions/2026-08-19-harness-v005-implementation-only.md)에
적혀 있습니다.
