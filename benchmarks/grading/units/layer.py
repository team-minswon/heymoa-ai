"""정답이 있는 실시간 실행을 회의마다 정답 대조하고 `units.jsonl` 에 한 줄씩 남깁니다.

주 지표는 두 계열이 일치한 단위(`agreed`, 상대 목록에 담김·일부 담김)만 세고, 한쪽만 낸 단위까지 센 값은 `broad_` 로 따로 둡니다.
판정 빠짐이 하나라도 있으면 그 회차의 값을 판정하지 않습니다 — 빠진 판정을 분모에서 빼면 값이 부풉니다.
"""

import asyncio
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.experiment.recording import ExperimentFolder, Row
from benchmarks.grading.models.families import Ask
from benchmarks.grading.models.rubric import judge_resources
from benchmarks.grading.units.cover import Cover
from benchmarks.grading.units.gold import Gold
from benchmarks.grading.units.matching import FaithVerdict, MatchPrompts, UnitVerdict, match_meeting
from heymoa.domain.value_objects.language import Language

__all__ = ["UnitsOutcome", "match_folder_units"]


@dataclass(frozen=True, slots=True)
class UnitsOutcome:
    gold_version: str
    meetings: int
    missing: int


async def match_folder_units(
    folder: Path,
    gold: Gold,
    rows: Iterable[Row],
    cases: Mapping[str, TranscriptSession],
    ask: Ask,
) -> UnitsOutcome:
    """정답이 있는 회의마다 대조합니다. 한 회의의 실패는 그 회의의 판정 빠짐으로 남고 다음 회의로 갑니다."""
    folder_units = ExperimentFolder(folder).units
    folder_units.unlink(missing_ok=True)
    prompts = _prompts()
    targets = [row for row in rows if row["case_id"] in gold.by_meeting]
    lines = await asyncio.gather(
        *(_match_row(ask, prompts, row, cases[row["case_id"]], gold) for row in targets)
    )
    folder_units.write_text(
        "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8"
    )
    return UnitsOutcome(gold.version, len(lines), sum(line["missing"] for line in lines))


async def _match_row(
    ask: Ask, prompts: MatchPrompts, row: Row, session: TranscriptSession, gold: Gold
) -> dict[str, Any]:
    units = gold.by_meeting[row["case_id"]]
    try:
        verdicts, faiths = await match_meeting(ask, prompts, _heads(row), session, units)
    except Exception as error:  # noqa: BLE001 — 판정자 답의 모양이 틀린 회의는 빠짐으로 셉니다
        return {
            "condition": row["condition"],
            "case_id": row["case_id"],
            "gold_version": gold.version,
            "error": type(error).__name__,
            "missing": len(units) or 1,
        }
    return _summary(row, gold.version, verdicts, faiths)


def _prompts() -> MatchPrompts:
    folder = judge_resources(Language.EN) / "units"
    return MatchPrompts(
        (folder / "cover.md").read_text("utf-8"), (folder / "faith.md").read_text("utf-8")
    )


def _heads(row: Row) -> list[dict[str, Any]]:
    batches = row.get("batches") or []
    return list(batches[-1]["proposals"]) if batches else []


def _summary(
    row: Row, version: str, units: tuple[UnitVerdict, ...], faiths: tuple[FaithVerdict, ...]
) -> dict[str, Any]:
    agreed = [u for u in units if u.gold.agreed]
    return {
        "condition": row["condition"],
        "case_id": row["case_id"],
        "gold_version": version,
        **_recall("core_", [u for u in agreed if u.gold.is_core]),
        **_recall("all_", agreed),
        **_recall("broad_core_", [u for u in units if u.gold.is_core]),
        "wrong": sum(1 for f in faiths if f.is_wrong),
        "proposals": len(faiths),
        "kind_match": sum(1 for u in agreed if u.kind_match),
        "kind_judged": sum(1 for u in agreed if u.kind_match is not None),
        # 정답 생성의 교차 판정이 빠진 단위도 이 회차의 빠짐입니다. 분모에서 조용히 빠지면 값이 부풉니다.
        "missing": sum(1 for u in units if u.verdict is None or u.gold.agreed is None)
        + sum(1 for f in faiths if f.is_missing),
    }


def _recall(prefix: str, units: list[UnitVerdict]) -> dict[str, int]:
    return {
        f"{prefix}covered": sum(1 for u in units if u.verdict is Cover.COVERED),
        f"{prefix}partial": sum(1 for u in units if u.verdict is Cover.PARTIAL),
        f"{prefix}total": len(units),
    }
