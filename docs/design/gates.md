# 무엇이 무엇을 막나

이 레포에서 "안 된다"고 말하는 자리를 전부 모았다. 흩어져 있으면 같은 것을 두 곳에서
막거나, 막는다고 믿는데 안 막히는 일이 생긴다. 둘 다 실제로 있었다.

## 한 장으로

```mermaid
flowchart LR
    A["편집"] --> B["Claude hook"]
    B --> C["커밋"]
    C --> D["git hook"]
    D --> E["푸시 · PR"]
    E --> G["리뷰"]
    G --> H["병합"]
    H --> I["CD"]

    B -.->|"우회: Bash로 쓰기"| C
    D -.->|"우회: --no-verify"| E

    W["워크플로 판정<br/>`build` 마지막 단계"] --> C
```

점선이 우회로다. **GitHub CI를 지운 뒤로 우회 불가능한 자리가 없다.**

실제로 막는 것은 이제 둘이다. 하네스를 거친 작업은 `build` 의 마지막 단계가 검사 넷을
돌리고, 그 밖의 것은 사람이 병합할 때 본다. **손으로 커밋해서 바로 미는 경로는
아무도 안 본다.** 그것이 지금의 값이다.

## 층별 목록

### ① 편집할 때 — Claude Code hook

`.claude/settings.json`에 걸린다. 세션 안에서만 돈다.

| hook | 무엇 | 막나 |
|---|---|---|
| `PreToolUse(Write\|Edit)` → `block-harness-edits.sh` | 워커 worktree에서 `harness/`·`.claude/`·`.codex/`·`CLAUDE.md`·`AGENTS.md` 편집 | **막는다** (exit 2) |
| `PreToolUse` → `record.sh` | 없음. 기록만 | 안 막는다 |
| `SessionStart`·`SubagentStart`·`SubagentStop`·`Stop`·`SessionEnd` → `record.sh` | 없음. 기록만 | 안 막는다 |

**`Write`·`Edit`만 본다. Bash로 파일을 쓰면 지나간다.** 실제 차단은 병합 게이트가 한다.

### ② 커밋할 때 — git hook

`core.hooksPath=.githooks`.

| hook | 무엇 | 막나 |
|---|---|---|
| `pre-commit` | 브랜치명이 `<type>/app-<번호>/<slug>` 규약인가 | 막는다 |
| `commit-msg` | 커밋 제목이 규약인가 | 막는다 |

`main`·`dev`·`<이름>/dev`·`<이름>/main`과 detached HEAD는 건너뛴다.
**`--no-verify`로 우회된다.** CI를 지운 뒤로 이것을 강제하는 자리가 없다.

### ③ 워크플로가 돌 때 — `build` 의 마지막 단계

| 무엇 | 명령 |
|---|---|
| 린트 | `uv run ruff check .` |
| 포맷 | `uv run ruff format --check .` |
| 타입 | `uv run mypy` (strict) |
| 레이어 의존 | `uv run lint-imports` |
| 테스트 | `uv run pytest` |

**하네스를 거친 작업만 걸린다.** 손으로 커밋하면 안 걸린다.

GitHub CI는 2026-08-03에 지웠다. Actions 과금이 이유다. 되돌리려면
`.github/workflows/ci.yml` 을 git 이력에서 되살리면 된다.

### ④ 테스트 안에서 — 규칙 검사

`uv run pytest`가 돌리므로 `build` 의 검사에 딸려 들어간다.

| 파일 | 무엇을 막나 |
|---|---|
| `tests/unit/rules/test_agents.py` | 직군 파일 둘 누락 · frontmatter 누락 · 이름 불일치 · 부르는 자리 없음 · 낡은 면제 |
| `tests/unit/rules/test_workflows.py` | 없는 단계로 분기 · 없거나 실행 불가인 게이트 판정자 · 없는 곳을 가리키는 `extends` · 아무도 안 주는 `FLOW_*` 요구 |
| `tests/unit/rules/test_conventions.py` | 규약 밖 브랜치명 · 명사형이 아닌 커밋 제목 |
| `tests/unit/rules/test_verify_cache.py` | 빈 캐시를 통과로 읽음 |
| `tests/unit/rules/test_docs_index.py` | 색인에 없는 문서 · 없는 파일을 가리키는 색인 · ADR 표와 frontmatter 불일치 |
| `tests/unit/rules/test_architecture_doc.py` | 문서의 폴더·엔드포인트 표가 실제와 다름 |
| `tests/unit/rules/test_markers.py` | 계층 마커 누락 · **과금되는 계층이 기본 실행에 섞임** |
| `tests/unit/rules/test_assembly_parity.py` | 프로덕션이 엮는 것을 테스트가 안 엮음 · 대역에 이유 없음 |

