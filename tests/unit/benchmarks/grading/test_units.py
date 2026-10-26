"""정답 대조 층을 가짜 두 계열로 돌려 봅니다. 구독 호출은 하지 않습니다."""

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.models.families import Family
from benchmarks.grading.units.cover import Cover, judge_cover
from benchmarks.grading.units.gold import Gold, GoldRow, load_gold
from benchmarks.grading.units.layer import match_folder_units
from benchmarks.grading.units.matching import MatchPrompts, match_meeting
from benchmarks.live.gold.agreement import MeetingGold
from benchmarks.live.gold.dataset import GoldRelease, Split, write_gold_datasets
from benchmarks.live.gold.units import GoldUnit
from benchmarks.report.measures.unit_metrics import unit_measures
from tests.unit.benchmarks.live.test_gold import _datasets, _session

PROMPTS = MatchPrompts("cover", "faith")
SESSION = TranscriptSession.model_validate(
    {
        "session_id": "ES2002a",
        "dataset": "gold",
        "meeting_type": "scenario",
        "speaker_state": "LABELED",
        "participants": ["A"],
        "utterances": [
            {"sequence": n, "speaker": "A", "text": f"line {n}", "finalized_after_ms": n}
            for n in range(1, 6)
        ],
    }
)


def _gold(unit_id: str, source: Family, content: str, kind: str = "DECISION") -> GoldRow:
    return GoldRow(unit_id, source, "core", kind, content, "standing", agreed=True)


def _head(
    content: str, kind: str = "DECISION", sequences: tuple[int, ...] = (2,)
) -> dict[str, Any]:
    return {
        "id": content,
        "kind": kind,
        "content": content,
        "close_reason": None,
        "citations": [
            {"segment_id": str(segment_id_of("ES2002a", n)), "role": "SUPPORTS"} for n in sequences
        ],
    }


