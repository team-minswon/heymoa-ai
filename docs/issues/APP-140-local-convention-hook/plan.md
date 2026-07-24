# 규약 검사를 로컬 hook으로 앞당김 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** CI `convention` 잡이 검사하는 브랜치명·커밋 제목 규약을 로컬 git hook으로 앞당기되, 정규식은 CI와 hook이 공용하는 한 스크립트에만 둔다.

**Architecture:** `scripts/check-conventions.sh`(POSIX sh) 하나가 정규식의 유일한 원본이다. CI 두 step과 `.githooks/`의 두 hook이 이 스크립트의 서브커맨드(`branch`/`commits`/`message`)를 부른다. CI 잡은 그대로 강제 게이트로 남고(로컬 hook은 `--no-verify`로 우회 가능), hook은 조기 피드백만 준다.

**Tech Stack:** POSIX sh, git core.hooksPath, pytest(subprocess로 스크립트 호출). 파이썬 도구(pre-commit 등) 도입 없음.

## Global Constraints

- 정규식은 CI(`.github/workflows/ci.yml`)와 **글자 단위로 같아야** 한다. 두 벌로 갈라지지 않게 스크립트가 유일한 원본이고, CI는 인라인 grep을 버리고 스크립트를 부른다.
  - 브랜치: `^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)/app-[0-9]+/[a-z0-9-]+$`
  - 커밋 제목: `^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)(\([a-z0-9-]+\))?: .+`
- 스택 비종속. POSIX sh만 쓴다(`#!/bin/sh`). bash 전용 문법 금지 — CI의 `< <(...)` 프로세스 치환은 bash 전용이라 heredoc으로 이식한다.
- 에러 메시지는 한글, 사람에게 보이는 표면이라 존댓말이 아닌 현행 CI 문체(평어 지시문)를 그대로 옮긴다. `::error::` GitHub 애노테이션 접두는 버린다 — 로컬에선 노이즈고, CI는 실패 step + stderr로 충분하다.
- 브랜치 검사는 detached HEAD·`main`·`dev`에서 skip. 하네스 worktree가 detached로 시작하고 land가 dev에 직접 커밋하기 때문. 근거는 [`decisions.md`](decisions.md).
- 문서 규칙: compact, 평어. 결정 근거는 한 줄.

## 작업 순서

```mermaid
flowchart LR
    T1["Task 1<br/>`check-conventions.sh` + 테스트"] --> T2["Task 2<br/>`.githooks/` 두 hook"]
    T1 --> T3["Task 3<br/>ci.yml 두 step 교체"]
    T2 --> T4["Task 4<br/>활성화 1회 + CLAUDE.md 한 줄"]
```

Task 2·3은 서로 독립이고 둘 다 Task 1(스크립트)에 의존한다. Task 4는 Task 2(hook 파일)에 의존한다.

---

### Task 1: 검사 스크립트와 pytest

**Files:**
- Create: `scripts/check-conventions.sh`
- Test: `tests/unit/test_conventions.py`

**Interfaces:**
- Produces (CLI, Task 2·3이 부른다):
  - `sh scripts/check-conventions.sh branch <이름>` — 브랜치 정규식. 통과 exit 0, 위반 exit 1(+stderr).
  - `sh scripts/check-conventions.sh commits <rev-range>` — 범위 내 각 커밋 제목(`git log --no-merges --format=%s`) 검사. 하나라도 위반이면 exit 1.
  - `sh scripts/check-conventions.sh message <파일>` — 파일 첫 줄을 제목 정규식으로 검사. `Merge `·`fixup!`·`squash!` 접두는 exit 0. 위반 exit 1.
  - 서브커맨드 없음/오타 exit 2.

- [ ] **Step 1: 실패 테스트를 쓴다**

`tests/unit/test_conventions.py` (tests/unit/ 배치 → conftest가 `unit` 마커 자동 부여, 기본 `-m 'not eval'`에서 돈다):

