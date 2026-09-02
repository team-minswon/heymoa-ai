"""후보와 배치를 색인하는 쪽입니다. 세 축이 읽는 것이 여기 쌓입니다."""

import json
from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import TextClause

from heymoa.application.dto.candidate_feed import FeedEvidence, FeedRevision
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.context_index import (
    ContextIndex,
    EmbeddingFill,
    EvidenceAddition,
    IndexedCandidate,
    ShortlistIndex,
    ShortlistProbe,
)
from heymoa.application.interfaces.live.errors import LiveAuthError
from heymoa.domain.value_objects.live_context import CandidateStatus
from heymoa.domain.value_objects.transcript_unit import UnitKind
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.persistence.search.embeddings import Embeddings
from heymoa.infrastructure.persistence.search.rows import CandidateIndexRecord

__all__ = ["PgContextIndex"]

_ADD_EVIDENCE = text(
    """
    UPDATE candidate_index
    SET evidence = evidence || CAST(:evidence AS jsonb),
        evidence_sequences = ARRAY(
            SELECT DISTINCT unnest(evidence_sequences || CAST(:sequences AS bigint[]))
            ORDER BY 1
        )
    WHERE candidate_id = :candidate_id AND note_id = :note_id AND revision >= :revision
      AND NOT (evidence_sequences @> CAST(:sequences AS bigint[]))
    """
)
"""`@>` 로 이미 있는 근거를 걸러 같은 커서를 두 번 소비해도 결과가 같습니다."""

_LINK_BATCH = text(
    """
    UPDATE transcript_units
    SET candidate_ids = candidate_ids || CAST(:candidate_id AS text)
    WHERE note_id = :note_id AND kind = :kind
      AND :created_sequence BETWEEN from_sequence AND to_sequence
      AND NOT (candidate_ids @> ARRAY[CAST(:candidate_id AS text)])
    """
)
"""후보를 그것이 태어난 배치에 잇습니다.

**apply 응답이 `candidateIds` 를 안 줍니다.** 서버가 매긴 정본 id 는 피드에만 있고,
`createdSequence` 가 그 후보를 낳은 구간을 가리킵니다.
"""

ABANDONED_KEY = "embedding_abandoned"
"""포기 표식입니다. 재시도 대상과 '남은 것' 셈에서 빠집니다 — **커버리지에서는 안 빠집니다.**

임베딩 없는 행은 벡터 검색에서 안 잡히므로, 포기했더라도 그 회의는 미완입니다. 커터가
전량을 다시 자르고 — 절단이 달라 그때는 통과할 수 있습니다 — 또 실패하면 CHUNK 도 같은
표식을 답니다.
"""

_PENDING_CANDIDATES = text(
    "SELECT candidate_id, content FROM candidate_index "
    "WHERE note_id = :note_id AND embedding IS NULL AND NOT metadata ? 'embedding_abandoned' "
    "ORDER BY created_sequence LIMIT :limit"
)
_PENDING_UNITS = text(
    "SELECT id, text FROM transcript_units "
    "WHERE note_id = :note_id AND embedding IS NULL AND NOT metadata ? 'embedding_abandoned' "
    "ORDER BY id LIMIT :limit"
)
_ABANDON_CANDIDATE = text(
    "UPDATE candidate_index SET metadata = metadata || :mark WHERE candidate_id = :key"
)
_ABANDON_UNIT = text("UPDATE transcript_units SET metadata = metadata || :mark WHERE id = :key")
_SAVE_CANDIDATE_EMBEDDING = text(
    "UPDATE candidate_index SET embedding = CAST(:embedding AS vector) "
    "WHERE candidate_id = :key AND content = :text"
)
"""content 가 그 사이 바뀌었으면 안 씁니다. 옛 content 의 벡터를 물면 의미 축이 거짓입니다."""
_SAVE_UNIT_EMBEDDING = text(
    "UPDATE transcript_units SET embedding = CAST(:embedding AS vector) WHERE id = :key"
)

