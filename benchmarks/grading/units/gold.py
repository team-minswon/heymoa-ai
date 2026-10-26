"""데이터셋 store 에 붙은 내용 단위 정답을 읽습니다. 어느 버전인지는 카드의 `- gold:` 줄이 정합니다."""

import re
from dataclasses import dataclass
from pathlib import Path

from benchmarks.datasets.card import load_card
from benchmarks.grading.models.families import Family

__all__ = ["Gold", "GoldRow", "load_gold"]

_VERSION = re.compile(r"^- gold: (\S+)", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class GoldRow:
    unit_id: str
    source: Family
    weight: str
    kind: str
    content: str
    final_state: str
    agreed: bool | None
    """다른 계열 목록에도 담기거나 일부 담긴 단위입니다. 주 지표는 이것만 셉니다."""

    @property
    def is_core(self) -> bool:
        return self.weight == "core"


@dataclass(frozen=True, slots=True)
class Gold:
    version: str
    by_meeting: dict[str, tuple[GoldRow, ...]]


def load_gold(dataset: str, datasets: Path) -> Gold | None:
    """정답 버전과 회의마다의 단위입니다. 카드에 정답 버전이 없으면 None 이고, 정답 대조를 건너뜁니다.

    Raises:
        FileNotFoundError: 카드는 버전을 적었는데 store 에 그 정답이 없습니다. 받지 않은 것입니다.
    """
    found = _VERSION.search(load_card(dataset, root=datasets).description)
    if found is None:
        return None
    import pyarrow.parquet as parquet

    path = datasets / "store" / dataset / "gold" / found.group(1) / "units.parquet"
    if not path.is_file():
        raise FileNotFoundError(f"정답이 없습니다: {path}. storage fetch --dataset 으로 받습니다")
    by_meeting: dict[str, list[GoldRow]] = {}
    for row in parquet.read_table(path).to_pylist():
        by_meeting.setdefault(row["session_id"], []).append(
            GoldRow(
                row["unit_id"],
                Family(row["source"]),
                row["weight"],
                row["kind"],
                row["content"],
                row["final_state"],
                row["agreed"],
            )
        )
    return Gold(found.group(1), {meeting: tuple(rows) for meeting, rows in by_meeting.items()})
