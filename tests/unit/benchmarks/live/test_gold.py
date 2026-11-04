"""내용 단위 정답 생성을 가짜 두 계열로 돌려 봅니다. 구독 호출은 하지 않습니다."""

from pathlib import Path
from typing import Any

import pyarrow.parquet as parquet
import pytest

from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import TranscriptSession, load_sessions
from benchmarks.grading.models.families import Family
from benchmarks.live.gold.agreement import GoldPrompts, MeetingGold, build_meeting_gold
from benchmarks.live.gold.dataset import (
    GoldRelease,
    Split,
    series_of,
    split_by_series,
    write_gold_datasets,
)
from benchmarks.live.gold.units import GoldUnit, extract_units

PROMPTS = GoldPrompts("extract", "cover")


def _session(session_id: str = "ES2002a", lines: int = 3) -> TranscriptSession:
    return TranscriptSession.model_validate(
        {
            "session_id": session_id,
            "dataset": "ami-meetings-171",
            "meeting_type": "scenario",
            "speaker_state": "LABELED",
            "participants": ["A", "B"],
            "utterances": [
                {"sequence": n, "speaker": "A", "text": f"line {n}", "finalized_after_ms": n * 1000}
                for n in range(1, lines + 1)
            ],
        }
    )


def _unit(text: str, lines: list[int], weight: str = "core") -> dict[str, Any]:
    return {
        "text": text,
        "kind": "DECISION",
        "weight": weight,
        "final_state": "standing",
        "lines": lines,
    }


