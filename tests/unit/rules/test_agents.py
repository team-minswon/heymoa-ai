"""직군의 계약을 검사로 만듭니다.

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
SKILLS = ROOT / "harness" / "current" / "skills"

REQUIRED = ("name", "description", "tools", "model")
"""ECC와 Claude Code가 공통으로 요구하는 넷입니다."""

DESCRIPTION_PREFIX = "Use "
"""언제 부를지가 description으로 정해집니다. 무엇인지가 아니라 언제인지를 씁니다.

뒤에 오는 말은 묶지 않습니다. `Use when`도 `Use at the start of`도 언제를 말합니다.
"""

CALLED_ELSEWHERE: dict[str, str] = {}
"""skill이 아닌 곳에서 불리는 직군입니다.

**예외를 금지하지 않고 남기는 자리를 만듭니다.** skill에도 없고 여기에도 없으면
부르는 자리가 없다는 뜻이고, 여기 적혀 있으면 어디서 부르는지가 보입니다.
반대로 skill이 직접 부르게 됐는데 남아 있는 줄은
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
    return [f"{folder.name}/AGENT.md" for folder in folders if not (folder / "AGENT.md").is_file()]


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


def _caller_texts() -> list[str]:
    """직군을 부를 수 있는 자리의 본문입니다.

    러너가 없어진 뒤로 직군을 부르는 것은 skill의 절차뿐입니다.
    다른 직군이 `Agent` 도구로 부르는 것도 부르는 자리입니다.
    """
    callers = list(SKILLS.rglob("*.md"))
    callers += [
        p / "AGENT.md"
        for p in AGENTS.iterdir()
        if p.is_dir() and "Agent" in _front(p / "AGENT.md").get("tools", "")
    ]
    return [p.read_text(encoding="utf-8") for p in callers]


def _is_called(name: str, texts: Iterable[str]) -> bool:
    needle = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    return any(needle.search(text) for text in texts)


def _uncalled(names: Iterable[str], texts: Sequence[str], allowed: Mapping[str, str]) -> list[str]:
    return [n for n in names if n not in allowed and not _is_called(n, texts)]


def _stale_called_elsewhere(
    names: Iterable[str], texts: Sequence[str], allowed: Mapping[str, str]
) -> list[str]:
    """skill이 실제로 부르는데 면제 목록에 남아 있는 직군입니다."""
    return [n for n in names if n in allowed and _is_called(n, texts)]


@pytest.mark.unit
def test_직군은_정의를_갖는다() -> None:
    missing = _missing_files(FOLDERS)
    assert not missing, (
        f"{len(missing)}개 파일이 없습니다: {', '.join(missing)}. "
        "이것이 있어야 `Agent` 도구가 부를 수 있습니다."
    )


@pytest.mark.unit
def test_frontmatter가_넷을_갖는다() -> None:
    missing = _missing_front(FOLDERS)
    assert not missing, f"{len(missing)}개 frontmatter 키가 없습니다: {', '.join(missing)}."


@pytest.mark.unit
def test_이름이_폴더와_같다() -> None:
    wrong = _name_mismatch(FOLDERS)
    assert not wrong, (
        f"{len(wrong)}개 직군의 name이 폴더와 다릅니다: {', '.join(wrong)}. "
        "`Agent` 도구가 폴더가 아니라 이 값으로 찾습니다."
    )


@pytest.mark.unit
def test_언제_부를지를_description이_말한다() -> None:
    wrong = _bad_description(FOLDERS)
    assert not wrong, (
        f"{len(wrong)}개 description이 `Use …`로 시작하지 않습니다: {', '.join(wrong)}. "
        "무엇인지가 아니라 언제 부를지를 씁니다."
    )


@pytest.mark.unit
def test_부르는_자리가_있다() -> None:
    """정의만 있고 아무도 안 부르면 그 직군은 없는 것과 같습니다."""
    uncalled = _uncalled([p.name for p in FOLDERS], _caller_texts(), CALLED_ELSEWHERE)
    assert not uncalled, (
        f"{len(uncalled)}개 직군을 부르는 skill이 없습니다: {', '.join(uncalled)}. "
        "직군보다 부르는 자리를 먼저 만들거나, 다른 데서 부른다면 "
        "CALLED_ELSEWHERE에 어디서 부르는지 적어 주세요."
    )


@pytest.mark.unit
def test_CALLED_ELSEWHERE가_낡지_않았다() -> None:
    stale = _stale_called_elsewhere([p.name for p in FOLDERS], _caller_texts(), CALLED_ELSEWHERE)
    assert not stale, (
        f"{len(stale)}개 면제가 낡았습니다: {', '.join(stale)}. "
        "skill이 직접 부르니 CALLED_ELSEWHERE에서 지워 주세요."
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
    good = tmp_path / "성한직군"
    good.mkdir()
    (good / "AGENT.md").write_text("", encoding="utf-8")

    assert _missing_files([broken, good]) == ["깨진직군/AGENT.md"]


def _broken_agent(root: Path) -> Path:
    """계약을 한꺼번에 어기는 직군 폴더입니다."""
    folder = root / "깨진직군"
    folder.mkdir()
    front = "---\nname: 다른이름\ndescription: Broken agent\n---\n"
    (folder / "AGENT.md").write_text(front + "본문\n", encoding="utf-8")
    return folder


@pytest.mark.unit
def test_계약_위반을_검사마다_하나씩_잡는다(tmp_path: Path) -> None:
    """레포가 깨끗해서 이 셋은 늘 빈 목록만 봅니다. 위반을 넣어야 잡는지 알 수 있습니다."""
    folders = [_broken_agent(tmp_path)]
    assert {
        "frontmatter": _missing_front(folders),
        "이름": _name_mismatch(folders),
        "description": _bad_description(folders),
    } == {
        "frontmatter": ["깨진직군/tools", "깨진직군/model"],
        "이름": ["깨진직군 (name='다른이름')"],
        "description": ["깨진직군 ('Broken agent')"],
    }


@pytest.mark.unit
def test_안_불리는_직군이_실패_메시지에_담긴다(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """검사 함수가 helper를 실제로 쓰는지는 helper 단위 테스트로는 안 보입니다."""
    ghost = tmp_path / "유령직군"
    ghost.mkdir()
    monkeypatch.setitem(globals(), "FOLDERS", [ghost])

    with pytest.raises(AssertionError, match=r"^1개 직군을 부르는 skill이 없습니다: 유령직군"):
        test_부르는_자리가_있다()


@pytest.mark.unit
def test_skill이_부르는_직군은_면제_목록에서_낡는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """면제 낡음 검사도 실제 skill 본문을 지나야 뜻이 있습니다."""
    called = next(p.name for p in FOLDERS if p.name not in CALLED_ELSEWHERE)
    monkeypatch.setitem(globals(), "CALLED_ELSEWHERE", {called: "면제 사유"})

    with pytest.raises(AssertionError, match=rf"^1개 면제가 낡았습니다: {called}"):
        test_CALLED_ELSEWHERE가_낡지_않았다()
