"""데이터셋 카드와 색인을 파일로 씁니다. 원본이 무엇이든 같은 모양으로 냅니다."""

import json
from pathlib import Path

import yaml

from benchmarks.datasets.card import DatasetCard
from benchmarks.datasets.validate import index_path

__all__ = ["write_card", "write_index"]

_ONE_LINE = 10_000
"""yaml 이 긴 문장을 80자에서 접지 않게 합니다. 접어도 값은 같지만 사람이 읽기 어렵습니다."""


def write_card(card: DatasetCard, out: Path) -> None:
    """`out/cards/<이름>.yaml` 에 카드를 씁니다."""
    path = out / "cards" / f"{card.name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.dump(
            card.model_dump(mode="json"),
            Dumper=_CardDumper,
            allow_unicode=True,
            sort_keys=False,
            width=_ONE_LINE,
        ),
        encoding="utf-8",
    )


def write_index(card: DatasetCard, rows: list[dict[str, object]], out: Path) -> None:
    """카드의 단위가 정한 자리에 색인을 한 줄에 하나씩 씁니다."""
    path = index_path(card, root=out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


class _CardDumper(yaml.SafeDumper):
    """여러 줄 문자열을 손으로 쓴 카드처럼 `|` 블록으로 냅니다."""


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_CardDumper.add_representer(str, _represent_str)
