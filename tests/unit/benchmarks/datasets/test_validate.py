import json
from pathlib import Path

import pytest

from benchmarks.datasets.card import DatasetCard, load_card
from benchmarks.datasets.validate import (
    MismatchError,
    index_path,
    problems_of,
    require_matches,
)
from tests.paths import DATASETS


def _card(**overrides: object) -> DatasetCard:
    base = {
        "name": "재는-것-3",
        "unit": "session",
        "size": 3,
        "visibility": "full",
        "access": "public",
        "redistributable": True,
        "fetch": "이 레포에 있습니다",
        "format": "json",
        "tier": "bronze",
        "license": "내부 합성",
        "source": "검사에 쓰려고 만든 것입니다",
        "collected_by": "손으로",
    }
    return DatasetCard.model_validate(base | overrides)


def _lay_out(root: Path, card: DatasetCard, rows: list[dict[str, object]]) -> None:
    index = index_path(card, root=root)
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    samples = root / "samples" / card.name
    samples.mkdir(parents=True, exist_ok=True)
    (samples / "one.json").write_text("{}", encoding="utf-8")


def test_색인_이름은_단위가_정한다() -> None:
    assert index_path(_card(), root=Path("d")).name == "sessions.jsonl"


def test_카드와_색인이_맞으면_걸리지_않는다(tmp_path: Path) -> None:
    card = _card()
    _lay_out(tmp_path, card, [{"session_id": str(n)} for n in range(3)])
    assert problems_of(card, root=tmp_path) == ()


def test_색인이_모자라면_걸린다(tmp_path: Path) -> None:
    card = _card()
    _lay_out(tmp_path, card, [{"session_id": "1"}])
    assert "색인은 1 줄" in problems_of(card, root=tmp_path)[0]


def test_색인이_아예_없으면_걸린다(tmp_path: Path) -> None:
    assert "색인이 없습니다" in problems_of(_card(), root=tmp_path)[0]


def test_식별자만_공개하는데_본문이_있으면_걸린다(tmp_path: Path) -> None:
    card = _card(visibility="structure_only", size=1)
    _lay_out(tmp_path, card, [{"session_id": "1", "text": "새어 나온 본문"}])
    assert "본문이 있습니다: text" in problems_of(card, root=tmp_path)[0]


def test_식별자만_공개해도_식별자는_괜찮다(tmp_path: Path) -> None:
    card = _card(visibility="structure_only", size=1)
    _lay_out(tmp_path, card, [{"session_id": "1", "utterance_count": 6}])
    assert problems_of(card, root=tmp_path) == ()


def test_json_인데_샘플이_없으면_걸린다(tmp_path: Path) -> None:
    card = _card(size=1)
    index = index_path(card, root=tmp_path)
    index.parent.mkdir(parents=True)
    index.write_text('{"session_id": "1"}\n', encoding="utf-8")
    assert "샘플이 없습니다" in problems_of(card, root=tmp_path)[0]


def test_parquet_은_본문이_있으면_샘플이_없어도_된다(tmp_path: Path) -> None:
    card = _card(format="parquet", size=1)
    index = index_path(card, root=tmp_path)
    index.parent.mkdir(parents=True)
    index.write_text('{"session_id": "1"}\n', encoding="utf-8")
    (tmp_path / "store" / card.name).mkdir(parents=True)
    assert problems_of(card, root=tmp_path) == ()


def test_어긋나면_멈춘다(tmp_path: Path) -> None:
    with pytest.raises(MismatchError):
        require_matches(_card(), root=tmp_path)


def test_레포의_합성_데이터셋은_실물과_맞는다() -> None:
    assert problems_of(load_card("synthetic-meetings-2", root=DATASETS), root=DATASETS) == ()
