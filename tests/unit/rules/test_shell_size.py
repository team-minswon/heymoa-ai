"""하네스의 셸 스크립트에도 `writing-code`의 쪼개는 선을 적용합니다.

파이썬만 재면 하네스가 자기 검사 밖에 남습니다. 실제로 그렇게 두는 동안
러너가 320줄, 상태 모듈이 311줄, 보드가 292줄까지 자랐습니다.

셸은 AST가 없어서 함수 단위로는 안 셉니다. 파일 크기와 설명 비율만 봅니다.
그 둘만으로도 위 셋은 전부 걸립니다.
"""

from pathlib import Path

import pytest

from tests.paths import ROOT

FILE_LIMIT = 250
PROSE_LIMIT = 1.0
PROSE_FLOOR = 20

HARNESS = ROOT / "harness"

ALLOWED_FILES: dict[str, str] = {}
"""키는 `harness/` 기준 상대 경로입니다.

넘긴 것이 판단이었는지 방치였는지가 보이게 하는 자리입니다.
"""

FROZEN = "v003-2026-07-25"
"""지난 버전은 안 봅니다. 안 고치기로 한 것을 검사가 계속 두드리면 검사를 끕니다."""


def _scripts() -> list[Path]:
    found = [p for p in HARNESS.rglob("*.sh") if FROZEN not in p.parts]
    found += [p for p in (HARNESS / "current" / "bin").glob("*") if p.is_file()]
    return sorted({p.resolve() for p in found})


def _counts(path: Path) -> tuple[int, int]:
    """코드 줄과 설명 줄을 셉니다. 빈 줄과 shebang은 어느 쪽도 아닙니다."""
    code = prose = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#!"):
            continue
        if line.startswith("#"):
            prose += 1
        else:
            code += 1
    return code, prose


SCRIPTS = _scripts()
IDS = [str(p.relative_to(HARNESS.resolve())) for p in SCRIPTS]


@pytest.mark.unit
@pytest.mark.parametrize("path", SCRIPTS, ids=IDS)
def test_셸_파일이_쪼개는_선을_넘지_않는다(path: Path) -> None:
    name = str(path.relative_to(HARNESS.resolve()))
    code, _ = _counts(path)
    assert code <= FILE_LIMIT or name in ALLOWED_FILES, (
        f"{name}이 {code}줄입니다 (선은 {FILE_LIMIT}줄). "
        "쪼개거나, 왜 안 쪼갰는지를 이 파일의 ALLOWED_FILES에 한 줄로 적어 주세요."
    )


@pytest.mark.unit
@pytest.mark.parametrize("path", SCRIPTS, ids=IDS)
def test_셸_설명이_코드보다_많지_않다(path: Path) -> None:
    name = str(path.relative_to(HARNESS.resolve()))
    code, prose = _counts(path)
    if code < PROSE_FLOOR:
        pytest.skip("코드가 짧아 비율이 뜻을 갖지 않습니다")
    assert prose / code <= PROSE_LIMIT, (
        f"{name}의 설명이 {prose}줄, 코드가 {code}줄입니다. "
        "설명이 코드보다 길면 주석이 아니라 문서입니다. docs/로 옮겨 주세요."
    )
