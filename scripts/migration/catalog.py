"""데이터셋 카드와 색인을 파일로 씁니다. 원본이 무엇이든 같은 모양으로 냅니다."""

import json
from collections.abc import Sequence
from pathlib import Path

import yaml

from benchmarks.datasets.card import DatasetCard, Format, load_card
from benchmarks.datasets.fingerprint import body_sha_of
from benchmarks.datasets.loading import TranscriptSession, load_store_sessions
from benchmarks.datasets.validate import index_path, load_index

__all__ = ["backfill_body_shas", "with_body_shas", "write_card", "write_index"]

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


def with_body_shas(
    rows: Sequence[dict[str, object]], sessions: Sequence[TranscriptSession]
) -> list[dict[str, object]]:
    """`unit_id` 가 세션 id 와 같은 행에 그 세션의 `body_sha` 를 붙입니다. 나머지 필드는 그대로입니다.

    발화가 없어 세션이 없는 단위나, 단위가 세션이 아닌 색인(질의·발화 단위)의 행은 그대로 둡니다.
    """
    shas = {session.session_id: body_sha_of(session) for session in sessions}
    return [
        row | {"body_sha": shas[str(row["unit_id"])]} if str(row.get("unit_id")) in shas else row
        for row in rows
    ]


def backfill_body_shas(store: Path, *, out: Path) -> dict[str, int | None]:
    """커밋된 parquet 색인마다 `store` 에 있는 세션 본문으로 `body_sha` 를 채웁니다.

    Args:
        store: 본문이 든 `store/` 폴더입니다. 워크트리가 아닌 체크아웃의 것을 가리킬 수 있습니다.
        out: 카드와 색인이 든 `datasets/` 입니다.

    Returns:
        카드마다 `body_sha` 를 붙인 행 수입니다. 그 카드의 세션 본문이 `store` 에 없으면 `None` 이고
        색인을 건드리지 않습니다.
    """
    filled: dict[str, int | None] = {}
    for path in sorted((out / "cards").glob("*.yaml")):
        card = load_card(path.stem, root=out)
        if card.format is not Format.PARQUET or not index_path(card, root=out).is_file():
            continue
        folder = store / card.name
        if not (folder / "sessions.parquet").is_file():
            filled[card.name] = None
            continue
        rows = with_body_shas(list(load_index(card, root=out)), load_store_sessions(folder))
        write_index(card, rows, out)
        filled[card.name] = sum("body_sha" in row for row in rows)
    return filled


class _CardDumper(yaml.SafeDumper):
    """여러 줄 문자열을 손으로 쓴 카드처럼 `|` 블록으로 냅니다."""


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_CardDumper.add_representer(str, _represent_str)
