"""정답 대조 층을 가짜 두 계열로 돌려 봅니다. 구독 호출은 하지 않습니다."""

import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.restore import segment_id_of
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.grading.models.families import Family
from benchmarks.grading.units.cover import Cover
from benchmarks.grading.units.gold import GoldRow, load_gold
from benchmarks.grading.units.matching import MatchPrompts, match_meeting
from benchmarks.report.measures.unit_metrics import unit_measures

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


def test_카드에_정답_버전이_없으면_정답_대조를_건너뛴다(tmp_path: Path) -> None:
    (tmp_path / "cards").mkdir()
    card = Path("datasets/cards/general-live-ko-30.yaml")
    (tmp_path / "cards" / card.name).write_bytes(card.read_bytes())

    assert load_gold("general-live-ko-30", tmp_path) is None


def _units_folder(tmp_path: Path, missing: int) -> ExperimentFolder:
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