class FakeFamilies:
    """계열마다 정해 둔 단위를 내고, 대조는 `covered` 로 줄 단위 문장 집합을 받습니다."""

    def __init__(
        self, units: dict[Family, list[dict[str, Any]]], covered: dict[Family, set[str]]
    ) -> None:
        self.units = units
        self.covered = covered
        self.calls: list[tuple[Family, str, str]] = []

    async def ask(self, family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        self.calls.append((family, system, human))
        if system == "extract":
            return {"units": self.units[family]} if self.units.get(family) is not None else None
        units = [line.split(" ", 1) for line in human.split("UNITS:\n", 1)[1].splitlines()]
        return {
            "covers": [
                {
                    "u": u,
                    "verdict": "covered" if text in self.covered[family] else "absent",
                    "rows": [],
                }
                for u, text in units
            ]
        }


async def test_근거_줄이_회의_밖인_단위는_버리고_센다() -> None:
    fake = FakeFamilies({Family.SOL: [_unit("a", [1]), _unit("b", [9]), _unit("c", [])]}, {})

    extraction = await extract_units(fake.ask, Family.SOL, "extract", _session())

    assert (len(extraction.units), extraction.out_of_range) == (1, 2)


async def test_다른_계열_목록에_담긴_단위만_일치로_센다() -> None:
    fake = FakeFamilies(
        {Family.SOL: [_unit("a", [1]), _unit("b", [2])], Family.SONNET: [_unit("c", [3])]},
        {Family.SONNET: {"a"}, Family.SOL: set()},
    )

    gold = await build_meeting_gold(fake.ask, PROMPTS, _session())

    assert gold.agreed == (True, False, False)


async def test_한_계열의_단위는_다른_계열이_판정한다() -> None:
    fake = FakeFamilies(
        {Family.SOL: [_unit("sol unit", [1])], Family.SONNET: [_unit("sonnet unit", [3])]},
        {Family.SONNET: set(), Family.SOL: set()},
    )

    await build_meeting_gold(fake.ask, PROMPTS, _session())

    judged = {
        human.split("UNITS:\n", 1)[1]: f for f, system, human in fake.calls if system == "cover"
    }
    assert judged == {"U1 sol unit": Family.SONNET, "U1 sonnet unit": Family.SOL}


async def test_한_계열이_답하지_않으면_그_회의는_실패다() -> None:
    fake = FakeFamilies({Family.SOL: [_unit("a", [1])]}, {})

    gold = await build_meeting_gold(fake.ask, PROMPTS, _session())

    assert gold.failed


@pytest.mark.parametrize(("session_id", "series"), [("ES2002a", "ES2002"), ("IB4001", "IB4001")])
def test_시리즈는_끝_글자를_뗀_회의_id다(session_id: str, series: str) -> None:
    assert series_of(session_id) == series


def test_같은_시리즈는_한_분할에만_든다() -> None:
    ids = [f"{s}{c}" for s in ("ES2002", "ES2003", "IS1000", "TS3003") for c in "abcd"]

    parts = split_by_series(ids, Split(seed=7, holdout_share=0.5))

    assert all(len({parts[f"{s}{c}"] for c in "abcd"}) == 1 for s in ("ES2002", "ES2003"))


def test_시드가_같으면_분할이_같다() -> None:
    ids = [f"ES200{n}a" for n in range(10)]

    assert split_by_series(ids, Split(7, 0.3)) == split_by_series(ids, Split(7, 0.3))


def _gold(session_id: str) -> MeetingGold:
    return MeetingGold(session_id, (), (), 0, failed=False)


def _datasets(root: Path) -> Path:
    repo = Path("datasets")
    (root / "cards").mkdir(parents=True)
    card = repo / "cards" / "ami-meetings-171.yaml"
    (root / "cards" / card.name).write_bytes(card.read_bytes())
    (root / "index" / "ami-meetings-171").mkdir(parents=True)
    index = repo / "index" / "ami-meetings-171" / "meeting.jsonl"
    (root / "index" / "ami-meetings-171" / "meeting.jsonl").write_bytes(index.read_bytes())
    return root


def test_쓴_정답_데이터셋을_로더가_그대로_읽는다(tmp_path: Path) -> None:
    root = _datasets(tmp_path)
    session = _session("EN2001a")

    (name,) = write_gold_datasets(
        root,
        "ami-meetings-171",
        [_gold("EN2001a")],
        {"EN2001a": session},
        GoldRelease("gold-v1", "sol · sonnet", "extract · cover", "첫 버전"),
        Split(seed=0, holdout_share=0.0),
    )

    loaded = load_sessions(load_card(name, root=root), root=root)
    assert [s.utterances for s in loaded.sessions] == [session.utterances]


def test_실패한_회의는_정답_데이터셋에서_뺀다(tmp_path: Path) -> None:
    root = _datasets(tmp_path)
    failed = MeetingGold("EN2002a", (), (), 0, failed=True)

    names = write_gold_datasets(
        root,
        "ami-meetings-171",
        [_gold("EN2001a"), failed],
        {"EN2001a": _session("EN2001a"), "EN2002a": _session("EN2002a")},
        GoldRelease("gold-v1", "", "", ""),
        Split(0, 0.0),
    )

    assert names == ("ami-en-live-gold-tune-1",)


def test_앞머리를_주면_그_이름과_언어로_카드를_쓴다(tmp_path: Path) -> None:
    root = _datasets(tmp_path)

    (name,) = write_gold_datasets(
        root,
        "ami-meetings-171",
        [_gold("EN2001a")],
        {"EN2001a": _session("EN2001a")},
        GoldRelease("gold-v1", "", "", ""),
        Split(0, 0.0),
        "ops-ko",
    )

    assert (name, "- language: ko" in load_card(name, root=root).description) == (
        "ops-ko-live-gold-tune-1",
        True,
    )


def test_정답_단위는_버전_폴더에_계열과_일치를_담아_쓴다(tmp_path: Path) -> None:
    root = _datasets(tmp_path)
    unit = GoldUnit(Family.SOL, "a", "DECISION", "core", "standing", (1,))
    gold = MeetingGold("EN2001a", (unit,), (True,), 0, failed=False)

    (name,) = write_gold_datasets(
        root,
        "ami-meetings-171",
        [gold],
        {"EN2001a": _session("EN2001a")},
        GoldRelease("gold-v1", "", "", ""),
        Split(0, 0.0),
    )

    rows = parquet.read_table(root / "store" / name / "gold" / "gold-v1" / "units.parquet")
    assert rows.to_pylist()[0] | {"sequences": None} == {
        "session_id": "EN2001a",
        "unit_id": "EN2001a-sol-1",
        "source": "sol",
        "weight": "core",
        "kind": "DECISION",
        "content": "a",
        "sequences": None,
        "final_state": "standing",
        "agreed": True,
    }


async def test_상대_목록에_일부_담긴_단위도_일치로_센다() -> None:
    fake = FakeFamilies({Family.SOL: [_unit("a", [1])], Family.SONNET: [_unit("c", [3])]}, {})
    fake.covered = {Family.SONNET: set(), Family.SOL: set()}
    original = fake.ask

    async def partial(family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        got = await original(family, system, human, schema)
        if system == "cover":
            return {"covers": [c | {"verdict": "partial"} for c in got["covers"]]}
        return got

    gold = await build_meeting_gold(partial, PROMPTS, _session())

    assert gold.agreed == (True, True)