```python
"""규약 검사 스크립트가 좋은/나쁜 브랜치명·커밋 제목을 가른다. CI와 git hook이 이 스크립트를 공용한다."""

import subprocess
from pathlib import Path

SCRIPT = str(Path(__file__).resolve().parents[2] / "scripts" / "check-conventions.sh")


def _run(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["sh", SCRIPT, *args],
        capture_output=True,
        text=True,
        input=stdin,
    )


def test_좋은_브랜치명은_통과한다() -> None:
    for name in ("feat/app-69/fastapi-scaffold", "ci/app-140/local-convention-hook"):
        assert _run("branch", name).returncode == 0, name


def test_나쁜_브랜치명은_막는다() -> None:
    for name in (
        "feature/app-1/x",  # type 오타
        "feat/1/x",  # app- 접두 없음
        "feat/app-1/UpperCase",  # 대문자
        "feat/app-x/y",  # 번호가 숫자 아님
        "main",
    ):
        assert _run("branch", name).returncode == 1, name


def test_좋은_커밋_제목은_통과한다(tmp_path: Path) -> None:
    for subject in ("feat: fastapi 스캐폴드", "fix(chat): SSE 종료 이벤트", "revert: 되돌림"):
        f = tmp_path / "msg"
        f.write_text(subject + "\n")
        assert _run("message", str(f)).returncode == 0, subject


def test_나쁜_커밋_제목은_막는다(tmp_path: Path) -> None:
    for subject in ("제목만 있음", "feat 콜론 없음", "Feat: 대문자 type"):
        f = tmp_path / "msg"
        f.write_text(subject + "\n")
        assert _run("message", str(f)).returncode == 1, subject


def test_merge와_fixup_squash_접두는_통과한다(tmp_path: Path) -> None:
    for subject in ("Merge branch 'dev'", "fixup! feat: 스캐폴드", "squash! fix: 버그"):
        f = tmp_path / "msg"
        f.write_text(subject + "\n")
        assert _run("message", str(f)).returncode == 0, subject


def test_commits는_범위의_나쁜_제목을_잡는다(tmp_path: Path) -> None:
    """commits는 message와 같은 제목 정규식을 쓰지만 git log 순회(heredoc, 빈 줄 skip)를 따로 검증한다."""
    repo = tmp_path / "r"
    repo.mkdir()

    def git(*a: str) -> None:
        subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
            ["git", "-C", str(repo), *a], check=True, capture_output=True
        )

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    git("commit", "--allow-empty", "-q", "-m", "feat: 첫 커밋")
    assert _run("commits", "HEAD~1..HEAD").returncode == 0  # cwd 아님: repo에서 실행해야
    # 나쁜 커밋을 얹고 repo 안에서 범위를 검사
    git("commit", "--allow-empty", "-q", "-m", "제목만 있음")
    got = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["sh", SCRIPT, "commits", "HEAD~1..HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert got.returncode == 1
    assert "제목만 있음" in got.stderr
```

주의: `commits`는 현재 디렉토리의 git 저장소를 본다. 첫 assert는 이 리포에서 도는데 `HEAD~1..HEAD`가 이 리포의 마지막 커밋을 검사하므로 규약을 지킨 커밋이어야 통과한다 — 불안정하다. **Step 1에서 그 첫 assert 줄은 지우고**, `commits` 검증은 마지막 블록(별도 tmp repo에서 `cwd=repo`로 실행)만 남긴다. 아래 최종본이 그렇게 정리된 형태다:

```python
def test_commits는_범위의_나쁜_제목을_잡는다(tmp_path: Path) -> None:
    """commits는 message와 같은 제목 정규식을 쓰지만 git log 순회(heredoc, 빈 줄 skip)를 따로 검증한다."""
    repo = tmp_path / "r"
    repo.mkdir()

    def git(*a: str) -> None:
        subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
            ["git", "-C", str(repo), *a], check=True, capture_output=True
        )

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    git("commit", "--allow-empty", "-q", "-m", "feat: 첫 커밋")
    git("commit", "--allow-empty", "-q", "-m", "제목만 있음")
    got = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["sh", SCRIPT, "commits", "HEAD~1..HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert got.returncode == 1
    assert "제목만 있음" in got.stderr
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_conventions.py -q`
Expected: FAIL — 스크립트가 없어 모든 케이스가 exit 127 등으로 어긋난다.

- [ ] **Step 3: 스크립트를 쓴다**

`scripts/check-conventions.sh`:

