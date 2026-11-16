"""저장된 checkpoint 를 읽는 질의입니다. 역직렬화와 트랜잭션은 `checkpoint_saver.py` 가 갖습니다."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    get_checkpoint_id,
)
from langgraph.checkpoint.serde.types import TASKS
from sqlalchemy import ColumnElement, Select, Text, bindparam, func, select, tuple_
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session

from heymoa.infrastructure.persistence.checkpoints.records import (
    CheckpointBlobRecord,
    CheckpointRecord,
    CheckpointWriteRecord,
)

__all__ = ["StoredCheckpoint", "build_listing", "read_stored"]


@dataclass
class StoredCheckpoint:
    """읽은 행 그대로입니다. 역직렬화는 연결을 돌려준 뒤에 합니다."""

    thread_id: str
    checkpoint_ns: str
    checkpoint_id: str
    parent_checkpoint_id: str | None
    checkpoint: dict[str, Any]
    metadata: dict[str, Any]
    blobs: list[tuple[bytes, bytes, bytes | None]] = field(default_factory=list)
    writes: list[tuple[bytes, bytes, bytes, bytes]] = field(default_factory=list)
    sends: list[tuple[bytes, bytes]] = field(default_factory=list)


def build_listing(
    config: RunnableConfig | None,
    metadata: dict[str, Any] | None,
    before: RunnableConfig | None,
    limit: int | None,
) -> Select[tuple[CheckpointRecord]]:
    statement = select(CheckpointRecord)
    if config:
        conf = config["configurable"]
        statement = statement.where(CheckpointRecord.thread_id == conf["thread_id"])
        if (ns := conf.get("checkpoint_ns")) is not None:
            statement = statement.where(CheckpointRecord.checkpoint_ns == ns)
        if checkpoint_id := get_checkpoint_id(config):
            statement = statement.where(CheckpointRecord.checkpoint_id == checkpoint_id)
    if metadata:
        statement = statement.where(CheckpointRecord.attributes.contains(metadata))
    if before is not None:
        statement = statement.where(CheckpointRecord.checkpoint_id < get_checkpoint_id(before))
    statement = statement.order_by(CheckpointRecord.checkpoint_id.desc())
    return statement.limit(limit) if limit is not None else statement


def read_stored(session: Session, records: Sequence[CheckpointRecord]) -> list[StoredCheckpoint]:
    """checkpoint 들에 딸린 blob · 쓰기 · (옛 형식이면) 보낸 task 를 바이트로 읽습니다.

    종류마다 한 번에 묶어 읽습니다. 몇 개를 읽든 질의는 셋입니다.
    """
    stored = [_stored(record) for record in records]
    if not stored:
        return stored
    blobs = _blobs_by_key(session, stored)
    writes = _writes_by_checkpoint(session, stored)
    sends = _sends_by_parent(session, stored)
    for item in stored:
        versions = item.checkpoint["channel_versions"]
        item.blobs = [
            blob
            for channel, version in versions.items()
            if (blob := blobs.get((item.thread_id, item.checkpoint_ns, channel, str(version))))
        ]
        item.writes = writes.get((item.thread_id, item.checkpoint_ns, item.checkpoint_id), [])
        if item.checkpoint.get("v", 0) < 4 and item.parent_checkpoint_id:
            item.sends = sends.get((item.thread_id, item.parent_checkpoint_id), [])
    return stored


def _stored(record: CheckpointRecord) -> StoredCheckpoint:
    checkpoint = dict(record.checkpoint)
    checkpoint["channel_versions"] = dict(checkpoint.get("channel_versions") or {})
    return StoredCheckpoint(
        record.thread_id,
        record.checkpoint_ns,
        record.checkpoint_id,
        record.parent_checkpoint_id,
        checkpoint,
        record.attributes,
    )


def _blobs_by_key(
    session: Session, stored: list[StoredCheckpoint]
) -> dict[tuple[str, str, str, str], tuple[bytes, bytes, bytes | None]]:
    keys = {
        (item.thread_id, item.checkpoint_ns, channel, str(version))
        for item in stored
        for channel, version in item.checkpoint["channel_versions"].items()
    }
    if not keys:
        return {}
    blob = CheckpointBlobRecord
    rows = session.scalars(
        select(blob).where(
            _any_of((blob.thread_id, blob.checkpoint_ns, blob.channel, blob.version), keys)
        )
    )
    return {
        (b.thread_id, b.checkpoint_ns, b.channel, b.version): (
            b.channel.encode(),
            b.type.encode(),
            b.blob,
        )
        for b in rows
    }


def _writes_by_checkpoint(
    session: Session, stored: list[StoredCheckpoint]
) -> dict[tuple[str, str, str], list[tuple[bytes, bytes, bytes, bytes]]]:
    write = CheckpointWriteRecord
    keys = {(item.thread_id, item.checkpoint_ns, item.checkpoint_id) for item in stored}
    rows = session.scalars(
        select(write)
        .where(_any_of((write.thread_id, write.checkpoint_ns, write.checkpoint_id), keys))
        .order_by(write.task_id, write.idx)
    )
    grouped: dict[tuple[str, str, str], list[tuple[bytes, bytes, bytes, bytes]]] = {}
    for w in rows:
        grouped.setdefault((w.thread_id, w.checkpoint_ns, w.checkpoint_id), []).append(
            (w.task_id.encode(), w.channel.encode(), (w.type or "").encode(), w.blob)
        )
    return grouped


def _sends_by_parent(
    session: Session, stored: list[StoredCheckpoint]
) -> dict[tuple[str, str], list[tuple[bytes, bytes]]]:
    """v4 이전 형식의 checkpoint 는 보낸 task 를 부모 checkpoint 의 쓰기로 갖습니다."""
    keys = {
        (item.thread_id, item.parent_checkpoint_id)
        for item in stored
        if item.checkpoint.get("v", 0) < 4 and item.parent_checkpoint_id
    }
    if not keys:
        return {}
    write = CheckpointWriteRecord
    rows = session.scalars(
        select(write)
        .where(_any_of((write.thread_id, write.checkpoint_id), keys), write.channel == TASKS)
        .order_by(write.task_path, write.task_id, write.idx)
    )
    grouped: dict[tuple[str, str], list[tuple[bytes, bytes]]] = {}
    for s in rows:
        grouped.setdefault((s.thread_id, s.checkpoint_id), []).append(
            ((s.type or "").encode(), s.blob)
        )
    return grouped


def _any_of(columns: Sequence[Any], keys: Iterable[tuple[Any, ...]]) -> ColumnElement[bool]:
    """키 묶음 가운데 하나와 맞는 행입니다.

    키를 열마다 배열 하나로 보내 `unnest` 로 펼칩니다. 키 수만큼 바인드 인자를 만들면 긴 이력에서 Postgres 의
    바인드 상한(65,535)을 넘습니다.
    """
    rows = list(keys)
    names = [f"key_{index}" for index in range(len(columns))]
    given = (
        func.unnest(
            *(
                bindparam(None, [row[index] for row in rows], type_=ARRAY(Text()))
                for index in range(len(columns))
            )
        )
        .table_valued(*names)
        .render_derived()
    )
    return tuple_(*columns).in_(select(*(given.c[name] for name in names)))
