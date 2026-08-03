"""하네스의 셸 스크립트에도 `writing-code`의 쪼개는 선을 적용합니다.

파이썬만 재면 하네스가 자기 검사 밖에 남습니다. 실제로 그렇게 두는 동안
러너가 320줄, 상태 모듈이 311줄, 보드가 292줄까지 자랐습니다.

셸은 AST가 없어서 함수 단위로는 안 셉니다. 파일 크기와 설명 비율만 봅니다.
그 둘만으로도 위 셋은 전부 걸립니다.
"""

from collections.abc import Iterable, Mapping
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
이제 선을 안 넘는데 남아 있는 면제는 `test_셸_면제_목록이_낡지_않았다`가 알려 줍니다.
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
ROOT_DIR = HARNESS.resolve()


def _long_files(scripts: Iterable[Path], root: Path) -> list[str]:
    over: list[str] = []
    for path in scripts:
        name = str(path.relative_to(root))
        code, _ = _counts(path)
        if code > FILE_LIMIT and name not in ALLOWED_FILES:
            over.append(f"{name} ({code}줄)")
    return over


def _prose_heavy(scripts: Iterable[Path], root: Path) -> list[str]:
    """코드가 짧으면 비율이 뜻을 갖지 않아 건너뜁니다. 나머지는 계속 잽니다."""
    over: list[str] = []
    for path in scripts:
        name = str(path.relative_to(root))
        code, prose = _counts(path)
        if code < PROSE_FLOOR:
            continue
        if prose / code > PROSE_LIMIT:
            over.append(f"{name} (설명 {prose}줄, 코드 {code}줄)")
    return over


def _stale_exemptions(scripts: Iterable[Path], root: Path, allowed: Mapping[str, str]) -> list[str]:
    """지금은 선을 안 넘는데 면제 목록에 남아 있는 키입니다."""
    long_files = {str(p.relative_to(root)) for p in scripts if _counts(p)[0] > FILE_LIMIT}
    return [k for k in allowed if k not in long_files]


@pytest.mark.unit
def test_셸_파일이_쪼개는_선을_넘지_않는다() -> None:
    over = _long_files(SCRIPTS, ROOT_DIR)
    assert not over, (
        f"{len(over)}개 셸이 {FILE_LIMIT}줄을 넘었습니다: {', '.join(over)}. "
        "쪼개거나, 왜 안 쪼갰는지를 이 파일의 ALLOWED_FILES에 한 줄로 적어 주세요."
    )


@pytest.mark.unit
def test_셸_설명이_코드보다_많지_않다() -> None:
    over = _prose_heavy(SCRIPTS, ROOT_DIR)
    assert not over, (
        f"{len(over)}개 셸의 설명이 코드보다 많습니다: {', '.join(over)}. "
        "설명이 코드보다 길면 주석이 아니라 문서입니다. docs/로 옮겨 주세요."
    )


@pytest.mark.unit
def test_셸_면제_목록이_낡지_않았다() -> None:
    stale = _stale_exemptions(SCRIPTS, ROOT_DIR, ALLOWED_FILES)
    assert not stale, (
        f"{len(stale)}개 면제가 낡았습니다: {', '.join(stale)}. "
        "이제 선을 안 넘으니 면제 목록에서 지워 주세요."
    )


@pytest.mark.unit
def test_짧은_셸을_건너뛰어도_긴_셸은_계속_잰다(tmp_path: Path) -> None:
    """짧은 것에서 순회가 통째로 끝나면 뒤의 위반이 안 보입니다."""
    short = tmp_path / "짧다.sh"
    short.write_text("# 설명\n" * 20 + "echo hi\n", encoding="utf-8")
    long = tmp_path / "길다.sh"
    long.write_text("# 설명\n" * 40 + "echo hi\n" * 30, encoding="utf-8")

    assert _prose_heavy([short, long], tmp_path) == ["길다.sh (설명 40줄, 코드 30줄)"]


@pytest.mark.unit
def test_긴_셸을_잡고_면제된_것만_뺀다(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """레포가 깨끗해서 이 검사는 늘 빈 목록만 봅니다. 위반을 넣어야 잡는지 알 수 있습니다."""
    for name in ("길다.sh", "면제.sh"):
        (tmp_path / name).write_text("echo hi\n" * (FILE_LIMIT + 1), encoding="utf-8")
    monkeypatch.setitem(globals(), "ALLOWED_FILES", {"면제.sh": "사유가 여기 모입니다"})

    scripts = [tmp_path / "길다.sh", tmp_path / "면제.sh"]
    assert _long_files(scripts, tmp_path) == [f"길다.sh ({FILE_LIMIT + 1}줄)"]