```sh
#!/bin/sh
# 브랜치명·커밋 제목이 조직 표준(docs pm/github/README.md)에 맞는지 검사한다.
# CI convention 잡과 로컬 git hook이 같은 이 스크립트를 부른다. 정규식은 여기 한 곳에만 산다.
set -eu

TITLE_RE='^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)(\([a-z0-9-]+\))?: .+'
BRANCH_RE='^(build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test)/app-[0-9]+/[a-z0-9-]+$'

check_title() {
    # $1: 검사할 제목. 통과 0, 위반 1(+stderr).
    if printf '%s' "$1" | grep -qE "$TITLE_RE"; then
        return 0
    fi
    echo "커밋 제목 형식 위반: $1" >&2
    return 1
}

case "${1:-}" in
    branch)
        name=${2:-}
        if printf '%s' "$name" | grep -qE "$BRANCH_RE"; then
            exit 0
        fi
        echo "브랜치명이 규칙에 안 맞는다: $name" >&2
        echo "형식은 <type>/app-<번호>/<영문-slug>. 예) feat/app-69/fastapi-scaffold" >&2
        echo "app- 접두가 없으면 Linear가 PR을 못 잡는다." >&2
        exit 1
        ;;
    commits)
        # heredoc으로 while을 현재 셸에서 돌린다 — CI의 `< <(...)`(bash 전용)를 POSIX로 이식.
        # 파이프였다면 서브셸이라 fail·exit이 새어나가지 않는다.
        fail=0
        while IFS= read -r subject; do
            [ -z "$subject" ] && continue
            check_title "$subject" || fail=1
        done <<EOF
$(git log --no-merges --format='%s' "${2:-}")
EOF
        exit "$fail"
        ;;
    message)
        subject=$(sed -n '1p' "${2:?메시지 파일 경로가 필요하다}")
        case "$subject" in
            "Merge "* | "fixup!"* | "squash!"*) exit 0 ;;
        esac
        check_title "$subject" || {
            echo "형식은 <type>(scope 선택): 제목. 예) feat: fastapi 스캐폴드" >&2
            exit 1
        }
        exit 0
        ;;
    *)
        echo "usage: check-conventions.sh {branch <이름>|commits <rev-range>|message <파일>}" >&2
        exit 2
        ;;
esac
```

- [ ] **Step 4: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_conventions.py -q`
Expected: PASS (6개 케이스). 이어서 `uv run ruff check tests/unit/test_conventions.py` (S603 noqa로 통과), `uv run mypy tests/unit/test_conventions.py` (strict 통과).

- [ ] **Step 5: 커밋**

```bash
chmod +x scripts/check-conventions.sh
git add scripts/check-conventions.sh tests/unit/test_conventions.py
git commit -m "ci: 브랜치·커밋 규약 검사 스크립트와 테스트 추가"
```

---

### Task 2: git hook 두 개

**Files:**
- Create: `.githooks/pre-commit`
- Create: `.githooks/commit-msg`

**Interfaces:**
- Consumes: Task 1의 `scripts/check-conventions.sh` (`branch`, `message` 서브커맨드). 경로는 `git rev-parse --show-toplevel`으로 worktree 루트에서 찾는다.

- [ ] **Step 1: `.githooks/pre-commit`을 쓴다**

```sh
#!/bin/sh
# 커밋 전에 현재 브랜치명이 규약에 맞는지 본다. --no-verify로 우회 가능(강제는 CI 몫).
# detached HEAD(하네스 worktree)·main·dev는 검사하지 않는다.
branch=$(git symbolic-ref --quiet --short HEAD) || exit 0
case "$branch" in
    main | dev) exit 0 ;;
esac
exec sh "$(git rev-parse --show-toplevel)/scripts/check-conventions.sh" branch "$branch"
```

`git symbolic-ref --quiet --short HEAD`는 detached HEAD에서 비-0을 반환한다. `|| exit 0`이 그때 skip한다.

- [ ] **Step 2: `.githooks/commit-msg`를 쓴다**

```sh
#!/bin/sh
# 커밋 메시지 첫 줄이 제목 규약에 맞는지 본다. $1은 git이 넘기는 메시지 파일 경로.
exec sh "$(git rev-parse --show-toplevel)/scripts/check-conventions.sh" message "$1"
```

- [ ] **Step 3: 실행 비트를 주고 동작을 확인한다**

Run:
```bash
chmod +x .githooks/pre-commit .githooks/commit-msg
printf '제목만 있음\n' > /tmp/badmsg && sh .githooks/commit-msg /tmp/badmsg; echo "bad rc=$?"
printf 'feat: 좋은 제목\n' > /tmp/okmsg && sh .githooks/commit-msg /tmp/okmsg; echo "ok rc=$?"
sh .githooks/pre-commit; echo "branch rc=$?"
```
Expected: `bad rc=1`(+stderr 위반 메시지), `ok rc=0`, 현재 브랜치 `ci/app-140/...`는 규약을 지키므로 `branch rc=0`.

- [ ] **Step 4: 커밋**

```bash
git add .githooks/pre-commit .githooks/commit-msg
git commit -m "ci: 브랜치·커밋 규약 검사 git hook 추가"
```

---

### Task 3: ci.yml 두 step을 스크립트 호출로 교체

**Files:**
- Modify: `.github/workflows/ci.yml:28-51` (convention 잡의 Branch name·Commit messages step)

**Interfaces:**
- Consumes: Task 1의 스크립트 `branch`·`commits` 서브커맨드.

- [ ] **Step 1: Branch name step(28-37줄)의 인라인 grep을 교체**

`run: |` 블록 전체를 한 줄로:

```yaml
      - name: Branch name
        env:
          BRANCH: ${{ github.head_ref }}
        run: sh scripts/check-conventions.sh branch "$BRANCH"
