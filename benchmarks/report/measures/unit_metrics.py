"""정답 대조(`units.jsonl`)에서 실시간 주 지표를 셉니다.

판정 빠짐이 하나라도 있으면 값을 비우고 사유를 적습니다 — 빠진 판정을 분모에서 빼면 값이 부풉니다.
천장 대비는 카드의 `- ceiling:` 줄(두 계열 일치도 평균)로 나눈 값입니다.
"""

import json
import re
from pathlib import Path
from typing import Any

from benchmarks.datasets.card import load_card
from benchmarks.experiment.recording import ExperimentFolder
from benchmarks.report.measures.measure import Measure, ratio

__all__ = ["unit_measures"]

_LAYER = 2
"""spec 「판정의 세 층」의 판정자 층입니다."""

_CEILING = re.compile(r"^- ceiling: (.+)$", re.MULTILINE)
_FAMILY_CEILING = re.compile(r"\w+ ([0-9.]+)")


def unit_measures(directory: ExperimentFolder, dataset: str, datasets: Path) -> tuple[Measure, ...]:
    """정답 대조를 한 폴더만 셉니다. 정답이 없는 실행과 비교할 때 행이 한쪽에만 서지 않게 합니다."""
    if not directory.units.is_file():
        return ()
    lines = [json.loads(line) for line in directory.units.read_text("utf-8").splitlines() if line]
    missing = sum(row["missing"] for row in lines)
    rows = [row for row in lines if "error" not in row]
    reason = f"판정 빠짐 {missing}건이라 이 회차를 판정하지 않습니다" if missing else ""
    core = ratio(_sum(rows, "core_covered"), _sum(rows, "core_total"))
    ceiling = _ceiling(dataset, datasets)
    measures = (
        ("핵심 회수율", core, _sum(rows, "core_total")),
        (
            "전체 회수율",
            ratio(_sum(rows, "all_covered"), _sum(rows, "all_total")),
            _sum(rows, "all_total"),
        ),
        (
            "핵심 회수율(천장 대비)",
            None if core is None or not ceiling else core / ceiling,
            _sum(rows, "core_total"),
        ),
        (
            "핵심 일부 담김",
            ratio(_sum(rows, "core_partial"), _sum(rows, "core_total")),
            _sum(rows, "core_total"),
        ),
        (
            "틀린 명제 비율",
            ratio(_sum(rows, "wrong"), _sum(rows, "proposals")),
            _sum(rows, "proposals"),
        ),
        (
            "종류 일치",
            ratio(_sum(rows, "kind_match"), _sum(rows, "kind_judged")),
            _sum(rows, "kind_judged"),
        ),
    )
    return tuple(
        Measure(name, _LAYER, "회의", None if missing else value, valid, missing, reason)
        for name, value, valid in measures
    )


def _sum(rows: list[dict[str, Any]], key: str) -> int:
    return sum(int(row[key]) for row in rows)


def _ceiling(dataset: str, datasets: Path) -> float | None:
    found = _CEILING.search(load_card(dataset, root=datasets).description)
    if found is None:
        return None
    values = [float(value) for value in _FAMILY_CEILING.findall(found.group(1))]
    return sum(values) / len(values) if values else None
