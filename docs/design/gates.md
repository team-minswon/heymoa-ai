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

    D -.->|"우회: --no-verify"| E
    G -.->|"우회: 안 부르고 병합"| H
```

점선이 우회로다. **GitHub CI를 지운 뒤로 우회 불가능한 자리가 없다.**

실제로 막는 것은 둘이다. 직군이 하네스를 고치는 것은 hook이 막고, 그 밖의 것은
사람이 병합할 때 본다. **손으로 커밋해서 바로 미는 경로는 아무도 안 본다.**
그것이 지금의 값이다.

## 층별 목록

### ① 편집할 때 — Claude Code hook

`.claude/settings.json`에 걸린다. 세션 안에서만 돈다.

| hook | 무엇 | 막나 |
|---|---|---|
| `PreToolUse(Write\|Edit\|Bash)` → `block-harness-edits.sh` | 직군이 **Write·Edit로** `harness/`·`.claude/`·`.codex/`·`.agents/`·`CLAUDE.md`·`AGENTS.md`를 고치는 것, `addopts`의 `not eval`을 걷어내는 pytest | **막는다** (exit 2) |

`agent_type`이 있는 세션만 걸린다. 사람이 대화하는 세션은 안 걸리고, 그래서 이 hook
자신도 고칠 수 있다.

**Bash로 쓰는 것은 안 본다.** 한동안 명령 문자열로 판정했는데 v005 리뷰 아홉 회차 중
다섯이 여기서 새는 길을 찾았고(`git restore` · `python write_text` · `cat > … <<EOF` ·
`-o addopts=` · `find -delete`), 그러면서 `git commit -m "… harness/v005 …"`처럼 **경로를
말만 하는 명령**을 오차단했다. 쓰는 방법은 셀 수 없어서 셀 수 있는 척하면 새는 쪽과 막는
쪽이 같이 늘어난다. 그래서 도구가 파일을 말해 주는 자리(Write·Edit)만 본다.

**`permissions.deny`로는 대신 못 한다.** deny는 어느 스코프에서든 이겨서 사람도 같이
막힌다. 사람과 직군을 가르는 것이 이 hook의 존재 이유다.

### ② 커밋할 때 — git hook

`core.hooksPath=.githooks`.

| hook | 무엇 | 막나 |
|---|---|---|
| `pre-commit` | 브랜치명이 `<type>/app-<번호>/<slug>` 규약인가 | 막는다 |
| `commit-msg` | 커밋 제목이 규약인가 | 막는다 |

`main`·`dev`·`<이름>/dev`·`<이름>/main`과 detached HEAD는 건너뛴다.
**`--no-verify`로 우회된다.** CI를 지운 뒤로 이것을 강제하는 자리가 없다.

### ③ PR 전 — 검사 넷

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy \
  && uv run lint-imports --cache-dir .cache/import-linter && uv run pytest
```

**`implementing-an-issue` skill이 이 순서를 갖는다.** 산문이라 강제가 없다.
v005에서 러너를 버리면서 이것을 자동으로 돌리던 자리가 없어졌다.

GitHub CI는 2026-08-03에 지웠다. Actions 과금이 이유다. 되돌리려면
`.github/workflows/ci.yml`을 git 이력에서 되살리면 된다.

### ④ 레이어 — import-linter (`pyproject.toml`)

계약 일곱. 이름이 곧 규칙이다.

- heymoa의 의존은 안쪽으로만
- 웹 표면은 조립을 모른다
- 그래프 → 도구 → 외부 호출 한 방향
- 외부 호출 계층에 프레임워크 금지
- 계측 계층에 그래프 프레임워크 금지
- heymoa의 안쪽 레이어에 프레임워크 금지
- domain은 표준 라이브러리만

**기계가 강제하는 유일한 설계 규칙이다.**

### ⑤ 병합할 때 — 사람과 리뷰

