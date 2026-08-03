"""`writing-agents` 규칙을 검사로 만듭니다.

v003은 직군을 markdown 한 장으로만 두었고, 여덟 중 셋은 한 번도 안 떴습니다.
정의만 있고 부르는 자리도 판정도 없으면 그 직군은 없는 것과 같습니다.

여기서 보는 것은 계약뿐입니다. 좋은 프롬프트인지는 안 봅니다. 그건 사람의 몫입니다.
"""

import re
from pathlib import Path

import pytest

from tests.paths import ROOT

AGENTS = ROOT / "harness" / "current" / "agents"
WORKFLOWS = ROOT / "harness" / "current" / "workflows"

REQUIRED = ("name", "description", "tools", "model")
"""ECC와 Claude Code가 공통으로 요구하는 넷입니다."""

DESCRIPTION_PREFIX = "Use "
"""언제 부를지가 description으로 정해집니다. 무엇인지가 아니라 언제인지를 씁니다.

뒤에 오는 말은 묶지 않습니다. `Use when`도 `Use at the start of`도 언제를 말합니다.
"""

AGENT_MD_LIMIT = 120
"""넘으면 형식 설명이 섞인 것입니다. 형식은 templates/가 갖습니다."""

CALLED_ELSEWHERE: dict[str, str] = {
    "approver": "게이트 판정자입니다. `lib/judge.sh`가 `--agent approver`로 부릅니다",
    "issue-writer": "`ideate`의 brief가 main에게 넘깁니다. 대화가 산출물이라 단계로 못 만듭니다",
}
"""워크플로 단계가 아닌 곳에서 불리는 직군입니다.

**예외를 금지하지 않고 남기는 자리를 만듭니다.** 비어 있으면 부르는 자리가
없다는 뜻이고, 여기 적혀 있으면 어디서 부르는지가 보입니다.
"""


def _folders() -> list[Path]:
    if not AGENTS.exists():
        return []
    return sorted(p for p in AGENTS.iterdir() if p.is_dir())


def _front(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return out
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and not key.startswith((" ", "-")):
            out[key.strip()] = value.strip()
    return out


FOLDERS = _folders()
IDS = [p.name for p in FOLDERS]


@pytest.mark.unit
@pytest.mark.parametrize("folder", FOLDERS, ids=IDS)
def test_직군은_파일_셋을_갖는다(folder: Path) -> None:
    missing = [n for n in ("AGENT.md", "run.sh", "checks.sh") if not (folder / n).is_file()]
    assert not missing, (
        f"{folder.name}에 {', '.join(missing)}이 없습니다. "
        "셋이 다 있어야 워크플로가 부를 수 있습니다."
    )


@pytest.mark.unit
@pytest.mark.parametrize("folder", FOLDERS, ids=IDS)
def test_진입점이_실행_가능하다(folder: Path) -> None:
    not_exec = [
        n
        for n in ("run.sh", "checks.sh")
        if (folder / n).is_file() and not (folder / n).stat().st_mode & 0o100
    ]
    assert not not_exec, f"{folder.name}의 {', '.join(not_exec)}에 실행 권한이 없습니다."


@pytest.mark.unit
@pytest.mark.parametrize("folder", FOLDERS, ids=IDS)
def test_frontmatter가_넷을_갖는다(folder: Path) -> None:
    front = _front(folder / "AGENT.md")
    missing = [k for k in REQUIRED if k not in front]
    assert not missing, f"{folder.name}의 frontmatter에 {', '.join(missing)}이 없습니다."


@pytest.mark.unit
@pytest.mark.parametrize("folder", FOLDERS, ids=IDS)
def test_이름이_폴더와_같다(folder: Path) -> None:
    name = _front(folder / "AGENT.md").get("name", "")
    assert name == folder.name, (
        f"{folder.name}의 name이 {name!r}입니다. `--agent`가 폴더가 아니라 이 값으로 찾습니다."
    )


@pytest.mark.unit
@pytest.mark.parametrize("folder", FOLDERS, ids=IDS)
def test_언제_부를지를_description이_말한다(folder: Path) -> None:
    desc = _front(folder / "AGENT.md").get("description", "")
    assert desc.startswith(DESCRIPTION_PREFIX), (
        f"{folder.name}의 description이 {desc[:40]!r}로 시작합니다. "
        "`Use …`로 시작해야 무엇인지가 아니라 언제 부를지가 정해집니다."
    )


@pytest.mark.unit
@pytest.mark.parametrize("folder", FOLDERS, ids=IDS)
def test_AGENT_md가_길지_않다(folder: Path) -> None:
    n = len((folder / "AGENT.md").read_text(encoding="utf-8").splitlines())
    assert n <= AGENT_MD_LIMIT, (
        f"{folder.name}의 AGENT.md가 {n}줄입니다 (선은 {AGENT_MD_LIMIT}줄). "
        "형식 설명이 섞였는지 보고 templates/로 옮겨 주세요."
    )


@pytest.mark.unit
@pytest.mark.parametrize("folder", FOLDERS, ids=IDS)
def test_부르는_자리가_있다(folder: Path) -> None:
    """정의만 있고 아무도 안 부르면 그 직군은 없는 것과 같습니다."""
    if folder.name in CALLED_ELSEWHERE:
        pytest.skip(CALLED_ELSEWHERE[folder.name])

    # **돌아가는 파일만 봅니다.** `about`·`panes`·`brief.md` 는 산문이라
    # 이름이 스쳐도 부르는 것이 아닙니다. 실제로 그것 때문에 안 불리는 직군이
    # 통과했습니다.
    runnable = [
        p
        for p in WORKFLOWS.rglob("*")
        if p.is_file() and not p.is_symlink() and p.stat().st_mode & 0o100
    ]
    # 다른 직군이 `Agent` 도구로 부르는 것도 부르는 자리입니다.
    # 한 세션이 전문가를 동시에 띄우는 편이 세션을 나누는 것보다 쌉니다
    runnable += [
        p / "AGENT.md"
        for p in AGENTS.iterdir()
        if p.is_dir() and "Agent" in _front(p / "AGENT.md").get("tools", "")
    ]
    # `run.sh` 로 직접 부르는 것과 `agent_par` 에 이름만 주는 것을 둘 다 봅니다
    needle = re.compile(rf"(?<![\w-]){re.escape(folder.name)}(?![\w-])")
    called = any(needle.search(p.read_text(encoding="utf-8")) for p in runnable)
    assert called, (
        f"{folder.name}을 부르는 워크플로 단계가 없습니다. "
        "직군보다 부르는 자리를 먼저 만들거나, 다른 데서 부른다면 "
        "CALLED_ELSEWHERE에 어디서 부르는지 적어 주세요."
    )