_PENDING_EMBEDDINGS = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM candidate_index
        WHERE note_id = :note_id AND embedding IS NULL AND NOT metadata ? 'embedding_abandoned'
        UNION ALL
        SELECT 1 FROM transcript_units
        WHERE note_id = :note_id AND embedding IS NULL AND NOT metadata ? 'embedding_abandoned'
    )
    """
)
"""이 회의에 임베딩이 아직 없는 행이 남았나입니다."""

_MEASURE = text(
    """
    WITH nearest AS (
        SELECT candidate_ids,
               ROW_NUMBER() OVER (ORDER BY embedding <=> CAST(:embedding AS vector)) AS place
        FROM transcript_units
        WHERE note_id = :note_id AND kind = :batch_kind AND embedding IS NOT NULL
          AND CAST(:embedding AS vector) IS NOT NULL
        ORDER BY embedding <=> CAST(:embedding AS vector)
        LIMIT :revival_batches
    ),
    revived AS (
        SELECT revived_id, MIN(place) AS place
        FROM nearest, unnest(nearest.candidate_ids) AS revived_id
        GROUP BY revived_id
    )
    SELECT candidate.candidate_id, candidate.revision, candidate.status,
           similarity(candidate.content, :text) AS surface,
           CASE WHEN candidate.embedding IS NULL OR CAST(:embedding AS vector) IS NULL THEN NULL
                ELSE 1 - (candidate.embedding <=> CAST(:embedding AS vector)) END AS semantic,
           (SELECT max(sequence) FROM unnest(candidate.evidence_sequences) AS sequence)
               AS last_sequence,
           revived.place AS revival_place
    FROM candidate_index AS candidate
    LEFT JOIN revived ON revived.revived_id = candidate.candidate_id
    WHERE candidate.note_id = :note_id
    """
)
"""세 축을 한 질의로 잽니다.

**닫힌 후보도 걸러내지 않습니다.** 여기서 빼면 부르는 쪽이 "색인이 모른다" 와 "색인이
닫힌 것으로 안다" 를 구분할 수 없어, 색인이 **앞선** 것을 피드가 밀린 것으로 오진합니다.
순위에서 빼는 것은 `retrieve` 가 합니다.

