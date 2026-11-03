"""LangGraph checkpoint 저장기. 공식 표 · 버전 형식 · 직렬화를 그대로 쓰고, I/O 만 DB 경계 위에서 합니다.

공식 저장기와 같은 데이터를 읽고 써서 서로 바꿔 끼울 수 있습니다. 인스턴스 잠금은 없습니다 — LangGraph 가
한 실행의 `aput` 을 차례로 부르고, `aput_writes` 는 키에 task 가 들어 있어 동시에 써도 겹치지 않습니다.
같은 thread 의 두 턴은 server 의 409 와 턴 잠금이 막습니다.

연결은 쿼리 동안만 쥡니다. 쓰기는 직렬화를 첫 쿼리 전에 하고(연결은 첫 쿼리 때 빌립니다), 읽기는 바이트만
가져온 뒤 연결을 돌려주고 나서 해석합니다.
"""

from collections.abc import AsyncIterator, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any

import anyio
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_serializable_checkpoint_metadata,
)
from langgraph.checkpoint.postgres.base import BasePostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.serde.types import TASKS, _DeltaSnapshot
from sqlalchemy import ColumnElement, Select, Text, bindparam, delete, func, select, tuple_
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Session

from heymoa.domain.value_objects.approval import ApprovalDecision
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.checkpoints.link_fence import require_link_owner
from heymoa.infrastructure.persistence.checkpoints.records import (
    CheckpointBlobRecord,
    CheckpointRecord,
    CheckpointWriteRecord,
)
from heymoa.infrastructure.persistence.checkpoints.turn_fence import (
    delete_checkpoint_owner,
    require_checkpoint_owner,
)
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner

__all__ = ["PgCheckpointSaver"]

_STATE_TYPES = (ApprovalDecision,)
"""채팅 state 에 들어가는 우리 타입입니다. 메시지 · `Interrupt` 는 LangGraph 가 이미 허용합니다.

여기 없는 타입은 되읽을 때 원래 값(문자열 · dict)으로 떨어집니다. state 에 새 타입을 넣으면 여기 더합니다.
"""

_BLOB_KEYS = ("thread_id", "checkpoint_ns", "channel", "version", "type", "blob")
_WRITE_KEYS = (
    "thread_id",
    "checkpoint_ns",
    "checkpoint_id",
    "task_id",
    "task_path",
    "idx",
    "channel",
    "type",
    "blob",
)
_WRITE_KEY = ["thread_id", "checkpoint_ns", "checkpoint_id", "task_id", "idx"]


@dataclass
class _Stored:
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


