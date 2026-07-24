# 규약 hook 통합 브랜치 skip Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 규약 pre-commit hook이 통합 브랜치(`<이름>/dev`·`<이름>/main`)를 건너뛰게 하고, `core.hooksPath`가 worktree 전체에 걸린다는 사실을 README에 적는다.

**Architecture:** `.githooks/pre-commit`의 skip `case`를 이름 글롭으로 넓힌다. 실측으로 확인된 회귀(`LeeSwallow/dev` 커밋 차단)와 과도한 넓힘(작업 브랜치가 검사에서 새는 것)을 임시 저장소 통합 테스트로 함께 잡는다. ②(hooksPath worktree 공유)는 코드 변경 없이 README 경고로만 막는다.

**Tech Stack:** POSIX sh, git `core.hooksPath`, pytest(subprocess로 hook·스크립트 호출). 새 의존성 없음.

## Global Constraints

- 변경 범위는 `.githooks/pre-commit`, `.githooks/README.md`, `tests/unit/test_conventions.py` **뿐이다.** 그 밖을 건드리지 않는다.
- 파일 편집은 Write/Edit 도구로만. 셸 리다이렉션·`sed -i` 금지.
- 문체: 코드 주석·docstring·README 산문은 존댓말. `docs/` 산문은 평어.
- skip을 넓히되 PR로 올라갈 작업 브랜치(`type/app-N/slug`)는 계속 검사돼야 한다.
- 브랜치: `fix/app-178/hook-integration-branch-skip` (이미 체크아웃됨). PR 본문에 `Closes APP-178`.

---

### Task 1: pre-commit skip을 통합 브랜치 계열로 넓힌다

**Files:**
- Modify: `.githooks/pre-commit:5-7` (skip `case`)
- Test: `tests/unit/test_conventions.py` (파일 끝에 통합 테스트 추가)

**Interfaces:**
- Consumes: `.githooks/pre-commit`(현재 브랜치를 `git symbolic-ref`로 읽어 skip 판정), `scripts/check-conventions.sh`(`branch <이름>` 검사). 둘 다 임시 저장소로 복사해 `core.hooksPath`로 구동.
- Produces: (없음. 이 이슈는 다른 태스크가 소비할 인터페이스를 만들지 않는다.)

- [ ] **Step 1: 실패하는 테스트를 쓴다**

`tests/unit/test_conventions.py` 파일 끝에 추가한다. 상단 import에 `import shutil` 한 줄을 더한다.

```python
REPO_ROOT = Path(__file__).resolve().parents[2]


def _repo_with_hook(tmp_path: Path) -> tuple[Path, object]:
    """임시 저장소에 .githooks와 scripts를 복사하고 core.hooksPath를 건다.

    hook이 `git rev-parse --show-toplevel`로 scripts 경로를 잡으므로 둘 다 저장소 안에 둔다.
    core.hooksPath는 이 임시 저장소 자기 config에만 걸리니 다른 워크트리에 영향이 없다.
    """
    repo = tmp_path / "r"
    repo.mkdir(parents=True)  # 호출부가 아직 없는 하위 폴더를 넘길 수 있어 parents=True
    shutil.copytree(REPO_ROOT / ".githooks", repo / ".githooks")
    (repo / "scripts").mkdir()
    shutil.copy(REPO_ROOT / "scripts" / "check-conventions.sh", repo / "scripts")
    (repo / ".githooks" / "pre-commit").chmod(0o755)

    def git(*a: str) -> None:
        subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
            ["git", "-C", str(repo), *a], check=True, capture_output=True
        )

    git("init", "-q")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    git("config", "core.hooksPath", ".githooks")
    return repo, git


def _commit(repo: Path, message: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["git", "-C", str(repo), "commit", "--allow-empty", "-m", message],
        capture_output=True,
        text=True,
    )


def test_pre_commit_통합브랜치_계열은_검사를_건너뛴다(tmp_path: Path) -> None:
    """<이름>/dev·<이름>/main은 규약 정규식에 안 맞지만 통합 브랜치이므로 통과한다."""
    for name in ("LeeSwallow/dev", "someone/main"):
        repo, git = _repo_with_hook(tmp_path / name.replace("/", "_"))
        git("checkout", "-q", "-b", name)
        r = _commit(repo, "chore(harness): 원장 append")
        assert r.returncode == 0, f"{name}: {r.stderr}"


def test_pre_commit_규약밖_작업브랜치는_계속_막는다(tmp_path: Path) -> None:
    """skip을 넓혀도 PR로 올라갈 규약 밖 브랜치는 hook이 잡아야 한다."""
    for name in ("bogus-branch", "feature/app-1/x", "feature/app-1/dev"):
        repo, git = _repo_with_hook(tmp_path / name.replace("/", "_"))
        git("checkout", "-q", "-b", name)
        r = _commit(repo, "chore: 무언가")
        assert r.returncode == 1, f"{name}: 막혔어야 함"
        assert "브랜치명" in r.stderr, name
```

