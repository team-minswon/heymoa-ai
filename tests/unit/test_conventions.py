"""규약 검사 스크립트가 좋은/나쁜 브랜치명·커밋 제목을 가른다. CI와 git hook이 이 스크립트를 공용한다."""

import shutil
import subprocess
from collections.abc import Callable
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
    git("commit", "--allow-empty", "-q", "-m", "제목만 있음")
    got = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["sh", SCRIPT, "commits", "HEAD~1..HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert got.returncode == 1
    assert "제목만 있음" in got.stderr


def test_commits는_범위를_못_읽으면_실패한다(tmp_path: Path) -> None:
    """git log 실패를 통과로 처리하면 규약 게이트가 통째로 우회됩니다.

    CI에서 `origin/$BASE`를 못 가져온 경우가 정확히 이 경로입니다.
    """
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["git", "-C", str(repo), "init", "-q"], check=True, capture_output=True
    )
    got = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["sh", SCRIPT, "commits", "origin/없는브랜치..HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert got.returncode == 1
    assert "커밋 범위를 읽지 못했습니다" in got.stderr


def test_commits도_fixup_제목을_통과시킨다(tmp_path: Path) -> None:
    """예외가 message에만 있으면 로컬 hook을 통과한 커밋이 CI에서 막힙니다."""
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
    git("commit", "--allow-empty", "-q", "-m", "fixup! feat: 첫 커밋")
    got = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["sh", SCRIPT, "commits", "HEAD~1..HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert got.returncode == 0, got.stderr


REPO_ROOT = Path(__file__).resolve().parents[2]


def _repo_with_hook(tmp_path: Path) -> tuple[Path, Callable[..., None]]:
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
