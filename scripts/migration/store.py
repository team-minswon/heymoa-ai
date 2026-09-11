"""표준 `store/` 에 본문을 씁니다.

**열 이름을 여기 적지 않습니다.** 세션과 발화는 `TranscriptSession` 을 그대로 덤프해서, 읽는
쪽(`load_sessions`)과 모양이 두 벌이 되지 않게 합니다. 둘이 맞는지는 쓰고 다시 읽는 테스트가
봅니다.

`store/` 는 추적하지 않습니다. 여기서 쓴 것은 커밋되지 않습니다.
"""

import json
import shutil
from collections.abc import Sequence
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as parquet

from benchmarks.datasets.loading import TranscriptSession

__all__ = ["write_qrels", "write_rows", "write_sessions"]


def write_sessions(sessions: Sequence[TranscriptSession], folder: Path) -> None:
    """세션을 `load_sessions` 가 읽는 두 파일로 씁니다."""
    folder.mkdir(parents=True, exist_ok=True)
    heads = [session.model_dump(mode="json", exclude={"utterances"}) for session in sessions]
    lines = [
        line.model_dump(mode="json") | {"session_id": session.session_id}
        for session in sessions
        for line in session.utterances
    ]
    parquet.write_table(pa.Table.from_pylist(heads), folder / "sessions.parquet")
    parquet.write_table(pa.Table.from_pylist(lines), folder / "utterances.parquet")


def write_rows(source: Path, folder: Path) -> Path:
    """원본 파일 하나를 모양 그대로 parquet 으로 옮깁니다. parquet 은 복사하고 jsonl 은 변환합니다.

    줄마다 필드가 다르면 모든 줄의 필드를 합쳐 열로 만들고, 없는 필드는 `null` 로 채웁니다.
    첫 줄의 필드만 열로 삼으면 뒤 줄에만 있는 필드가 조용히 사라집니다.

    Raises:
        ValueError: parquet 도 jsonl 도 아닙니다.
    """
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{source.stem}.parquet"
    if source.suffix == ".parquet":
        shutil.copyfile(source, target)
    elif source.suffix == ".jsonl":
        text = source.read_text(encoding="utf-8")
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        columns = dict.fromkeys(key for row in rows for key in row)
        table = pa.Table.from_pydict(
            {column: [row.get(column) for row in rows] for column in columns}
        )
        parquet.write_table(table, target)
    else:
        raise ValueError(f"옮길 수 없는 형식입니다: {source}")
    return target


def write_qrels(source: Path, folder: Path) -> Path:
    """TREC qrels(`질의 반복 문서 관련도`)를 `qrels.parquet` 으로 옮깁니다.

    Raises:
        ValueError: 네 칸이 아닌 줄이 있거나 관련도가 정수가 아닙니다.
    """
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        cells = line.split()
        if len(cells) != 4:
            raise ValueError(f"{source}:{number}: qrels 는 네 칸입니다 — {len(cells)} 칸")
        query_id, iteration, doc_id, relevance = cells
        rows.append(
            {
                "query_id": query_id,
                "iteration": iteration,
                "doc_id": doc_id,
                "relevance": int(relevance),
            }
        )
    target = folder / "qrels.parquet"
    parquet.write_table(pa.Table.from_pylist(rows), target)
    return target
