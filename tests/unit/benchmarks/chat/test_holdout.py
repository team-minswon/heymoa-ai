"""보류 셋 `synthetic-holdout-cases-40` 이 로더·색인·규칙 층이 읽는 모양 그대로인지입니다.

보류 셋은 합본에 들지 않아 `test_pool.py` 가 보지 않습니다. 실패를 보고 기대를 고치지 않는 셋이라, 모양이 틀린
채로 들어가면 고칠 기회가 실험 뒤에야 옵니다.
"""

import json
from pathlib import Path

import pytest

from benchmarks.chat.cases import load_cases
from benchmarks.chat.expectations import load_expectations
from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import find_stale_sample_cases, load_index_rows
from benchmarks.datasets.validate import problems_of
from tests.paths import DATASETS

NAME = "synthetic-holdout-cases-40"
_SAMPLES = DATASETS / "samples" / NAME


def test_카드가_실물과_같다() -> None:
    assert problems_of(load_card(NAME, root=DATASETS), root=DATASETS) == ()


def test_색인이_본문_지문과_같다() -> None:
    card = load_card(NAME, root=DATASETS)

    assert find_stale_sample_cases(card, load_index_rows(card, root=DATASETS), root=DATASETS) == ()


def test_케이스_마흔이_모두_읽힌다() -> None:
    assert len(load_cases(_SAMPLES)) == 40


def test_기대값이_케이스마다_읽힌다() -> None:
    assert set(load_expectations(_SAMPLES)) == set(load_cases(_SAMPLES))


def _outside(path: Path) -> list[tuple[str, int]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [
        (note_id, citation["sequence"])
        for note_id, rows in raw.get("proposal_changes", {}).items()
        for row in rows
        for revision in row["revisions"]
        for citation in revision["citations"]
        if not 1 <= citation["sequence"] <= len(raw["note_bodies"][note_id]["transcript"])
    ]


@pytest.mark.parametrize("path", sorted(_SAMPLES.glob("*.json")), ids=lambda p: p.stem)
def test_명제_인용은_그_회의_전사_안을_가리킨다(path: Path) -> None:
    """인용 sequence 가 전사 밖이면 `proposal_open` 이 빈 구간을 엽니다."""
    assert _outside(path) == []
