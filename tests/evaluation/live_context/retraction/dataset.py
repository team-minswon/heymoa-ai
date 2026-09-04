"""평가 셋을 경로 env 에서 읽습니다. 없으면 건너뛰지 않고 실패합니다."""

import json
import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from tests.replay.session import Utterance

__all__ = [
    "ADJUDICATED_PASS",
    "POSITIVE_ACT",
    "ROOT_ENV",
    "Case",
    "RetractionDataset",
    "RetractionEvalError",
    "Session",
    "load_retraction_dataset",
]

ROOT_ENV = "APP539_RETRACTION_EVAL_ROOT"
POSITIVE_ACT = "RETRACT"
ADJUDICATED_PASS = 2
"""라벨 판(`p`) 중 판정이 끝난 것입니다. 1 은 codex 1차라 케이스로 안 씁니다."""


class RetractionEvalError(RuntimeError):
    """평가 셋이 없거나 비어 있습니다. 조용히 초록이 되면 아무도 안 잰 것을 잰 줄 압니다."""


@dataclass(frozen=True, slots=True)
class Case:
    """라벨이 붙은 발화 하나입니다. `links_to` 는 이 발화가 가리키는 앞 발화의 sequence 입니다."""

    session: str
    sequence: int
    act: str
    links_to: int
    ambiguous: bool

    @property
    def positive(self) -> bool:
        return self.act == POSITIVE_ACT


@dataclass(frozen=True, slots=True)
class Session:
    session: str
    utterances: tuple[Utterance, ...]


@dataclass(frozen=True, slots=True)
class RetractionDataset:
    root: Path
    sessions: tuple[Session, ...]
    cases: tuple[Case, ...]


def load_retraction_dataset(env: Mapping[str, str] = os.environ) -> RetractionDataset:
    root = env.get(ROOT_ENV)
    if not root:
        raise RetractionEvalError(
            f"{ROOT_ENV} 가 필요합니다. heymoa-ontology 의 데이터셋 폴더입니다"
        )
    path = Path(root)
    sessions = tuple(_session(row) for row in _rows(path / "raw" / "sessions.jsonl"))
    cases = tuple(
        _case(row)
        for row in _rows(path / "curated" / "labels.jsonl")
        if row.get("p") == ADJUDICATED_PASS
    )
    if not sessions or not cases:
        raise RetractionEvalError(f"{path} 에 세션이나 판정된 라벨이 없습니다")
    return RetractionDataset(path, sessions, cases)


def _rows(path: Path) -> Iterator[dict[str, object]]:
    if not path.exists():
        raise RetractionEvalError(f"{path} 가 없습니다")
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                assert isinstance(row, dict)
                yield row


def _session(row: dict[str, object]) -> Session:
    utterances = row["utterances"]
    assert isinstance(utterances, list)
    return Session(
        str(row["session"]),
        tuple(
            Utterance(text=str(item["text"]), finalized_after_ms=int(item["finalized_after_ms"]))
            for item in utterances
        ),
    )


def _case(row: dict[str, object]) -> Case:
    return Case(
        session=str(row["session"]),
        sequence=int(str(row["seq"])),
        act=str(row["act"]),
        links_to=int(str(row["links_to"])),
        ambiguous=bool(row.get("ambiguous", False)),
    )
