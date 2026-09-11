"""heymoa-ontology 데이터셋을 표준 카드와 색인으로 옮깁니다.

**`curated/` 에는 본문 텍스트가 없고 구조만 있습니다.** 그래서 카드와 색인은 본문 없이
만들어집니다. `store/` 는 외부 공개 데이터 중 ontology `raw/` 에 텍스트가 추적된 넷만 만듭니다 —
운영 DB 에서 뽑은 것은 본문을 받는 길을 정하지 않았습니다.

원본 frontmatter 의 필드가 어디로 가는지입니다.

| 원본 | 카드 |
|---|---|
| `name` `unit` `tier` `license` `redistributable` | 같은 이름 |
| `n` | `size` |
| `built_from` | `source` 문장. 출처도 이것으로 정합니다 |
| `built_by` | `collected_by` |
| 나머지 전부(`source` 포함) | `description` |
| — | `visibility` 는 `redistributable`, `access`·`fetch` 는 출처가 정합니다. `format` 은 늘 `parquet` |

ontology 의 `source` 를 출처로 안 쓰는 이유는 `server-items-*` 에서 틀렸기 때문입니다 —
`external` 인데 `built_from` 이 운영 DB 테이블입니다.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Mapping
from pathlib import Path

import pyarrow.parquet as parquet
import yaml

from benchmarks.datasets.card import Access, DatasetCard, Format, Visibility, load_card
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.validate import index_path, require_matches
from scripts.migration.store import write_rows, write_sessions

__all__ = ["migrate"]

ONTOLOGY_COMMIT = "4e2f86a"
"""구조를 옮겨 온 ontology 커밋입니다. 같은 이름이 언제 받아도 같은 표본이려면 고정입니다."""

_TEXT_IN_ONTOLOGY = frozenset(
    {
        "elitr-cs-queries-1170",
        "elitr-en-queries-2482",
        "hf-meetingbank-sessions-100",
        "qmsum-specific-queries-1576",
    }
)
"""외부 공개 데이터 중 ontology `raw/` 에 본문 텍스트가 추적된 것입니다. 파일을 열어 확인했습니다."""

_AI_HUB = "aihub-sessions-8872"

_UNIT_FILTERS: Mapping[str, Callable[[dict[str, object]], bool]] = {
    "meetings-retraction-cases-60": lambda row: row.get("p") == 2,
}
"""카드의 크기가 파일의 일부만 셀 때입니다.

