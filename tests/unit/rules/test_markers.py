"""폴더와 마커가 갈리지 않는가.

**`tests/eval`을 `tests/evaluation`으로 옮겼을 때 자동 판정이 조용히 멈췄습니다.**
과금되는 111개가 기본 실행(`-m "not eval"`)에 그대로 걸렸습니다. 예외도 경고도 없이,
`pytest`를 한 번 돌리면 요금이 나가는 상태였습니다.
"""

import tomllib

import pytest

from tests.conftest import MARKERS
from tests.paths import ROOT

TESTS = ROOT / "tests"

SHARED = {"factories", "doubles"}
"""테스트가 아니라 그들이 같이 쓰는 것입니다. 마커를 붙일 대상이 없습니다."""


def _folders() -> set[str]:
    """`tests/` 바로 아래의 폴더들입니다."""
    return {
        path.name
        for path in TESTS.iterdir()
        if path.is_dir() and not path.name.startswith(("_", "."))
    }


def test_모든_계층_폴더에_마커가_있다() -> None:
    """빠지면 그 계층이 마커 없이 돌아서 `-m`으로 못 거릅니다."""
    assert _folders() - SHARED <= set(MARKERS)


def test_없는_폴더를_가리키지_않는다() -> None:
    """폴더 이름이 바뀌면 그 줄이 아무 데도 안 닿습니다. 그게 이 사고였습니다."""
    assert set(MARKERS) <= _folders()


def test_마커가_pyproject에_선언돼_있다() -> None:
    """`--strict-markers`가 안 걸린 마커를 오류로 냅니다. 선언이 빠지면 수집이 통째로 죽습니다."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    declared = {
        line.split(":", 1)[0] for line in config["tool"]["pytest"]["ini_options"]["markers"]
    }

    assert set(MARKERS.values()) <= declared


def test_과금되는_계층이_기본_실행에서_빠진다() -> None:
    """**`addopts`가 유일한 방어선입니다.** 여기가 풀리면 `pytest` 한 번에 요금이 나갑니다."""
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert "not eval" in config["tool"]["pytest"]["ini_options"]["addopts"]


@pytest.mark.parametrize("folder", sorted(MARKERS))
def test_계층_폴더가_비어_있지_않다(folder: str) -> None:
    """빈 폴더가 남아 있으면 위 대조가 공허하게 통과합니다."""
    assert any((TESTS / folder).rglob("test_*.py"))
