"""heymoa-ontology 데이터셋을 표준 카드와 색인으로 옮깁니다.

**`curated/` 에는 본문 텍스트가 없고 구조만 있습니다.** 그래서 카드와 색인은 본문 없이
만들어집니다. `store/` 에는 원본에 있는 것을 전부 씁니다 — `raw/` 는 이 기계에 있을 때만 오고,
운영 DB 에서 뽑은 원본은 ontology git 에 없습니다. 카드의 받는 길은 그와 별개로 미정입니다.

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
import shutil
from collections import defaultdict
from collections.abc import Callable, Mapping
from pathlib import Path

import pyarrow.parquet as parquet
import yaml

from benchmarks.datasets.card import Access, DatasetCard, Format, Visibility, load_card
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.datasets.validate import require_matches
from scripts.migration.catalog import with_body_shas, write_card, write_index
from scripts.migration.store import write_qrels, write_rows, write_sessions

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
        ValueError: 옮길 데이터셋이 하나도 없거나, 카드의 크기와 맞는 파일을 못 찾았습니다. 원본
            위치가 틀린 것을 성공으로 끝내지 않고, 조용히 첫 파일을 고르지 않습니다.
        MismatchError: 옮긴 카드가 실물과 다릅니다.
    """
    folders = _datasets(source)
    if not folders:
        raise ValueError(
            f"{source}: 옮길 데이터셋이 없습니다. heymoa-ontology 체크아웃을 가리킵니다"
        )
    names = []
    for folder in folders:
        meta = _frontmatter(folder / "README.md")
        card = _card(meta)
        sessions = _sessions_from_raw(folder / "raw", card, meta)
        write_card(card, out)
        write_index(card, with_body_shas(_index_rows(folder, card), sessions), out)
        _write_store(folder, card, sessions, out)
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


def _write_store(
    folder: Path, card: DatasetCard, sessions: tuple[TranscriptSession, ...], out: Path
) -> None:
    """원본에 있는 것을 전부 `store/<이름>/` 에 씁니다.

    `curated/`·`raw/` 는 모양 그대로 parquet 으로, qrels 는 `qrels.parquet` 으로 옮기고, 원본 발화로
    묶은 세션이 있으면 `load_sessions` 가 읽는 세션 모양으로도 씁니다.

    다시 돌리면 그 데이터셋의 store 를 지우고 새로 씁니다. 옛 배치의 파일이 남아 섞이면 무엇을
    읽었는지 모르게 됩니다.
    """
    store = out / "store" / card.name
    shutil.rmtree(store, ignore_errors=True)
    for part in ("curated", "raw"):
        for source in sorted((folder / part).glob("*")):
            if source.suffix in {".parquet", ".jsonl"}:
                write_rows(source, store / part)
    qrels = sorted((folder / "qrels").glob("*.qrels"))
    if len(qrels) > 1:
        raise ValueError(
            f"{folder.name}: qrels 가 {len(qrels)} 개입니다. `qrels.parquet` 하나에 못 담습니다"
        )
    for source in qrels:
        write_qrels(source, store)
    if sessions:
        write_sessions(sessions, store)


def _sessions_from_raw(
    raw: Path, card: DatasetCard, meta: Mapping[str, object]
) -> tuple[TranscriptSession, ...]:
    """원본 발화를 세션으로 묶습니다. 발화 텍스트가 없으면 빈 튜플입니다.

    원본마다 키가 다릅니다 — 세션은 `session` 이나 `session_id`, 순서는 `line_no` 나 `sequence`
    입니다. **원본 번호는 `source_sequence` 로 남깁니다.** qrels·라벨이 그 번호로 발화를 가리키는데,
    원본 세션이 발췌라 전사 좌표 `sequence`(1 부터 연속)와 다릅니다. 원본에 끝 시각(`ended_at_ms`)이 있으면 그것을 쓰고 없으면 0 입니다. 화자가 있어도
    이름인지 모르므로 `LABELED` 이지 `NAMED` 가 아닙니다.
    """
    nested = raw / "sessions.jsonl"
    if nested.is_file():
        return tuple(
            _session_of(str(row["session"]), _nested_lines(row), card, meta)
            for row in _rows(nested)
        )
    flat = raw / "utterances.parquet"
    if not flat.is_file():
        return ()
    grouped: defaultdict[str, list[dict[str, object]]] = defaultdict(list)
    for row in _rows(flat):
        if row.get("text"):
            grouped[str(row.get("session_id") or row.get("session"))].append(row)
    return tuple(
        _session_of(session_id, grouped[session_id], card, meta) for session_id in sorted(grouped)
    )


def _nested_lines(row: Mapping[str, object]) -> list[dict[str, object]]:
    lines = row.get("utterances")
    return (
        [line for line in lines if isinstance(line, dict) and line.get("text")]
        if isinstance(lines, list)
        else []
    )


def _session_of(
    session_id: str, rows: list[dict[str, object]], card: DatasetCard, meta: Mapping[str, object]
) -> TranscriptSession:
    ordered = sorted(rows, key=_line_number)
    if len({_line_number(row) for row in ordered}) != len(ordered):
        raise ValueError(f"{card.name}/{session_id}: 원본 발화 번호가 겹칩니다")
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
                    "finalized_after_ms": _ended_at(row),
                    "source_sequence": _line_number(row),
                }
                for sequence, row in enumerate(ordered, start=1)
            ],
        }
    )


def _line_number(row: Mapping[str, object]) -> int:
    return int(str(row.get("line_no", row.get("sequence"))))


def _ended_at(row: Mapping[str, object]) -> int:
    """원본의 끝 시각입니다. 없으면 0 이고, 순서에만 쓰입니다."""
    value = row.get("ended_at_ms", row.get("finalized_after_ms"))
    return max(int(str(value)), 0) if value is not None else 0