**색인을 타는 자리가 아닙니다.** 회의 하나의 후보는 100 남짓이라 `note_id` 색인으로
좁히고 나면 전수 계산이 더 빠릅니다. trgm GIN 과 HNSW 가 값을 하는 것은 회의 **간**
검색이고, 그것은 `transcripts` tool 의 경로입니다.
"""


class PgContextIndex(ContextIndex, ShortlistIndex):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        revival_batches: int,
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings
        self._revival_batches = revival_batches

    async def measure(self, probe: ShortlistProbe) -> tuple[IndexedCandidate, ...]:
        params = {
            "note_id": str(probe.note_id),
            "text": probe.text,
            "embedding": _literal(probe.embedding) if probe.embedding else None,
            "batch_kind": UnitKind.BATCH.value,
            "revival_batches": self._revival_batches,
        }
        async with self._session_factory() as session:
            rows = (await session.execute(_MEASURE, params)).all()
        return tuple(
            IndexedCandidate(
                candidate_id=parse_tsid(candidate_id),
                revision=revision,
                status=CandidateStatus(status),
                surface=float(surface),
                semantic=None if semantic is None else float(semantic),
                last_evidence_sequence=last_sequence,
                revival_place=revival_place,
            )
            for (
                candidate_id,
                revision,
                status,
                surface,
                semantic,
                last_sequence,
                revival_place,
            ) in rows
        )

    async def upsert_candidates(self, note_id: Tsid, revisions: Sequence[FeedRevision]) -> None:
        if not revisions:
            return
        rows = [_candidate_values(note_id, revision) for revision in revisions]
        links = [
            {
                "note_id": str(note_id),
                "kind": UnitKind.BATCH.value,
                "candidate_id": str(revision.candidate_id),
                "created_sequence": revision.created_sequence,
            }
            for revision in revisions
        ]
        async with self._session_factory() as session, session.begin():
            await session.execute(_upsert_statement(), rows)
            await session.execute(_LINK_BATCH, links)

    async def add_evidence(self, note_id: Tsid, additions: Sequence[EvidenceAddition]) -> None:
        if not additions:
            return
        rows = [
            {
                "note_id": str(note_id),
                "candidate_id": str(addition.candidate_id),
                "revision": addition.revision,
                "evidence": json.dumps(_evidence_json(addition.evidence)),
                "sequences": _sequences(addition.evidence),
            }
            for addition in additions
        ]
        async with self._session_factory() as session, session.begin():
            await session.execute(_ADD_EVIDENCE, rows)

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        candidates, units = await self._pending(note_id, limit)
        texts = [body for _, body in (*candidates, *units)]
        if not texts:
            return EmbeddingFill(0, pending=False)
        try:
            vectors = await self._embeddings.aembed_documents(texts)
        except Exception as error:
            if translate(error).kind is FailureKind.PERMISSION_DENIED:
                # **자격 증명 문제라 포기가 아닙니다.** 키를 고치면 같은 입력이 통과하는데
                # 포기로 남기면 그 행들이 영영 임베딩 대상에서 빠집니다. 같은 LLM 자격
                # 증명이라 피드의 인증 갈래로 접어 lane 을 세웁니다.
                raise LiveAuthError("임베딩 자격 증명이 거절당했습니다") from error
            if _retryable(error):
                # 연결·타임아웃·429·5xx 입니다. 다음 주기가 그대로 다시 받습니다.
                raise
            # **결정적 거절입니다.** 묶음으로는 어느 행이 원인인지 모르니 한 줄씩 다시
            # 물어 원인만 포기로 남깁니다. 안 그러면 그 행 하나가 회의를 영원히 동결 못
            # 하게 하고 매 주기 유료 호출을 냅니다.
            return await self._abandon_rejected(note_id, candidates, units)
        # 응답이 요청보다 짧을 수 있습니다. 못 받은 것은 안 쓰고 다음 주기가 다시 삽니다.
        candidate_rows = [
            {"key": key, "text": body, "embedding": _literal(vector)}
            for (key, body), vector in zip(candidates, vectors, strict=False)
        ]
        unit_rows = [
            {"key": key, "embedding": _literal(vector)}
            for (key, _), vector in zip(units, vectors[len(candidates) :], strict=False)
        ]
        async with self._session_factory() as session, session.begin():
            if candidate_rows:
                await session.execute(_SAVE_CANDIDATE_EMBEDDING, candidate_rows)
            if unit_rows:
                await session.execute(_SAVE_UNIT_EMBEDDING, unit_rows)
            # **쓴 뒤에 남은 것을 직접 봅니다.** 채운 개수로 대신하면 provider 가 짧게
            # 답한 만큼이 "채울 것 없음" 으로 읽혀 그 행이 영영 안 채워집니다.
            pending = await session.scalar(_PENDING_EMBEDDINGS, {"note_id": str(note_id)})
        return EmbeddingFill(len(candidate_rows) + len(unit_rows), pending=bool(pending))

    async def _abandon_rejected(
        self,
        note_id: Tsid,
        candidates: list[tuple[str, str]],
        units: list[tuple[int, str]],
    ) -> EmbeddingFill:
        """한 줄씩 다시 물어 결정적으로 거절당한 행만 포기로 남깁니다.

        묶음 하나가 거절당했다고 그 안의 멀쩡한 행까지 포기하면 그 회의의 의미 축이
        통째로 사라집니다. **드문 경로라 한 줄씩 묻는 값을 냅니다** — 대신 DB 쓰기는
        아래에서 표별로 묶어 질의 수를 상수로 둡니다.

        여기서도 실패를 셋으로 가릅니다. 인증은 올리고, 일시 실패는 남은 행을 다음
        주기에 넘기고, 입력 거절만 표식하고 넘어갑니다.
        """
        embedded: dict[bool, list[dict[str, Any]]] = {True: [], False: []}
        rejected: dict[bool, list[dict[str, Any]]] = {True: [], False: []}
        mark = json.dumps({ABANDONED_KEY: "provider_rejected"})
        candidate_keys = {key for key, _ in candidates}
        for key, body in [*candidates, *units]:
            is_candidate = key in candidate_keys
            try:
                vector = (await self._embeddings.aembed_documents([body]))[0]
            except Exception as error:
                if translate(error).kind is FailureKind.PERMISSION_DENIED:
                    # 여기서 삼키면 lane 이 안 서고 같은 자격 증명으로 매 주기 다시 옵니다.
                    # 이미 산 것은 남기고 올립니다.
                    await self._persist(embedded, rejected)
                    raise LiveAuthError("임베딩 자격 증명이 거절당했습니다") from error
                if not _abandonable(error):
                    # 429·5xx·연결입니다. 남은 행을 다음 주기에 넘깁니다 — 여기서 계속
                    # 두드리면 한 주기에 남은 행 수만큼 유료 호출이 연타로 나갑니다.
                    break
                rejected[is_candidate].append({"key": key, "mark": mark})
                continue
            row = {"key": key, "embedding": _literal(vector)}
            embedded[is_candidate].append({**row, "text": body} if is_candidate else row)
        await self._persist(embedded, rejected)
        filled = len(embedded[True]) + len(embedded[False])
        abandoned = len(rejected[True]) + len(rejected[False])
        return EmbeddingFill(filled, pending=await self._has_pending(note_id), abandoned=abandoned)

    async def _persist(
        self,
        embedded: dict[bool, list[dict[str, Any]]],
        rejected: dict[bool, list[dict[str, Any]]],
    ) -> None:
        """표별로 묶습니다. 질의 수가 행 수에 안 비례해야 합니다 — 넷으로 고정입니다."""
        async with self._session_factory() as session, session.begin():
            await _write(session, _SAVE_CANDIDATE_EMBEDDING, embedded[True])
            await _write(session, _SAVE_UNIT_EMBEDDING, embedded[False])
            await _write(session, _ABANDON_CANDIDATE, rejected[True])
            await _write(session, _ABANDON_UNIT, rejected[False])

    async def _has_pending(self, note_id: Tsid) -> bool:
        async with self._session_factory() as session:
            return bool(await session.scalar(_PENDING_EMBEDDINGS, {"note_id": str(note_id)}))

    async def _pending(
        self, note_id: Tsid, limit: int
    ) -> tuple[list[tuple[str, str]], list[tuple[int, str]]]:
        """후보를 먼저 채웁니다. 한 주기가 사는 임베딩 수는 둘을 합쳐 `limit` 입니다."""
        async with self._session_factory() as session:
            candidates = (
                await session.execute(
                    _PENDING_CANDIDATES, {"note_id": str(note_id), "limit": limit}
                )
            ).all()
            remaining = limit - len(candidates)
            units = (
                (
                    await session.execute(
                        _PENDING_UNITS, {"note_id": str(note_id), "limit": remaining}
                    )
                ).all()
                if remaining > 0
                else []
            )
        return (
            [(key, body) for key, body in candidates],
            [(key, body) for key, body in units],
        )


async def _write(session: AsyncSession, statement: TextClause, rows: list[dict[str, Any]]) -> None:
    if rows:
        await session.execute(statement, rows)


_MERGE_SEQUENCES = text(
    "ARRAY(SELECT DISTINCT unnest("
    "candidate_index.evidence_sequences || excluded.evidence_sequences) ORDER BY 1)"
)

_MERGE_EVIDENCE = text(
    "candidate_index.evidence || COALESCE(("
    "SELECT jsonb_agg(item) FROM jsonb_array_elements(excluded.evidence) AS item"
    " WHERE NOT (candidate_index.evidence_sequences"
    " @> ARRAY[(item->>'sequence')::bigint])), '[]'::jsonb)"
)
"""이미 있는 sequence 의 근거는 안 잇습니다.