class FakeFamilies:
    def __init__(self, cover: dict[Family, str], faith: dict[Family, str | None]) -> None:
        self.cover = cover
        self.faith = faith
        self.cover_calls: list[tuple[Family, str]] = []

    async def ask(self, family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        if system == "cover":
            units = [line.split(" ", 1) for line in human.split("UNITS:\n", 1)[1].splitlines()]
            self.cover_calls.extend((family, text) for _, text in units)
            return {
                "covers": [
                    {"u": u, "verdict": self.cover[family], "rows": ["R1"]} for u, _ in units
                ]
            }
        if self.faith[family] is None:
            return None
        labels = schema["properties"]["faiths"]["items"]["properties"]["r"]["enum"]
        return {"faiths": [{"r": label, "verdict": self.faith[family]} for label in labels]}


async def test_한_계열의_단위는_다른_계열이_원장에서_찾는다() -> None:
    fake = FakeFamilies(dict.fromkeys(Family, "covered"), dict.fromkeys(Family, "faithful"))
    gold = [_gold("s1", Family.SOL, "sol unit"), _gold("n1", Family.SONNET, "sonnet unit")]

    await match_meeting(fake.ask, PROMPTS, [_head("x")], SESSION, gold)

    assert sorted(fake.cover_calls) == [(Family.SOL, "sonnet unit"), (Family.SONNET, "sol unit")]


@pytest.mark.parametrize(
    ("sol", "sonnet", "wrong"),
    [
        ("distorted", "fabricated", True),
        ("distorted", "faithful", False),
        ("faithful", "faithful", False),
    ],
)
async def test_틀린_명제는_두_계열이_모두_뒤틀림_지어냄으로_볼_때만이다(
    sol: str, sonnet: str, wrong: bool
) -> None:
    fake = FakeFamilies(dict.fromkeys(Family, "covered"), {Family.SOL: sol, Family.SONNET: sonnet})

    _, (faith,) = await match_meeting(fake.ask, PROMPTS, [_head("x")], SESSION, [])

    assert faith.is_wrong is wrong


async def test_한_계열이_명제_판정을_빠뜨리면_틀림이_아니라_빠짐이다() -> None:
    fake = FakeFamilies(
        dict.fromkeys(Family, "covered"), {Family.SOL: "distorted", Family.SONNET: None}
    )

    _, (faith,) = await match_meeting(fake.ask, PROMPTS, [_head("x")], SESSION, [])

    assert (faith.is_missing, faith.is_wrong) == (True, False)


async def test_담긴_단위는_기댄_기록의_종류와_대조한다() -> None:
    fake = FakeFamilies(dict.fromkeys(Family, "covered"), dict.fromkeys(Family, "faithful"))
    gold = [_gold("s1", Family.SOL, "u", kind="ACTION_ITEM")]

    (unit,), _ = await match_meeting(
        fake.ask, PROMPTS, [_head("x", kind="DECISION")], SESSION, gold
    )

    assert (unit.verdict, unit.kind_match) == (Cover.COVERED, False)


async def test_기록에_없는_줄을_기댄_담김은_종류를_판정하지_않는다() -> None:
    """판정자가 원장 밖 줄 번호를 대도 다른 명제의 종류와 맞대지 않습니다."""

    class OutOfRange(FakeFamilies):
        async def ask(self, family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
            got = await super().ask(family, system, human, schema)
            if system == "cover":
                return {"covers": [item | {"rows": ["R0"]} for item in got["covers"]]}
            return got

    fake = OutOfRange(dict.fromkeys(Family, "covered"), dict.fromkeys(Family, "faithful"))
    gold = [_gold("s1", Family.SOL, "u", kind="DECISION")]
    heads = [_head("x", kind="ACTION_ITEM"), _head("y", kind="DECISION")]

    (unit,), _ = await match_meeting(fake.ask, PROMPTS, heads, SESSION, gold)

    assert unit.kind_match is None


def _written_gold(root: Path) -> str:
    """두 계열 일치도가 sol 1/1 · sonnet 1/2 인 정답 데이터셋을 쓰고 이름을 돌려줍니다."""

    def unit(source: Family) -> GoldUnit:
        return GoldUnit(source, "u", "DECISION", "core", "standing", (1,))

    gold = MeetingGold(
        "EN2001a",
        (unit(Family.SOL), unit(Family.SONNET), unit(Family.SONNET)),
        (True, True, False),
        0,
        failed=False,
    )
    (name,) = write_gold_datasets(
        _datasets(root),
        "ami-meetings-171",
        [gold],
        {"EN2001a": _session("EN2001a")},
        GoldRelease("gold-v1", "", "", ""),
        Split(0, 0.0),
    )
    return name


def test_정답_데이터셋이_카드에_적은_정답_버전을_대조_층이_읽는다(tmp_path: Path) -> None:
    """카드의 버전 줄 모양이 어긋나면 대조 층이 정답이 없다고 보고 조용히 건너뜁니다."""
    name = _written_gold(tmp_path)

    loaded = load_gold(name, tmp_path)

    assert loaded is not None and loaded.version == "gold-v1"


def test_천장_대비는_정답_카드에_쓴_두_계열_일치도의_평균으로_나눈다(tmp_path: Path) -> None:
    name = _written_gold(tmp_path)
    folder = _units_folder(tmp_path / "run", 0)

    measures = unit_measures(folder, name, tmp_path)

    assert {m.name: m.value for m in measures}["핵심 회수율(천장 대비)"] == pytest.approx(1.0)


def test_카드에_정답_버전이_없으면_정답_대조를_건너뛴다(tmp_path: Path) -> None:
    (tmp_path / "cards").mkdir()
    card = Path("datasets/cards/general-live-ko-30.yaml")
    (tmp_path / "cards" / card.name).write_bytes(card.read_bytes())

    assert load_gold("general-live-ko-30", tmp_path) is None


def _units_folder(tmp_path: Path, missing: int) -> ExperimentFolder:
    tmp_path.mkdir(parents=True, exist_ok=True)
    folder = ExperimentFolder(tmp_path)
    row = {
        "core_covered": 3,
        "core_partial": 1,
        "core_total": 4,
        "all_covered": 5,
        "all_total": 8,
        "wrong": 1,
        "proposals": 10,
        "kind_match": 2,
        "kind_judged": 3,
        "missing": missing,
    }
    folder.units.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return folder


def test_판정_빠짐이_없으면_핵심_회수율을_낸다(tmp_path: Path) -> None:
    measures = unit_measures(_units_folder(tmp_path, 0), "general-live-ko-30", Path("datasets"))

    assert {m.name: m.value for m in measures}["핵심 회수율"] == 0.75


def test_판정_빠짐이_있으면_회차의_값을_비운다(tmp_path: Path) -> None:
    measures = unit_measures(_units_folder(tmp_path, 1), "general-live-ko-30", Path("datasets"))

    assert all(m.value is None for m in measures)


async def test_같은_단위를_두_번_판정하면_첫_판정을_쓴다() -> None:
    async def twice(family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        return {
            "covers": [
                {"u": "U1", "verdict": "absent", "rows": []},
                {"u": "U1", "verdict": "covered", "rows": ["R1"]},
            ]
        }

    (answer,) = await judge_cover(twice, Family.SOL, "cover", ["(DECISION) x"], ["x"])

    assert answer is not None and answer.verdict is Cover.ABSENT


async def test_판정자_답의_모양이_틀린_회의는_빠짐으로_남고_다른_회의는_대조한다(
    tmp_path: Path,
) -> None:
    fake = FakeFamilies(dict.fromkeys(Family, "covered"), dict.fromkeys(Family, "faithful"))

    async def broken(family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        """대조 층은 실제 지시문을 실으므로 지시문 대신 스키마로 과제를 가립니다."""
        if "broken unit" in human:
            return {"covers": [{"u": "U1"}]}
        task = "cover" if "covers" in schema["properties"] else "faith"
        return await fake.ask(family, task, human, schema)

    gold = Gold(
        "gold-v1",
        {
            "ES2002a": (_gold("s1", Family.SOL, "broken unit"),),
            "ES2003a": (_gold("s2", Family.SOL, "fine unit"),),
        },
    )
    rows = [
        {"condition": "c", "case_id": case, "batches": [{"proposals": [_head("x")]}]}
        for case in ("ES2002a", "ES2003a")
    ]
    cases = {"ES2002a": SESSION, "ES2003a": SESSION}

    outcome = await match_folder_units(tmp_path, gold, rows, cases, broken)

    print((tmp_path / "units.jsonl").read_text())
    assert (outcome.meetings, outcome.missing) == (2, 1)


def test_판정_실패_행이_있어도_보고서는_멈추지_않고_값을_비운다(tmp_path: Path) -> None:
    folder = ExperimentFolder(tmp_path)
    folder.units.write_text(json.dumps({"case_id": "m1", "error": "KeyError", "missing": 2}) + "\n")

    measures = unit_measures(folder, "general-live-ko-30", Path("datasets"))

    assert all(m.value is None for m in measures)


async def test_정답_일치_판정이_빠진_단위는_대조의_빠짐으로_센다(tmp_path: Path) -> None:
    fake = FakeFamilies(dict.fromkeys(Family, "covered"), dict.fromkeys(Family, "faithful"))
    undecided = GoldRow("s1", Family.SOL, "core", "DECISION", "u", "standing", agreed=None)

    async def ask(family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        task = "cover" if "covers" in schema["properties"] else "faith"
        return await fake.ask(family, task, human, schema)

    outcome = await match_folder_units(
        tmp_path,
        Gold("gold-v1", {"ES2002a": (undecided,)}),
        [{"condition": "c", "case_id": "ES2002a", "batches": [{"proposals": [_head("x")]}]}],
        {"ES2002a": SESSION},
        ask,
    )

    assert outcome.missing == 1


async def test_충실도_근거는_인용마다_앞_맥락만_싣고_사이_발화는_싣지_않는다() -> None:
    seen: list[str] = []

    async def ask(family: Family, system: str, human: str, schema: dict[str, Any]) -> Any:
        seen.append(human)
        return None

    await match_meeting(ask, PROMPTS, [_head("x", sequences=(1, 5))], SESSION, [])

    assert "2 line 2" not in seen[0]
