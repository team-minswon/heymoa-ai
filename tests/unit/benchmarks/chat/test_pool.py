"""채팅 합본 데이터셋이 원천 데이터셋을 복사 없이 그대로 묶는지입니다.

합본은 원천 파일로 가는 심볼릭 링크라, 원천을 고치면 합본도 같이 바뀝니다. 링크가 끊기거나 복사본이
섞이면 합본이 원천과 다른 표본을 재고도 같은 이름을 달게 됩니다.
"""

import json
from pathlib import Path

import pytest

from benchmarks.chat.expectations import load_expectations
from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import find_stale_sample_cases, load_index_rows
from benchmarks.datasets.validate import problems_of
from benchmarks.settings import DEFAULT_SETTINGS, load_settings
from tests.paths import DATASETS

_SAMPLES = DATASETS / "samples"

POOLS: dict[str, tuple[str, ...]] = {
    "chat-agent-pool-129": (
        "chatbot-golden-11",
        "synthetic-chat-scope-cases-26",
        "synthetic-tool-chain-cases-24",
        "synthetic-knowledge-hop-cases-24",
        "synthetic-knowledge-isolation-cases-20",
        "synthetic-knowledge-overview-cases-24",
    ),
}
POOLS["chat-agent-pool-177"] = (
    *POOLS["chat-agent-pool-129"],
    "synthetic-agent-execution-cases-48",
)
POOLS["chat-agent-pool-201"] = (
    *POOLS["chat-agent-pool-177"],
    "synthetic-long-meeting-cases-24",
)


CARDS = (*POOLS, "synthetic-agent-execution-cases-48", "synthetic-long-meeting-cases-24")
"""합본과, 합본에 새로 든 원천입니다. 카드와 색인을 실물과 맞대 봅니다."""


def _names(folder: Path) -> set[str]:
    return {path.name for path in folder.glob("*.json")}


def _turns(folder: Path) -> int:
    return sum(
        len(json.loads(path.read_text(encoding="utf-8"))["turns"]) for path in folder.glob("*.json")
    )


@pytest.mark.parametrize("name", CARDS)
def test_카드가_실물과_같다(name: str) -> None:
    assert problems_of(load_card(name, root=DATASETS), root=DATASETS) == ()


@pytest.mark.parametrize("name", CARDS)
def test_색인이_본문_지문과_같다(name: str) -> None:
    card = load_card(name, root=DATASETS)

    assert find_stale_sample_cases(card, load_index_rows(card, root=DATASETS), root=DATASETS) == ()


@pytest.mark.parametrize("pool", POOLS)
def test_합본_케이스는_원천_케이스의_합이다(pool: str) -> None:
    members = [_names(_SAMPLES / each) for each in POOLS[pool]]

    assert _names(_SAMPLES / pool) == set().union(*members)


@pytest.mark.parametrize("pool", POOLS)
def test_원천끼리_파일_이름이_겹치지_않는다(pool: str) -> None:
    sizes = sum(len(_names(_SAMPLES / each)) for each in POOLS[pool])

    assert len(_names(_SAMPLES / pool)) == sizes


@pytest.mark.parametrize("pool", POOLS)
def test_합본_파일은_원천으로_가는_링크다(pool: str) -> None:
    folder = _SAMPLES / pool
    paths = [*folder.glob("*.json"), *(folder / "expect").glob("*.json")]

    assert all(
        path.is_symlink()
        and path.resolve().parents[1 if path.parent.name == "expect" else 0]
        in {(_SAMPLES / each).resolve() for each in POOLS[pool]}
        for path in paths
    )


@pytest.mark.parametrize("pool", POOLS)
def test_합본_기대값은_원천_기대값의_합이다(pool: str) -> None:
    members: set[str] = set()
    for each in POOLS[pool]:
        members |= set(load_expectations(_SAMPLES / each))

    assert set(load_expectations(_SAMPLES / pool)) == members


@pytest.mark.parametrize("pool", POOLS)
def test_합본_턴_수가_비교_실험_하한을_넘는다(pool: str) -> None:
    minimum = load_settings(DEFAULT_SETTINGS).experiment.minimum_samples

    assert _turns(_SAMPLES / pool) >= minimum


_LONG = _SAMPLES / "synthetic-long-meeting-cases-24"


def _citations(path: Path) -> list[tuple[str, int, str]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [
        (note_id, citation["sequence"], revision["content"])
        for note_id, rows in raw.get("proposal_changes", {}).items()
        for row in rows
        for revision in row["revisions"]
        for citation in revision["citations"]
        if len(raw["note_bodies"][note_id]["transcript"]) < citation["sequence"]
    ]


@pytest.mark.parametrize("path", sorted(_LONG.glob("long-*.json")), ids=lambda p: p.stem)
def test_명제_인용은_그_회의_전사_안을_가리킨다(path: Path) -> None:
    """인용 sequence 가 전사 밖이면 `proposal_open` 이 빈 구간을 엽니다."""
    assert _citations(path) == []