- [ ] **Step 2: 테스트가 실패하는지 확인한다**

Run: `uv run pytest tests/unit/test_conventions.py -k 통합브랜치 -v`
Expected: FAIL. 현재 hook은 `LeeSwallow/dev`를 `main|dev` 문자열과 못 맞춰 `check-conventions.sh`에 넘기고, 거기서 브랜치 규약 위반으로 커밋이 막힌다(returncode 1). `test_pre_commit_규약밖_작업브랜치는_계속_막는다`는 이미 통과한다.

- [ ] **Step 3: skip case를 넓힌다**

`.githooks/pre-commit`의 skip case를 다음으로 바꾼다. 주석도 통합 브랜치를 짚게 고친다.
(리뷰 회차 1 P2 반영: `case`의 `*`는 `/`도 매칭하므로 `*/*/*` 빈 arm을 앞에 두어
skip을 한 세그먼트 접두로 제한한다.)

```sh
# detached HEAD(하네스 worktree)·main·dev·통합 브랜치(<이름>/dev·<이름>/main)는 검사하지 않습니다.
# 세그먼트 3개 이상(feature/app-1/dev 등 규약 밖 작업 브랜치)은 첫 arm의 빈 본문을 타고
# 아래 규약 검사로 내려갑니다. skip은 한 세그먼트 접두만 덮습니다.
branch=$(git symbolic-ref --quiet --short HEAD) || exit 0
case "$branch" in
    */*/*) ;;
    main | dev | */main | */dev) exit 0 ;;
esac
```

- [ ] **Step 4: 테스트가 통과하는지 확인한다**

Run: `uv run pytest tests/unit/test_conventions.py -v`
Expected: PASS (신규 2개 포함 전부).

- [ ] **Step 5: 린트·전체 스위트**

Run: `uv run ruff check tests/unit/test_conventions.py && uv run ruff format tests/unit/test_conventions.py && uv run pytest`
Expected: 통과.

- [ ] **Step 6: 커밋**

```bash
git add .githooks/pre-commit tests/unit/test_conventions.py
git commit -m "fix(hooks): pre-commit skip에 통합 브랜치 계열 추가"
```

---

### Task 2: README에 hooksPath worktree 공유 경고를 적는다

**Files:**
- Modify: `.githooks/README.md`

**Interfaces:**
- Consumes: (없음)
- Produces: (없음)

- [ ] **Step 1: README를 고친다**

`.githooks/README.md`의 "활성화" 문단 아래에 경고와 일회성 검증 방법을 추가한다. 아래를 파일에 반영한다(전체 교체).

````markdown
# 규약 검사 hook

브랜치명·커밋 제목 규약을 커밋 직전에 검사합니다. CI `convention` 잡과 같은
`scripts/check-conventions.sh`를 부르므로 두 벌로 갈라지지 않습니다.

활성화는 클론당 1회입니다.

```bash
git config core.hooksPath .githooks
```

`--no-verify`로 우회할 수 있습니다. 이건 빨리 알려주는 장치이고 강제는 CI가 담당합니다.

## worktree를 쓴다면 주의

`git config core.hooksPath`는 저장소 공용 `.git/config`에 저장되어 **모든 worktree에
동시에 걸립니다.** 한 worktree에서 켜면 다른 worktree의 커밋도 이 hook을 탑니다.

그래서 **워커(무인 세션)는 이 설정을 영구로 켜지 마세요.** hook 동작을 한 번 확인만
하고 싶다면 그 커밋 명령에만 거세요. 공용 config를 건드리지 않습니다.

```bash
git -c core.hooksPath=.githooks commit -m "..."
```
````

- [ ] **Step 2: 커밋**

```bash
git add .githooks/README.md
git commit -m "docs(hooks): core.hooksPath가 worktree 전체에 걸림을 명시"
```

---

## Self-Review

- **Spec coverage:** ①(skip 넓힘) → Task 1. ②(hooksPath 경고 + 일회성 검증) → Task 2. upstream 판정 배제 근거 → spec 결정표(코드 변경 없음). `commit-msg`·워커 코드 → spec "범위 밖"(변경 없음). 모두 태스크에 매핑되거나 명시적 무변경.
- **Placeholder scan:** 없음. 테스트·hook·README 전문을 그대로 실었다.
- **Type consistency:** `_repo_with_hook`가 `(repo, git)`을 반환하고 두 테스트가 동일 시그니처로 소비. `_commit(repo, message)` 반환을 `.returncode`/`.stderr`로 검사 — 일치.