번복 케이스는 `labels.jsonl` 에 1차 라벨(`p=1`)과 2차 판정(`p=2`)이 섞여 있고, 카드는 2차만 셉니다.
"""


def _keep_all(_row: dict[str, object]) -> bool:
    return True


_MAPPED = frozenset(
    {"name", "unit", "n", "tier", "license", "redistributable", "built_from", "built_by"}
)


def migrate(source: Path, *, out: Path) -> tuple[str, ...]:
    """ontology 데이터셋 전부를 `out` 의 카드와 색인으로 옮기고 검증기로 확인합니다.

    Raises:
        ValueError: 카드의 크기와 맞는 파일을 못 찾았습니다. 조용히 첫 파일을 고르지 않습니다.
        MismatchError: 옮긴 카드가 실물과 다릅니다.
    """
    names = []
    for folder in _datasets(source):
        meta = _frontmatter(folder / "README.md")
        card = _card(meta)
        _write_card(card, out)
        _write_index(card, _index_rows(folder, card), out)
        _write_store(folder, card, meta, out)
        require_matches(load_card(card.name, root=out), root=out)
        names.append(card.name)
    return tuple(names)


def _datasets(source: Path) -> tuple[Path, ...]:
    root = source / "datasets"
    return tuple(
        sorted(
            path
            for path in root.iterdir()
            if (path / "README.md").is_file() and path.name != "schemas"
        )
    )


def _frontmatter(readme: Path) -> dict[str, object]:
    head, _, _ = readme.read_text(encoding="utf-8").removeprefix("---\n").partition("\n---\n")
    loaded = yaml.safe_load(head)
    if not isinstance(loaded, dict):
        raise ValueError(f"frontmatter 가 없습니다: {readme}")
    return loaded


def _card(meta: Mapping[str, object]) -> DatasetCard:
    name = str(meta["name"])
    redistributable = bool(meta["redistributable"])
    return DatasetCard(
        name=name,
        unit=str(meta["unit"]),
        size=int(str(meta["n"])),
        visibility=Visibility.FULL if redistributable else Visibility.STRUCTURE_ONLY,
        access=Access.PUBLIC if name == _AI_HUB else Access.INTERNAL,
        redistributable=redistributable,
        fetch=_fetch(name, meta),
        format=Format.PARQUET,
        tier=str(meta["tier"]),
        license=str(meta["license"]),
        source=_source(meta),
        collected_by=str(meta.get("built_by") or "heymoa-ontology 적재"),
        description=_description(meta),
    )


def _built_from(meta: Mapping[str, object]) -> list[str]:
    value = meta["built_from"]
    return [str(item) for item in value] if isinstance(value, list) else [str(value)]


def _is_production(meta: Mapping[str, object]) -> bool:
    return any(item.startswith("public.") for item in _built_from(meta))


def _fetch(name: str, meta: Mapping[str, object]) -> str:
    structure = (
        f"구조는 heymoa-ontology `{ONTOLOGY_COMMIT}` 의 `datasets/{name}/curated/` 에 있습니다."
    )
    if _is_production(meta):
        return f"본문은 운영 RDS `heymoa-postgres` 에 있고 이 레포에서 받는 길은 아직 정하지 않았습니다. {structure}"
    if name in _TEXT_IN_ONTOLOGY:
        return (
            f"heymoa-ontology 를 받아 `{ONTOLOGY_COMMIT}` 로 checkout 한 뒤 "
            f"`datasets/{name}/raw/` 에서 `datasets/store/{name}/` 를 만듭니다."
        )
    if name == _AI_HUB:
        return f"AI Hub 에 가입한 뒤 직접 받습니다. {structure}"
    return f"본문 위치를 확인하지 못했습니다. {structure}"


def _source(meta: Mapping[str, object]) -> str:
    if _is_production(meta):
        origin = "우리 운영 DB 에서 뽑았습니다"
    elif meta.get("source") == "external":
        origin = "외부 공개 데이터입니다"
    else:
        origin = "우리가 만들었습니다"
    return f"{origin}. 원천: {', '.join(_built_from(meta))}"


def _description(meta: Mapping[str, object]) -> str:
    lines = ["heymoa-ontology 카드에서 받는 자리가 없어 옮긴 값입니다."]
    for key in sorted(set(meta) - _MAPPED):
        value = meta[key]
        shown = (
            value
            if isinstance(value, str | int | float | bool)
            else json.dumps(value, ensure_ascii=False)
        )
        lines.append(f"- {key}: {shown}")
    return "\n".join(lines) + "\n"


def _index_rows(folder: Path, card: DatasetCard) -> list[dict[str, object]]:
    """카드의 크기와 고유 `unit_id` 수가 맞는 파일로 색인을 만듭니다. 한 줄이 단위 하나입니다."""
    keep = _UNIT_FILTERS.get(card.name, _keep_all)
    for path in sorted((folder / "curated").iterdir()):
        rows = [row for row in _rows(path) if keep(row)]
        grouped: defaultdict[str, list[dict[str, object]]] = defaultdict(list)
        for row in rows:
            grouped[str(row["unit_id"])].append(row)
        if len(grouped) == card.size:
            return [_index_row(unit_id, grouped[unit_id]) for unit_id in sorted(grouped)]
    raise ValueError(
        f"{card.name}: 고유 unit_id 수가 카드의 크기 {card.size} 와 맞는 파일이 없습니다"
    )


def _rows(path: Path) -> list[dict[str, object]]:
    if path.suffix == ".parquet":
        return list(parquet.read_table(path).to_pylist())
    if path.suffix == ".jsonl":
        text = path.read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return []


def _index_row(unit_id: str, rows: list[dict[str, object]]) -> dict[str, object]:
    """단위 하나의 식별자와 줄 수, 그 줄들의 지문입니다. 본문을 싣지 않습니다."""
    digest = hashlib.sha256()
    for row in sorted(
        json.dumps(row, ensure_ascii=False, sort_keys=True, default=str) for row in rows
    ):
        digest.update(row.encode())
    return {"unit_id": unit_id, "rows": len(rows), "content_sha": digest.hexdigest()}


def _write_store(folder: Path, card: DatasetCard, meta: Mapping[str, object], out: Path) -> None:
    """ontology `raw/` 에 텍스트가 추적된 외부 데이터의 본문을 씁니다. 나머지는 건너뜁니다."""
    if card.name not in _TEXT_IN_ONTOLOGY:
        return
    store = out / "store" / card.name
    raw = folder / "raw"
    if card.unit == "session":
        write_sessions(_sessions_from_raw(raw / "utterances.parquet", card, meta), store)
        return
    for source in sorted(raw.iterdir()):
        write_rows(source, store)


def _sessions_from_raw(
    path: Path, card: DatasetCard, meta: Mapping[str, object]
) -> tuple[TranscriptSession, ...]:
    """ontology 발화 줄을 세션으로 묶습니다.

    원본에 시각이 없어 `finalized_after_ms` 는 0 입니다. `restore.to_transcript` 는 이 값을 순서에만
    쓰고 지속 시간을 재지 않습니다. 화자가 있으면 이름인지 모르므로 `LABELED` 이지 `NAMED` 가
    아닙니다.
    """
    grouped: defaultdict[str, list[dict[str, object]]] = defaultdict(list)
    for row in _rows(path):
        grouped[str(row["session"])].append(row)
    return tuple(
        _session_of(session_id, grouped[session_id], card, meta) for session_id in sorted(grouped)
    )


def _session_of(
    session_id: str, rows: list[dict[str, object]], card: DatasetCard, meta: Mapping[str, object]
) -> TranscriptSession:
    ordered = sorted(rows, key=lambda row: int(str(row["line_no"])))
    return TranscriptSession.model_validate(
        {
            "session_id": session_id,
            "dataset": card.name,
            "meeting_type": str(meta["register"]),
            "speaker_state": "LABELED" if any(row.get("speaker") for row in ordered) else "NONE",
            "participants": [],
            "utterances": [
                {
                    "sequence": sequence,
                    "speaker": row.get("speaker") or None,
                    "text": row["text"],
                    "finalized_after_ms": 0,
                }
                for sequence, row in enumerate(ordered, start=1)
            ],
        }
    )


def _write_card(card: DatasetCard, out: Path) -> None:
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


def _write_index(card: DatasetCard, rows: list[dict[str, object]], out: Path) -> None:
    path = index_path(card, root=out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )


_ONE_LINE = 10_000
"""yaml 이 긴 문장을 80자에서 접지 않게 합니다. 접어도 값은 같지만 사람이 읽기 어렵습니다."""


class _CardDumper(yaml.SafeDumper):
    """여러 줄 문자열을 손으로 쓴 카드처럼 `|` 블록으로 냅니다."""


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_CardDumper.add_representer(str, _represent_str)