**크기로 판정하던 검사는 걷었습니다.** 함수·파일·`AGENT.md` 줄 수를 세던 셋
(`test_code_size.py` · `test_shell_size.py` 와 `test_agents.py` 의 분량 검사)이
있었는데, 그러면 쪼갤 이유가 있어서가 아니라 검사를 통과하려고 쪼개게 됩니다.
선을 넘은 것은 사람과 codex 리뷰가 봅니다. 기준은
[`writing-code`](../../harness/current/rules/writing-code.md) 에 있습니다.
| `tests/unit/rules/test_conventions.py` | 브랜치·커밋 규약 스크립트 자체의 회귀 |
| `tests/unit/rules/test_squash_naming.py` | squash 제목·본문 형식 |

### ⑤ 레이어 — import-linter (`pyproject.toml`)

계약 여섯. 이름이 곧 규칙이다.

- heymoa의 의존은 안쪽으로만
- 웹 표면은 조립을 모른다
- 그래프 → 도구 → 외부 호출 한 방향
- 외부 호출 계층에 프레임워크 금지
- 계측 계층에 그래프 프레임워크 금지
- heymoa의 안쪽 레이어에 프레임워크 금지

### ⑥ 병합할 때 — 사람과 리뷰

| 무엇 | 어디 |
|---|---|
| codex 리뷰 | [리뷰 프로토콜](../../harness/current/skills/code-review/codex-review-protocol.md). **게이트가 아니다** — 변경이 여러 파일에 걸칠 때만 부르고, 안 부르고 병합해도 된다 |
| 회차 예산 3회 | 같음. **산문이라 강제 없음** |
| 하네스 편집 PR은 사람이 병합 | 드라이버가 파일 경로로 판정했다. 드라이버를 버리면 이 게이트가 사라진다 |

### ⑦ 배포 — CD (`.github/workflows/cd.yml`)

`dev`에 push되면 자동으로 EC2에 올라간다. **사람 게이트가 없다.**
`concurrency`로 겹치는 것만 막는다.

Actions가 과금으로 안 뜰 때는 사람이 `./deploy/send.sh`를 돌린다. `cd.yml`이 부르는 것과
같은 스크립트다. 그쪽은 게이트가 사람 하나뿐이다.

### ⑧ 워크플로 — wf 게이트 (v004, 아직 실물 없음)

```
# wf:gate human             사람이 판정한다
# wf:gate gates/spec.sh     그 스크립트가 판정한다
```

무인에서 사람을 빼려면 판정자 안에 대체 판정을 적어야 한다. 안 적으면 막힌다.
판정자 스크립트는 아직 하나도 없다.

### ⑨ 직군 산출물 — `checks.sh` (v004)

| 직군 | 무엇을 막나 |
|---|---|
| `surveyor` | 「지금 어떻게 생겼나」 절 없음 · 적은 경로가 실재하지 않음 |
| `challenger` | 반박 0건 · 심각도 없는 반박 |
| (`planner`) | spec 절 누락 · 그림 부족 · 태스크에 검증 없음 · **안 다룬 반박** |

## 과한 곳

| 무엇 | 왜 과한가 |
|---|---|
| 브랜치·커밋 규약이 **두 곳** | git hook · `test_conventions.py`. CI 잡을 지워서 하나 줄었다 |
| 검사 넷이 **두 곳** | `workflows/checks/stages/` · `build` 의 마지막 단계 |
| 규칙 검사가 `pytest`에 섞임 | 코드 테스트가 깨진 건지 규약을 어긴 건지 출력만 봐서는 안 갈린다 |

## 빈 곳

| 무엇 | 지금 |
|---|---|
| **배포에 사람 게이트가 없다** | `dev` push → 자동 배포. 되돌리기 비싼데 아무도 안 본다 |
| **손으로 커밋한 것을 아무도 안 본다** | CI를 지운 뒤 생겼다. 하네스 밖 경로에 판정이 없다 |
| **계획 없이 구현이 시작된다** | spec·plan을 요구하는 것이 산문뿐. APP-263이 그렇게 나왔다 |
| **리뷰를 언제 부를지가 사람 판단이다** | 게이트에서 뗀 뒤로 "변경이 크면"이 기준이라 셀 수 없다. 회차 상한 3회도 산문이다 |
| **테스트가 진짜인지 아무도 안 본다** | `assert True`도 검사 넷을 통과한다 |
| **주석 문체·계층 어휘** | 셀 수 없어서 기계가 못 잡는다. 원장 최대 클래스가 문서 정합 37건이다 |
| **`ALLOWED_FUNCTIONS`·`ALLOWED_FILES`** | `test_code_size.py`의 예외 목록. 낡은 항목은 이제 검사가 잡지만, 새로 늘어나는 것은 아무도 안 본다 |

## 이 문서를 고치는 때

막는 지점을 더하거나 뺄 때 여기 한 줄을 같이 고친다. 안 고치면 이 문서가 낡고,
낡은 목록은 없는 목록보다 나쁘다 — 있으면 믿고 그 밖을 안 본다.
