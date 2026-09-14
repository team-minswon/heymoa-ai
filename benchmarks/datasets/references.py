"""색인에 붙은 사람 참조 항목을 세션별로 읽습니다. 회의 분석 놓침률의 분모입니다.

**참조가 없는 데이터셋은 0 건이 아니라 해당 없음입니다.** 0 건으로 읽으면 놓친 것이 없는 회의와
참조를 안 적은 회의가 같아집니다. 요약이 없는 회의도 같은 이유로 뺍니다.
"""

import json
from dataclasses import dataclass
from pathlib import Path

from benchmarks.datasets.card import DatasetCard
from benchmarks.datasets.validate import index_path

__all__ = ["References", "load_references"]

_SECTIONS = {"abstract": "overview", "actions": "action_items", "decisions": "decisions"}
"""색인의 참조 절과 우리 회의 분석 섹션의 대응입니다. AMI `abstractive` 층의 세 절입니다."""


@dataclass(frozen=True, slots=True)
class References:
    """회의 하나에 사람이 적은 참조 항목입니다."""

    session_id: str
    items: dict[str, tuple[str, ...]]
    """섹션 키 → 참조 문장입니다."""


def load_references(card: DatasetCard, *, root: Path) -> dict[str, References] | None:
    """세션 id → 참조 항목입니다. 색인에 참조 절이 하나도 없으면 해당 없음입니다."""
    index = index_path(card, root=root)
    if not index.is_file():
        return None
    rows = [json.loads(line) for line in index.read_text(encoding="utf-8").splitlines() if line]
    if not any(key in row for row in rows for key in _SECTIONS):
        return None
    return {
        str(row["unit_id"]): References(
            str(row["unit_id"]),
            {section: tuple(row.get(key, ())) for key, section in _SECTIONS.items()},
        )
        for row in rows
        if row.get("has_summary")
    }
