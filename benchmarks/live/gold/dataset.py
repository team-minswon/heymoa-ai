"""원천 회의 데이터셋의 부분 집합에 정답을 붙여 튜닝·보류 두 데이터셋으로 씁니다.

실행기는 store 데이터셋에서 케이스를 골라 읽지 못해(`load_sessions`) 분할마다 카드를 따로 둡니다. 분할은
회의 시리즈 단위입니다 — AMI 의 `ES2002a`~`d` 는 같은 팀의 연속 회의라 두 셋에 걸치면 보류 셋이 튜닝을
미리 본 셈이 됩니다.
"""

import json
import math
import random
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from benchmarks.datasets.card import load_card
from benchmarks.datasets.fingerprint import body_sha_of, load_index_rows
from benchmarks.datasets.loading import TranscriptSession
from benchmarks.grading.models.families import Family
from benchmarks.live.gold.agreement import MeetingGold

__all__ = ["GoldRelease", "Split", "series_of", "split_by_series", "write_gold_datasets"]

_SERIES = re.compile(r"^(.*\d)[a-z]$")


@dataclass(frozen=True, slots=True)
class GoldRelease:
    """카드 설명에 남길 정답 버전의 내력입니다."""

    version: str
    families: str
    prompts: str
    reason: str


@dataclass(frozen=True, slots=True)
class Split:
    seed: int
    holdout_share: float


def series_of(session_id: str) -> str:
    """`ES2002a` → `ES2002`. 끝 글자가 없는 회의(`IB4001`)는 혼자 한 시리즈입니다."""
    found = _SERIES.match(session_id)
    return found.group(1) if found else session_id


def split_by_series(session_ids: Iterable[str], split: Split) -> dict[str, str]:
    """회의 → `tune`·`holdout` 입니다. 시리즈를 시드로 섞어 앞에서 보류 몫만큼 고릅니다."""
    ids = sorted(session_ids)
    series = sorted({series_of(session_id) for session_id in ids})
    random.Random(split.seed).shuffle(series)  # noqa: S311 — 재현 가능한 분할이지 암호가 아닙니다
    held = set(series[: math.ceil(len(series) * split.holdout_share)])
    return {sid: "holdout" if series_of(sid) in held else "tune" for sid in ids}


def write_gold_datasets(
    root: Path,
    source: str,
    golds: Sequence[MeetingGold],
    sessions: Mapping[str, TranscriptSession],
    release: GoldRelease,
    split: Split,
    prefix: str = "ami-en",
) -> tuple[str, ...]:
    """정답을 만든 회의(실패한 회의 빼고)를 분할마다 카드·색인·store·정답으로 씁니다. 쓴 이름을 돌려줍니다.

    `prefix` 는 `<원천>-<언어>` 입니다. 이름의 언어 조각이 카드의 `language` 줄이 됩니다.
    """
    usable = [gold for gold in golds if not gold.failed]
    parts = split_by_series((gold.session_id for gold in usable), split)
    names = []
    for part in ("tune", "holdout"):
        chosen = [gold for gold in usable if parts[gold.session_id] == part]
        if not chosen:
            continue
        name = f"{prefix}-live-gold-{part}-{len(chosen)}"
        renamed = {g.session_id: _renamed(sessions[g.session_id], name) for g in chosen}
        _write_store(root / "store" / name, renamed.values(), chosen, release.version)
        _write_index(root, source, name, renamed, part)
        _write_card(root, source, name, chosen, release, split, part, prefix.rsplit("-", 1)[-1])
        names.append(name)
    return tuple(names)


def _renamed(session: TranscriptSession, name: str) -> TranscriptSession:
    return session.model_copy(update={"dataset": name})


def _write_store(
    folder: Path, sessions: Iterable[TranscriptSession], golds: Sequence[MeetingGold], version: str
) -> None:
    import pyarrow as arrow
    import pyarrow.parquet as parquet

    rows = [session.model_dump(mode="json") for session in sessions]
    lines = [line | {"session_id": row["session_id"]} for row in rows for line in row["utterances"]]
    folder.mkdir(parents=True, exist_ok=True)
    parquet.write_table(
        arrow.Table.from_pylist(
            [{k: v for k, v in row.items() if k != "utterances"} for row in rows]
        ),
        folder / "sessions.parquet",
    )
    parquet.write_table(arrow.Table.from_pylist(lines), folder / "utterances.parquet")
    gold = folder / "gold" / version
    gold.mkdir(parents=True, exist_ok=True)
    parquet.write_table(arrow.Table.from_pylist(_unit_rows(golds)), gold / "units.parquet")


def _unit_rows(golds: Sequence[MeetingGold]) -> list[dict[str, Any]]:
    return [
        {
            "session_id": gold.session_id,
            "unit_id": f"{gold.session_id}-{unit.source.value}-{n}",
            "source": unit.source.value,
            "weight": unit.weight,
            "kind": unit.kind,
            "content": unit.text,
            "sequences": list(unit.sequences),
            "final_state": unit.final_state,
            "agreed": agreed,
        }
        for gold in golds
        for n, (unit, agreed) in enumerate(zip(gold.units, gold.agreed, strict=True), 1)
    ]


def _write_index(
    root: Path, source: str, name: str, sessions: Mapping[str, TranscriptSession], part: str
) -> None:
    rows = load_index_rows(load_card(source, root=root), root=root)
    folder = root / "index" / name
    folder.mkdir(parents=True, exist_ok=True)
    unit = next((root / "index" / source).glob("*.jsonl")).name
    written = [
        rows[sid] | {"body_sha": body_sha_of(session), "split": part}
        for sid, session in sorted(sessions.items())
    ]
    (folder / unit).write_text(
        "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in written),
        encoding="utf-8",
    )


def _write_card(
    root: Path,
    source: str,
    name: str,
    golds: Sequence[MeetingGold],
    release: GoldRelease,
    split: Split,
    part: str,
    language: str,
) -> None:
    card = yaml.safe_load((root / "cards" / f"{source}.yaml").read_text(encoding="utf-8"))
    ceilings = {family: [g.ceiling(family) for g in golds] for family in Family}
    ceiling = " · ".join(
        f"{family.value} {sum(c for c, _ in parts) / max(sum(n for _, n in parts), 1):.2f}"
        for family, parts in ceilings.items()
    )
    card |= {
        "name": name,
        "size": len(golds),
        "tier": "silver",
        "fetch": f"`uv run python -m benchmarks storage fetch --dataset {name} <지문>` 으로 받습니다. "
        "지문은 `storage upload-dataset` 이 출력합니다",
        "description": (
            f"`{source}` 의 회의 {len(golds)}개에 두 계열이 뽑은 내용 단위 정답을 붙였습니다(APP-1300).\n"
            + (
                "화자는 채널 문자이고 겹친 발화의 끝 시각이 밀려 있어, 내용 처리 성능으로만 읽습니다.\n"
                if source.startswith("ami")
                else ""
            )
            + f"- language: {language}\n"
            f"- gold: {release.version} (`gold/{release.version}/units.parquet`)\n"
            f"- gold_families: {release.families}\n"
            f"- gold_prompts: {release.prompts}\n"
            f"- gold_reason: {release.reason}\n"
            f"- ceiling: {ceiling}\n"
            f"- split: {part}, 시리즈 단위, seed {split.seed}, holdout_share {split.holdout_share}\n"
            f"- out_of_range_units: {sum(g.out_of_range for g in golds)}\n"
        ),
    }
    (root / "cards" / f"{name}.yaml").write_text(
        yaml.safe_dump(card, allow_unicode=True, sort_keys=True), encoding="utf-8"
    )
