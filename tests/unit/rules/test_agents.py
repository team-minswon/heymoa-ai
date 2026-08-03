"""`writing-agents` 규칙을 검사로 만듭니다.

v003은 직군을 markdown 한 장으로만 두었고, 여덟 중 셋은 한 번도 안 떴습니다.
정의만 있고 부르는 자리도 판정도 없으면 그 직군은 없는 것과 같습니다.

여기서 보는 것은 계약뿐입니다. 좋은 프롬프트인지는 안 봅니다. 그건 사람의 몫입니다.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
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

**예외를 금지하지 않고 남기는 자리를 만듭니다.** 워크플로에도 없고 여기에도 없으면
부르는 자리가 없다는 뜻이고, 여기 적혀 있으면 어디서 부르는지가 보입니다.
반대로 워크플로가 직접 부르게 됐는데 남아 있는 줄은
`test_CALLED_ELSEWHERE가_낡지_않았다`가 알려 줍니다.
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


def _missing_files(folders: Iterable[Path]) -> list[str]:
    out: list[str] = []
    for folder in folders:
        missing = [n for n in ("AGENT.md", "run.sh", "checks.sh") if not (folder / n).is_file()]
        out += [f"{folder.name}/{n}" for n in missing]
    return out


def _not_executable(folders: Iterable[Path]) -> list[str]:
    return [
        f"{folder.name}/{n}"
        for folder in folders
        for n in ("run.sh", "checks.sh")
        if (folder / n).is_file() and not (folder / n).stat().st_mode & 0o100
    ]


def _missing_front(folders: Iterable[Path]) -> list[str]:
    out: list[str] = []
    for folder in folders:
        front = _front(folder / "AGENT.md")
        out += [f"{folder.name}/{k}" for k in REQUIRED if k not in front]
    return out


def _name_mismatch(folders: Iterable[Path]) -> list[str]:
    out: list[str] = []
    for folder in folders:
        name = _front(folder / "AGENT.md").get("name", "")
        if name != folder.name:
            out.append(f"{folder.name} (name={name!r})")
    return out


def _bad_description(folders: Iterable[Path]) -> list[str]:
    out: list[str] = []
    for folder in folders:
        desc = _front(folder / "AGENT.md").get("description", "")
        if not desc.startswith(DESCRIPTION_PREFIX):
            out.append(f"{folder.name} ({desc[:40]!r})")
    return out


def _long_agent_md(folders: Iterable[Path]) -> list[str]:
    out: list[str] = []
    for folder in folders:
        n = len((folder / "AGENT.md").read_text(encoding="utf-8").splitlines())
        if n > AGENT_MD_LIMIT:
            out.append(f"{folder.name} ({n}줄)")
    return out


def _caller_texts() -> list[str]:
    """직군을 부를 수 있는 자리의 본문입니다.

    **돌아가는 파일만 봅니다.** `about`·`panes`·`brief.md` 는 산문이라 이름이 스쳐도
    부르는 것이 아닙니다. 실제로 그것 때문에 안 불리는 직군이 통과했습니다.
    다른 직군이 `Agent` 도구로 부르는 것도 부르는 자리입니다.
    """
    runnable = [
        p
        for p in WORKFLOWS.rglob("*")
        if p.is_file() and not p.is_symlink() and p.stat().st_mode & 0o100
    ]
    runnable += [
        p / "AGENT.md"
        for p in AGENTS.iterdir()
        if p.is_dir() and "Agent" in _front(p / "AGENT.md").get("tools", "")
    ]
    return [p.read_text(encoding="utf-8") for p in runnable]


def _is_called(name: str, texts: Iterable[str]) -> bool:
    """`run.sh` 로 직접 부르는 것과 `agent_par` 에 이름만 주는 것을 둘 다 봅니다."""
    needle = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    return any(needle.search(text) for text in texts)


def _uncalled(names: Iterable[str], texts: Sequence[str], allowed: Mapping[str, str]) -> list[str]:
    return [n for n in names if n not in allowed and not _is_called(n, texts)]


def _stale_called_elsewhere(
    names: Iterable[str], texts: Sequence[str], allowed: Mapping[str, str]
) -> list[str]:
    """워크플로가 실제로 부르는데 면제 목록에 남아 있는 직군입니다."""
    return [n for n in names if n in allowed and _is_called(n, texts)]


@pytest.mark.unit
def test_직군은_파일_셋을_갖는다() -> None:
    missing = _missing_files(FOLDERS)
    assert not missing, (
        f"{len(missing)}개 파일이 없습니다: {', '.join(missing)}. "
        "셋이 다 있어야 워크플로가 부를 수 있습니다."
    )


@pytest.mark.unit
def test_진입점이_실행_가능하다() -> None:
    not_exec = _not_executable(FOLDERS)
    assert not not_exec, f"{len(not_exec)}개 진입점에 실행 권한이 없습니다: {', '.join(not_exec)}."


@pytest.mark.unit
def test_frontmatter가_넷을_갖는다() -> None:
    missing = _missing_front(FOLDERS)
    assert not missing, f"{len(missing)}개 frontmatter 키가 없습니다: {', '.join(missing)}."


@pytest.mark.unit
def test_이름이_폴더와_같다() -> None:
    wrong = _name_mismatch(FOLDERS)
    assert not wrong, (
        f"{len(wrong)}개 직군의 name이 폴더와 다릅니다: {', '.join(wrong)}. "
        "`--agent`가 폴더가 아니라 이 값으로 찾습니다."
    )


@pytest.mark.unit
def test_언제_부를지를_description이_말한다() -> None:
    wrong = _bad_description(FOLDERS)
    assert not wrong, (
        f"{len(wrong)}개 description이 `Use …`로 시작하지 않습니다: {', '.join(wrong)}. "
        "무엇인지가 아니라 언제 부를지를 씁니다."
    )


@pytest.mark.unit
def test_AGENT_md가_길지_않다() -> None:
    over = _long_agent_md(FOLDERS)
    assert not over, (
        f"{len(over)}개 AGENT.md가 {AGENT_MD_LIMIT}줄을 넘었습니다: {', '.join(over)}. "
        "형식 설명이 섞였는지 보고 templates/로 옮겨 주세요."
    )


@pytest.mark.unit
def test_부르는_자리가_있다() -> None:
    """정의만 있고 아무도 안 부르면 그 직군은 없는 것과 같습니다."""
    uncalled = _uncalled([p.name for p in FOLDERS], _caller_texts(), CALLED_ELSEWHERE)
    assert not uncalled, (
        f"{len(uncalled)}개 직군을 부르는 워크플로 단계가 없습니다: {', '.join(uncalled)}. "
        "직군보다 부르는 자리를 먼저 만들거나, 다른 데서 부른다면 "
        "CALLED_ELSEWHERE에 어디서 부르는지 적어 주세요."
    )


@pytest.mark.unit
def test_CALLED_ELSEWHERE가_낡지_않았다() -> None:
    stale = _stale_called_elsewhere([p.name for p in FOLDERS], _caller_texts(), CALLED_ELSEWHERE)
    assert not stale, (
        f"{len(stale)}개 면제가 낡았습니다: {', '.join(stale)}. "
        "워크플로가 직접 부르니 CALLED_ELSEWHERE에서 지워 주세요."
    )


@pytest.mark.unit
def test_면제된_직군이_뒤의_검사를_안_가린다() -> None:
    """면제에서 순회를 끝내면 뒤 직군이 한 번도 안 돕니다."""
    names = ["면제됨", "안_불림"]
    allowed = {"면제됨": "다른 데서 부릅니다"}
    assert _uncalled(names, [], allowed) == ["안_불림"]


@pytest.mark.unit
def test_계약을_어긴_직군만_모은다(tmp_path: Path) -> None:
    """앞 폴더의 위반이 뒤 폴더를 가리면 안 됩니다."""
    broken = tmp_path / "깨진직군"
    broken.mkdir()
    (broken / "AGENT.md").write_text("", encoding="utf-8")
    (broken / "checks.sh").write_text("", encoding="utf-8")
    good = tmp_path / "성한직군"
    good.mkdir()
    for n in ("AGENT.md", "run.sh", "checks.sh"):
        (good / n).write_text("", encoding="utf-8")

    assert _missing_files([broken, good]) == ["깨진직군/run.sh"]


def _broken_agent(root: Path) -> Path:
    """계약을 한꺼번에 어기는 직군 폴더입니다."""
    folder = root / "깨진직군"
    folder.mkdir()
    front = "---\nname: 다른이름\ndescription: Broken agent\n---\n"
    (folder / "AGENT.md").write_text(front + "본문\n" * AGENT_MD_LIMIT, encoding="utf-8")
    for name in ("run.sh", "checks.sh"):
        (folder / name).write_text("", encoding="utf-8")
    return folder


@pytest.mark.unit
def test_계약_위반을_검사마다_하나씩_잡는다(tmp_path: Path) -> None:
    """레포가 깨끗해서 이 다섯은 늘 빈 목록만 봅니다. 위반을 넣어야 잡는지 알 수 있습니다."""
    folders = [_broken_agent(tmp_path)]
    assert {
        "실행 권한": _not_executable(folders),
        "frontmatter": _missing_front(folders),
        "이름": _name_mismatch(folders),
        "description": _bad_description(folders),
        "길이": _long_agent_md(folders),
    } == {
        "실행 권한": ["깨진직군/run.sh", "깨진직군/checks.sh"],
        "frontmatter": ["깨진직군/tools", "깨진직군/model"],
        "이름": ["깨진직군 (name='다른이름')"],
        "description": ["깨진직군 ('Broken agent')"],
        "길이": [f"깨진직군 ({AGENT_MD_LIMIT + 4}줄)"],
    }


@pytest.mark.unit
def test_안_불리는_직군이_실패_메시지에_담긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """검사 함수가 helper를 실제로 쓰는지는 helper 단위 테스트로는 안 보입니다."""
    ghost = tmp_path / "유령직군"
    ghost.mkdir()
    monkeypatch.setitem(globals(), "FOLDERS", [ghost])

    with pytest.raises(
        AssertionError, match=r"^1개 직군을 부르는 워크플로 단계가 없습니다: 유령직군"
    ):
        test_부르는_자리가_있다()


@pytest.mark.unit
def test_워크플로가_부르는_직군은_면제_목록에서_낡는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """면제 낡음 검사도 실제 워크플로 본문을 지나야 뜻이 있습니다."""
    called = next(p.name for p in FOLDERS if p.name not in CALLED_ELSEWHERE)
    monkeypatch.setitem(globals(), "CALLED_ELSEWHERE", {called: "면제 사유"})

    with pytest.raises(AssertionError, match=rf"^1개 면제가 낡았습니다: {called}"):
        test_CALLED_ELSEWHERE가_낡지_않았다()