REAFFIRM 이 더한 것을 다음 revision 이 누적해 실어 와도 두 벌이 안 됩니다 — 근거 하나가
sequence 하나라는 약속이 `evidence` 와 `evidence_sequences` 양쪽에서 같아야 합니다.
"""


def _abandonable(error: BaseException) -> bool:
    """이 행을 포기해도 되나입니다. 입력을 거절당한 것만 참입니다.

    인증 실패는 다시 물어도 같은 답이지만 **입력 탓이 아닙니다.** 여기서 가르지 않으면
    키를 고쳐도 그 행이 재시도 대상에 안 돌아옵니다.
    """
    return not _retryable(error) and translate(error).kind is not FailureKind.PERMISSION_DENIED


_TRANSIENT_STATUSES = frozenset({408, 429})


def _retryable(error: BaseException) -> bool:
    """다음 주기가 다시 받아도 답이 달라지나입니다.

    상태 코드가 없거나(연결·타임아웃) 5xx 면 참입니다. 4xx 는 같은 입력에 같은 답이라
    거짓입니다 — 초장문이 그 자리입니다. 408·429 는 4xx 지만 기다리면 달라집니다.
    """
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(getattr(error, "response", None), "status_code", None)
    if not isinstance(status, int):
        return True
    return not (400 <= status < 500) or status in _TRANSIENT_STATUSES


def _literal(vector: Sequence[float]) -> str:
    return str(list(vector))


def _upsert_statement() -> Any:
    statement = insert(CandidateIndexRecord)
    excluded = statement.excluded
    return statement.on_conflict_do_update(
        index_elements=[CandidateIndexRecord.candidate_id],
        set_={
            "revision": excluded.revision,
            "kind": excluded.kind,
            "status": excluded.status,
            "close_reason": excluded.close_reason,
            "content": excluded.content,
            "created_sequence": excluded.created_sequence,
            # **근거는 대입이 아니라 합집합입니다.** 새 revision 이 그 시점의 근거만
            # 싣고 오면 대입은 앞서 쌓인 것을 지웁니다 — 색인이 원장보다 후퇴해서
            # 식별자 축이 그 후보를 실제보다 오래된 것으로 잽니다.
            "evidence_sequences": _MERGE_SEQUENCES,
            "evidence": _MERGE_EVIDENCE,
            # content 가 그대로면 이미 산 벡터를 버리지 않습니다. 바뀌었으면 비워서
            # 다음 주기가 새로 삽니다 — 옛 벡터를 물면 의미 축이 거짓말을 합니다.
            "embedding": text(
                "CASE WHEN candidate_index.content = excluded.content "
                "THEN candidate_index.embedding ELSE NULL END"
            ),
            # **포기 표식도 같이 지웁니다.** 초장문으로 거절당한 후보가 정상 길이로
            # AMEND 되면 새 본문은 새로 시도해야 합니다. 안 지우면 재시도 대상에서 영구히
            # 빠져 그 후보가 의미 축에 영영 안 섭니다.
            # `set_` 의 키는 ORM 속성이 아니라 칼럼 이름입니다.
            "metadata": text(
                "CASE WHEN candidate_index.content = excluded.content "
                "THEN candidate_index.metadata "
                f"ELSE candidate_index.metadata - '{ABANDONED_KEY}' END"
            ),
        },
        # 늦게 온 낮은 revision 이 최신을 덮지 않습니다.
        where=CandidateIndexRecord.revision <= excluded.revision,
    )


def _candidate_values(note_id: Tsid, revision: FeedRevision) -> dict[str, Any]:
    return {
        "candidate_id": str(revision.candidate_id),
        "note_id": str(note_id),
        "revision": revision.revision,
        "kind": revision.kind.value,
        "status": revision.status.value,
        "close_reason": revision.close_reason.value if revision.close_reason else None,
        "content": revision.content,
        "created_sequence": revision.created_sequence,
        "evidence_sequences": _sequences(revision.evidence),
        "evidence": _evidence_json(revision.evidence),
        "embedding": None,
        "attributes": {},
    }


def _sequences(evidence: Sequence[FeedEvidence]) -> list[int]:
    return sorted({item.sequence for item in evidence})


def _evidence_json(evidence: Sequence[FeedEvidence]) -> list[dict[str, Any]]:
    return [
        {
            "segmentId": str(item.segment_id),
            "sequence": item.sequence,
            "role": item.role.value,
        }
        for item in evidence
    ]