| 무엇 | 어디 |
|---|---|
| 교차 피어 리뷰 | [리뷰 프로토콜](../../harness/current/skills/code-review/codex-review-protocol.md). **게이트가 아니다** — 변경이 여러 파일에 걸칠 때만 부르고, 안 부르고 병합해도 된다 |
| 회차 예산 3회 | 같음. **산문이라 강제 없음** |

### ⑥ 배포 — `image.yml` 은 자동, `deploy.yml` 은 사람 (APP-552)

`dev`·`main` push 마다 `image.yml` 이 ARM64 이미지를 ECR 에 올린다. **거기까지가 자동이다.**
나가는 것은 `deploy.yml` 을 사람이 열어 커밋 SHA 를 넣고 눌러야 한다 — 리비전 등록 →
필수 설정 검사(빠지면 키 이름을 찍고 멈춤, APP-525) → 마이그레이션 일회성 태스크 → 서비스 갱신 → 프롬프트 등록. 되돌리기도 같은 칸에 옛 SHA.
heymoa-server 와 같은 모양이다. 게이트는 사람 하나이고, `concurrency` 가 겹침만 막는다.

Actions 가 과금으로 안 뜰 때는 `deploy/README.md` 의 명령을 손으로 같은 순서로 돌린다.

## 무엇을 걷었나

v005에서 규칙 검사(`tests/unit/rules/`) 여덟을 통째로 지웠다. 하네스와 문서 색인과
커밋 규약을 `pytest`로 강제하던 것들이다.

**셋이 겹쳐서 그렇다.** 코드 테스트가 깨진 건지 규약을 어긴 건지 출력만 봐서는 안
갈렸고, 브랜치·커밋 규약은 git hook과 두 곳에서 막았고, 하네스 검사는 러너와 함께
사라진 구조를 재고 있었다. 크기로 판정하던 검사(`test_code_size.py`·`test_shell_size.py`)는
그보다 먼저 같은 이유로 걷었다 — 쪼갤 이유가 있어서가 아니라 검사를 통과하려고 쪼개게 된다.

이제 이것들은 **사람과 교차 피어 리뷰에서 확인한다.** 기준은
[`writing-code`](../../harness/current/rules/writing-code.md)에 있다.

## 빈 곳

| 무엇 | 지금 |
|---|---|
| **배포에 사람 게이트가 없다** | `dev` push → 자동 배포. 되돌리기 비싼데 아무도 안 본다 |
| **손으로 커밋한 것을 아무도 안 본다** | CI를 지운 뒤 생겼다 |
| **계획 없이 구현이 시작된다** | `plan.md`를 요구하는 것이 산문뿐. APP-263이 그렇게 나왔다 |
| **순서를 건너뛰어도 안 걸린다** | v005에서 생겼다. 러너가 강제하던 것이 skill의 지시가 됐다 |
| **리뷰를 언제 부를지가 사람 판단이다** | "변경이 크면"이 기준이라 셀 수 없다. 회차 예산 3회도 산문이다 |
| **테스트가 진짜인지 아무도 안 본다** | `assert True`도 검사 넷을 통과한다 |
| **문서가 낡아도 안 걸린다** | v005에서 생겼다. 색인·아키텍처 표를 대조하던 검사를 지웠다 |
| **직군이 Bash로 하네스를 고치는 것을 아무도 안 막는다** | Write·Edit만 막는다. `harness/`를 건드린 PR을 사람이 봐야 한다 |
| **읽기만 하는 직군의 비용 상한이 없다** | v004의 `HARNESS_READONLY`가 v005에 없다. 지금은 `implementer`·`tester` 둘 다 검사 넷을 돌려야 해서 안 물리지만, 읽기 전용 직군이 다시 생기면 `pytest --cov` 한 판을 매 턴 돌려도 아무도 안 막는다 |

## 이 문서를 고치는 때

막는 지점을 더하거나 뺄 때 여기 한 줄을 같이 고친다. 안 고치면 이 문서가 낡고,
낡은 목록은 없는 목록보다 나쁘다 — 있으면 믿고 그 밖을 안 본다.
