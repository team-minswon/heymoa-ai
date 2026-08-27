"""계약 원본을 읽는 한 자리.

계약은 `../docs`의 `origin/main`입니다. **워킹 트리는 남의 브랜치일 수 있어서 안 읽습니다** —
실제로 그것 때문에 낡은 스키마로 설계를 한 번 썼습니다 (CLAUDE.md 규칙 2).

**`REQUIRE_CONTRACT_TESTS`가 켜져 있으면 건너뛰지 않고 실패합니다.** CI는 `DOCS_TOKEN`
시크릿이 있을 때 계약을 받고 이 값을 켭니다 — 받아두고도 조용히 건너뛰면 검사가 도는 줄
알면서 안 도는 상태가 됩니다. 토큰이 없으면 예전처럼 건너뛰고 실행 요약에 경고가 남습니다
(APP-277).
"""

import contextlib
import os
import os.path
import subprocess
from typing import Any

import pytest
import yaml

__all__ = ["DOCS_REPO", "read_contract"]


def _docs_repo() -> str:
    """계약 레포를 **본체 옆에서** 찾습니다.

    `../docs` 를 상대 경로로 쓰면 워크트리에서 `.worktrees/docs` 를 가리킵니다. 그런 것은
    없으므로 계약 검사가 통째로 skip 되고, **이 레포는 이슈 하나에 워크트리 하나라 개발
    중에는 사실상 한 번도 안 돕니다.** 실제로 계약이 우리보다 앞선 자리 다섯이 그동안
    안 보였습니다.

    `git rev-parse --git-common-dir` 이 워크트리에서도 본체 `.git` 을 가리킵니다.
    """
    override = os.environ.get("DOCS_REPO")
    if override:
        return override
    result = subprocess.run(  # noqa: S603 — 인자가 전부 이 모듈의 상수입니다
        ["git", "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return "../docs"
    root = os.path.dirname(os.path.abspath(result.stdout.strip()))
    return os.path.join(os.path.dirname(root), "docs")


DOCS_REPO = _docs_repo()
REQUIRED = os.environ.get("REQUIRE_CONTRACT_TESTS") == "1"


def _unavailable(reason: str) -> None:
    """계약을 못 읽는 상황입니다. 강제 모드면 실패, 아니면 건너뜁니다."""
    if REQUIRED:
        pytest.fail(f"{reason} (REQUIRE_CONTRACT_TESTS=1이라 건너뛰지 않습니다)")
    pytest.skip(f"{reason} — 계약 검사를 건너뜁니다 (APP-277)")


FETCH_TIMEOUT_SECONDS = 20

_fetched = False


def _fetch_once() -> None:
    """**`origin/main` ref 자체도 낡습니다.** 안 당기면 병합된 계약 변경이 안 보여서,
    우리 코드가 계약을 어긴 것처럼 보입니다. 실제로 그렇게 진단해서 없는 문제를 남의
    리포에 이슈로 팔 뻔했습니다 (CLAUDE.md 규칙 2).

    실패는 무시합니다. 네트워크가 없는 곳에서 계약 검사가 통째로 죽으면 안 됩니다.
    """
    global _fetched
    if _fetched:
        return
    _fetched = True
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(  # noqa: S603 — 인자가 전부 이 모듈의 상수입니다
            ["git", "-C", DOCS_REPO, "fetch", "origin", "--quiet"],
            capture_output=True,
            text=True,
            timeout=FETCH_TIMEOUT_SECONDS,
        )


def read_contract(path: str) -> dict[str, Any]:
    """`../docs`의 `origin/main`에서 계약 하나를 읽어 파싱합니다."""
    if not os.path.isdir(DOCS_REPO):
        _unavailable(f"{DOCS_REPO}가 없습니다")
    _fetch_once()
    result = subprocess.run(  # noqa: S603 — 인자가 전부 호출부의 상수입니다
        ["git", "-C", DOCS_REPO, "show", f"origin/main:{path}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        _unavailable(
            f"계약을 읽지 못했습니다. 파일명이 또 바뀌었는지 확인해 주세요: {result.stderr.strip()}"
        )
    loaded: dict[str, Any] = yaml.safe_load(result.stdout)
    return loaded
