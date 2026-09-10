"""본문이 저장소에 안 들어가는지입니다.

**이 레포에서 못 되돌리는 지점 하나를 지키는 검사입니다.** 이관하는 데이터셋 스물일곱 중
열다섯이 `redistributable: false` 이고 그중 아홉은 실제 사용자 회의 전사입니다. 한 번
push 하면 이력에서 지워도 지운 적이 있다는 사실이 남습니다.

막는 것은 `.gitignore` 한 줄뿐이라, 그 줄이 지워지거나 좁아지면 여기서 걸립니다.
"""

import subprocess
from pathlib import Path

from tests.paths import ROOT

_IGNORED = Path("datasets/store/meetings-sessions-161/utterances.parquet")
"""본문이 놓이는 자리입니다. 파일이 없어도 됩니다 — `check-ignore` 는 경로를 봅니다."""

_TRACKED = Path("datasets/cards/synthetic-meetings-2.yaml")
"""카드는 커밋합니다. 너무 넓게 막으면 여기서 걸립니다."""


def _is_ignored(path: Path) -> bool:
    return (
        subprocess.run(  # noqa: S603, S607
            ["git", "check-ignore", "-q", str(path)],
            cwd=ROOT,
            check=False,
        ).returncode
        == 0
    )


def test_본문은_추적되지_않는다() -> None:
    assert _is_ignored(_IGNORED)


def test_카드는_추적된다() -> None:
    assert not _is_ignored(_TRACKED)