```

- [ ] **Step 2: Commit messages step(39-51줄)의 인라인 grep을 교체**

```yaml
      - name: Commit messages
        env:
          BASE: ${{ github.base_ref }}
        run: sh scripts/check-conventions.sh commits "origin/$BASE..HEAD"
```

- [ ] **Step 3: 인라인 정규식이 남지 않았는지 확인한다**

Run: `grep -c 'check-conventions.sh' .github/workflows/ci.yml` → `2`.
Run: `grep -c 'grep -qE' .github/workflows/ci.yml` → `0` (convention 잡에서 인라인 grep이 사라졌다).
YAML 문법: `uv run python -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml'))"` → 예외 없음.
실제 게이트 검증은 이 PR의 CI convention 잡이 통과하는 것으로 확인한다(로컬에서 워크플로 전체를 돌리지 않는다).

- [ ] **Step 4: 커밋**

```bash
git add .github/workflows/ci.yml
git commit -m "ci: convention 잡을 공용 검사 스크립트 호출로 교체"
```

---

### Task 4: hook 활성화와 문서 한 줄

**Files:**
- Modify: `CLAUDE.md` (명령어 블록)

**Interfaces:**
- Consumes: Task 2의 `.githooks/` 디렉토리.

`git config core.hooksPath .githooks`는 `.git/config`에 쓰는 로컬 설정이라 커밋되지 않는다. 그래서 이 태스크의 커밋 산출물은 CLAUDE.md 한 줄뿐이고, config 실행은 각 클론이 1회 수동으로 한다(그래서 문서에 남긴다).

- [ ] **Step 1: 이 워크트리에서 hook을 활성화한다**

Run:
```bash
git config core.hooksPath .githooks
git config core.hooksPath  # → .githooks
```
Expected: `.githooks`.

- [ ] **Step 2: CLAUDE.md 명령어 블록에 활성화 한 줄을 넣는다**

`## 명령어`의 ```bash 블록 끝(마지막 주석 줄 뒤)에 추가:

```bash
git config core.hooksPath .githooks   # 규약 hook 활성화 (클론당 1회, --no-verify로 우회 가능)
```

- [ ] **Step 3: 확인**

Run: `grep -n 'core.hooksPath' CLAUDE.md` → 한 줄 잡힘.

- [ ] **Step 4: 커밋**

```bash
git add CLAUDE.md
git commit -m "docs: 규약 hook 활성화 명령을 CLAUDE.md에 추가"
```

---

## Self-Review

- **Spec 커버리지**: 스크립트(Task 1)·hook(Task 2)·CI 교체(Task 3)·활성화+문서(Task 4)·pytest(Task 1)로 이슈 "할 일" 6항목을 모두 덮는다. 정규식은 Global Constraints에 CI(line 32·46)와 글자 단위로 같게 못박았다.
- **Placeholder**: 스크립트·hook·테스트 전부 실제 코드. TODO 없음.
- **타입 일관성**: 서브커맨드 이름(`branch`/`commits`/`message`)이 Task 1 정의 → Task 2·3 호출에서 동일. `commits`는 rev-range, `message`는 파일 경로, `branch`는 이름 문자열 — 호출부와 일치.
- **확신이 덜한 자리**: (1) `commits`의 heredoc 이식이 CI의 process substitution과 동치인지 — 테스트가 tmp repo로 검증하지만, 실제 `origin/$BASE..HEAD` 동작은 이 PR의 CI 실행에서 최종 확인된다. (2) `::error::` 애노테이션을 버리는 결정 — CI 로그 가독성이 약간 준다. 되돌리려면 스크립트가 `GITHUB_ACTIONS` 환경변수를 보고 접두를 붙이면 된다(지금은 YAGNI).