@component
class PgCheckpointSaver(BaseDao, BasePostgresSaver):
    def __init__(self, database: Annotated[TransactionRunner, Inject]) -> None:
        BasePostgresSaver.__init__(
            self, serde=JsonPlusSerializer(allowed_msgpack_modules=_STATE_TYPES)
        )
        self.database = database

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        stored = await self._load_one(config)
        if stored is None:
            return None
        return await anyio.to_thread.run_sync(self._to_tuple, stored)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,  # noqa: A002
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        for stored in await self._load_many(config, filter, before, limit):
            yield await anyio.to_thread.run_sync(self._to_tuple, stored)

    @transactional()
    def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        conf = config["configurable"]
        thread_id, ns = conf["thread_id"], conf["checkpoint_ns"]
        require_checkpoint_owner(thread_id)
        require_link_owner(conf)
        copy, blobs = self._split_blobs(thread_id, ns, checkpoint, new_versions)
        session = current_session()
        if blobs:
            rows = [dict(zip(_BLOB_KEYS, blob, strict=True)) for blob in blobs]
            session.execute(insert(CheckpointBlobRecord).values(rows).on_conflict_do_nothing())
        statement = insert(CheckpointRecord).values(
            thread_id=thread_id,
            checkpoint_ns=ns,
            checkpoint_id=checkpoint["id"],
            parent_checkpoint_id=conf.get("checkpoint_id"),
            checkpoint=copy,
            attributes=get_serializable_checkpoint_metadata(config, metadata),
        )
        excluded = statement.excluded
        session.execute(
            statement.on_conflict_do_update(
                index_elements=["thread_id", "checkpoint_ns", "checkpoint_id"],
                set_={"checkpoint": excluded["checkpoint"], "metadata": excluded["metadata"]},
            )
        )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    @transactional()
    def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        conf = config["configurable"]
        require_checkpoint_owner(conf["thread_id"])
        require_link_owner(conf)
        dumped = self._dump_writes(
            conf["thread_id"],
            conf["checkpoint_ns"],
            conf["checkpoint_id"],
            task_id,
            task_path,
            writes,
        )
        if not dumped:
            return
        rows = [dict(zip(_WRITE_KEYS, write, strict=True)) for write in dumped]
        statement = insert(CheckpointWriteRecord).values(rows)
        if all(channel in WRITES_IDX_MAP for channel, _ in writes):
            upsert = statement.on_conflict_do_update(
                index_elements=_WRITE_KEY,
                set_={
                    "channel": statement.excluded.channel,
                    "type": statement.excluded.type,
                    "blob": statement.excluded.blob,
                },
            )
            current_session().execute(upsert)
        else:
            current_session().execute(statement.on_conflict_do_nothing(index_elements=_WRITE_KEY))

    @transactional()
    def adelete_thread(self, thread_id: str) -> None:
        delete_checkpoint_owner(thread_id)
        for record in (CheckpointRecord, CheckpointBlobRecord, CheckpointWriteRecord):
            current_session().execute(delete(record).where(record.thread_id == str(thread_id)))

    @transactional(READ_ONLY)
    def _load_one(self, config: RunnableConfig) -> _Stored | None:
        conf = config["configurable"]
        statement = select(CheckpointRecord).where(
            CheckpointRecord.thread_id == conf["thread_id"],
            CheckpointRecord.checkpoint_ns == conf.get("checkpoint_ns", ""),
        )
        if checkpoint_id := get_checkpoint_id(config):
            statement = statement.where(CheckpointRecord.checkpoint_id == checkpoint_id)
        else:
            statement = statement.order_by(CheckpointRecord.checkpoint_id.desc()).limit(1)
        session = current_session()
        record = session.scalars(statement).first()
        return _read_all(session, [record])[0] if record else None

    @transactional(READ_ONLY)
    def _load_many(
        self,
        config: RunnableConfig | None,
        metadata: dict[str, Any] | None,
        before: RunnableConfig | None,
        limit: int | None,
    ) -> list[_Stored]:
        session = current_session()
        records = session.scalars(_listing(config, metadata, before, limit)).all()
        return _read_all(session, records)

    def _split_blobs(
        self, thread_id: str, ns: str, checkpoint: Checkpoint, new_versions: ChannelVersions
    ) -> tuple[dict[str, Any], list[tuple[Any, ...]]]:
        """단순 값은 checkpoint JSONB 에 두고 나머지는 blob 으로 직렬화합니다(공식 저장기와 같은 규칙)."""
        copy: dict[str, Any] = {**checkpoint, "channel_values": dict(checkpoint["channel_values"])}
        values: dict[str, Any] = {}
        for channel, value in checkpoint["channel_values"].items():
            if isinstance(value, _DeltaSnapshot):
                values[channel] = copy["channel_values"].pop(channel)
                copy["channel_values"][channel] = True
            elif value is not None and not isinstance(value, (str, int, float, bool)):
                values[channel] = copy["channel_values"].pop(channel)
        versions = {channel: v for channel, v in new_versions.items() if channel in values}
        return copy, self._dump_blobs(thread_id, ns, values, versions)

    def _to_tuple(self, stored: _Stored) -> CheckpointTuple:
        checkpoint = stored.checkpoint
        blobs = list(stored.blobs)
        if stored.sends:
            self._migrate_pending_sends(stored.sends, checkpoint, blobs)  # type: ignore[arg-type]
        conf = {"thread_id": stored.thread_id, "checkpoint_ns": stored.checkpoint_ns}
        return CheckpointTuple(
            {"configurable": {**conf, "checkpoint_id": stored.checkpoint_id}},
            {
                **checkpoint,  # type: ignore[typeddict-item]
                "channel_values": {
                    **(checkpoint.get("channel_values") or {}),
                    **self._load_blobs(blobs),
                },
            },
            stored.metadata,  # type: ignore[arg-type]
            (
                {"configurable": {**conf, "checkpoint_id": stored.parent_checkpoint_id}}
                if stored.parent_checkpoint_id
                else None
            ),
            self._load_writes(stored.writes),
        )


def _listing(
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


def _read_all(session: Session, records: Sequence[CheckpointRecord]) -> list[_Stored]:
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


def _stored(record: CheckpointRecord) -> _Stored:
    checkpoint = dict(record.checkpoint)
    checkpoint["channel_versions"] = dict(checkpoint.get("channel_versions") or {})
    return _Stored(
        record.thread_id,
        record.checkpoint_ns,
        record.checkpoint_id,
        record.parent_checkpoint_id,
        checkpoint,
        record.attributes,
    )


def _blobs_by_key(
    session: Session, stored: list[_Stored]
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
    session: Session, stored: list[_Stored]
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
    session: Session, stored: list[_Stored]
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
