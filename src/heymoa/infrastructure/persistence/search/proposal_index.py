"""후보와 배치를 색인하는 쪽입니다. 세 축이 읽는 것이 여기 쌓입니다."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql.elements import TextClause

from heymoa.application.dto.live.proposal import Proposal
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.errors import LiveAuthError
from heymoa.application.interfaces.proposal_index import (
    EmbeddingFill,
    IndexedProposal,
    ProposalIndex,
    RelatedProbe,
    ShortlistIndex,
    ShortlistProbe,
)
from heymoa.domain.value_objects.proposal import ProposalStatus
from heymoa.domain.value_objects.unit_kind import UnitKind
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.persistence.search.embeddings import Embeddings, EmbeddingStatus
from heymoa.infrastructure.persistence.search.rows import ProposalIndexRecord

__all__ = ["PgProposalIndex"]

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

**apply 응답이 `candidateIds` 를 안 줍니다.** 서버가 매긴 정본 id 는 스냅숏에 있고,
`createdSequence` 가 그 후보를 낳은 구간을 가리킵니다.
"""

_KNOWN_REVISIONS = text(
    "SELECT candidate_id, revision FROM candidate_index WHERE note_id = :note_id"
)
"""이미 색인한 명제의 판입니다. `ix_candidate_index_note` 로 회의 하나만 읽습니다."""

_UNEMBEDDED_NOTES = text(
    "SELECT note_id FROM candidate_index WHERE embedding_status = :status "
    "UNION SELECT note_id FROM transcript_units WHERE embedding_status = :status "
    "LIMIT :limit"
)
"""임베딩을 안 산 행이 있는 회의입니다. 두 테이블의 `*_embedding_pending` 부분 색인을 탑니다."""

_PENDING_CANDIDATES = text(
    "SELECT candidate_id, content FROM candidate_index "
    "WHERE note_id = :note_id AND embedding_status = :status "
    "ORDER BY candidate_id LIMIT :limit"
)
"""**후보 id 순입니다.** TSID 가 시간순이라 먼저 생긴 후보가 먼저 채워집니다."""
_PENDING_UNITS = text(
    "SELECT id, text FROM transcript_units "
    "WHERE note_id = :note_id AND embedding_status = :status "
    "ORDER BY id LIMIT :limit"
)
# 되돌린 옛 앱은 상태 컬럼이 아니라 metadata 의 이 표식으로 포기를 읽습니다. 상태와 같이
# 움직여야 롤백한 앱이 되살아난 명제를 영영 안 임베딩하는 일이 없습니다 (0010·0011 downgrade 와 같은 키).
_ABANDON_CANDIDATE = text(
    "UPDATE candidate_index "
    "SET embedding_status = :status, "
    "    metadata = metadata || jsonb_build_object('embedding_abandoned', 'provider_rejected') "
    "WHERE candidate_id = :key"
)
_ABANDON_UNIT = text(
    "UPDATE transcript_units "
    "SET embedding_status = :status, "
    "    metadata = metadata || jsonb_build_object('embedding_abandoned', 'provider_rejected') "
    "WHERE id = :key"
)
_SAVE_CANDIDATE_EMBEDDING = text(
    "UPDATE candidate_index "
    "SET embedding = CAST(:embedding AS vector), embedding_model = :model, "
    "    embedding_status = :status, metadata = metadata - 'embedding_abandoned' "
    "WHERE candidate_id = :key AND content = :text"
)
"""content 가 그 사이 바뀌었으면 안 씁니다. 옛 content 의 벡터를 물면 의미 축이 거짓입니다."""
_SAVE_UNIT_EMBEDDING = text(
    "UPDATE transcript_units "
    "SET embedding = CAST(:embedding AS vector), embedding_model = :model, "
    "    embedding_status = :status, metadata = metadata - 'embedding_abandoned' "
    "WHERE id = :key"
)

_PENDING_EMBEDDINGS = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM candidate_index WHERE note_id = :note_id AND embedding_status = :status
        UNION ALL
        SELECT 1 FROM transcript_units WHERE note_id = :note_id AND embedding_status = :status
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
    SELECT candidate.candidate_id,
           similarity(candidate.content, :text) AS surface,
           CASE WHEN candidate.embedding IS NULL OR CAST(:embedding AS vector) IS NULL THEN NULL
                ELSE 1 - (candidate.embedding <=> CAST(:embedding AS vector)) END AS semantic,
           revived.place AS revival_place
    FROM candidate_index AS candidate
    LEFT JOIN revived ON revived.revived_id = candidate.candidate_id
    WHERE candidate.note_id = :note_id
    """
)
"""검색 축을 한 질의로 잽니다.

**색인을 타는 자리가 아닙니다.** 회의 하나의 후보는 100 남짓이라 `note_id` 색인으로
좁히고 나면 전수 계산이 더 빠릅니다. 그래서 `candidate_index` 에는 trgm GIN·HNSW 를 두지
않습니다(0021). 그 둘이 값을 하는 회의 **간** 검색은 `transcripts` tool 의 경로입니다.
"""

_MEASURE_RELATED = text(
    """
    SELECT probes.ordinal,
           candidate.candidate_id,
           similarity(candidate.content, probes.query_text) AS surface,
           CASE WHEN candidate.embedding IS NULL OR source.embedding IS NULL THEN NULL
                ELSE 1 - (candidate.embedding <=> source.embedding) END AS semantic
    FROM unnest(CAST(:ids AS text[]), CAST(:texts AS text[]))
         WITH ORDINALITY AS probes(source_id, query_text, ordinal)
    LEFT JOIN candidate_index AS source
           ON source.candidate_id = probes.source_id AND source.note_id = :note_id
    JOIN candidate_index AS candidate ON candidate.note_id = :note_id
    ORDER BY probes.ordinal
    """
)
"""명제 여럿의 검색 축을 한 질의로 잽니다. 의미 축은 그 명제의 저장된 임베딩으로 잽니다.

`_MEASURE` 처럼 회의 하나로 좁힌 전수 계산입니다. 질의 수 × 회의 명제 수 행이 나옵니다.
"""


class PgProposalIndex(ProposalIndex, ShortlistIndex):
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        embeddings: Embeddings,
        revival_batches: int,
    ) -> None:
        self._session_factory = session_factory
        self._embeddings = embeddings
        self._revival_batches = revival_batches

    async def measure_axes(self, probe: ShortlistProbe) -> tuple[IndexedProposal, ...]:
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
            IndexedProposal(
                proposal_id=parse_tsid(proposal_id),
                surface=float(surface),
                semantic=None if semantic is None else float(semantic),
                revival_place=revival_place,
            )
            for proposal_id, surface, semantic, revival_place in rows
        )

    async def measure_related(
        self, note_id: Tsid, probes: Sequence[RelatedProbe]
    ) -> tuple[tuple[IndexedProposal, ...], ...]:
        if not probes:
            return ()
        params = {
            "note_id": str(note_id),
            "ids": [str(probe.proposal_id) for probe in probes],
            "texts": [probe.text for probe in probes],
        }
        async with self._session_factory() as session:
            rows = (await session.execute(_MEASURE_RELATED, params)).all()
        measured: list[list[IndexedProposal]] = [[] for _ in probes]
        for ordinal, proposal_id, surface, semantic in rows:
            measured[int(ordinal) - 1].append(
                IndexedProposal(
                    proposal_id=parse_tsid(proposal_id),
                    surface=float(surface),
                    semantic=None if semantic is None else float(semantic),
                )
            )
        return tuple(tuple(axes) for axes in measured)

    async def upsert_proposals(self, note_id: Tsid, proposals: Sequence[Proposal]) -> None:
        """새 명제와 판이 오른 명제만 씁니다. 판이 같으면 본문·상태도 같습니다.

        스냅숏은 cycle 마다 명제 전부를 줍니다. 전부 쓰면 실제 회의 12 개에서 최종 명제의
        32 배를 썼습니다. 판은 서버가 변경마다 올리는 낙관적 동시성 키라(`expectedTargetRevision`)
        같은 판이면 다시 쓸 것이 없습니다.
        """
        if not proposals:
            return
        async with self._session_factory() as session, session.begin():
            known = dict(
                (await session.execute(_KNOWN_REVISIONS, {"note_id": str(note_id)})).tuples().all()
            )
            changed = [p for p in proposals if known.get(str(p.id), -1) < p.revision]
            if not changed:
                return
            await session.execute(
                _upsert_statement(), [_proposal_values(note_id, p) for p in changed]
            )
            fresh = [p for p in changed if str(p.id) not in known]
            if fresh:
                await session.execute(
                    _LINK_BATCH,
                    [
                        {
                            "note_id": str(note_id),
                            "kind": UnitKind.BATCH.value,
                            "candidate_id": str(p.id),
                            "created_sequence": p.created_sequence,
                        }
                        for p in fresh
                    ],
                )

    async def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        async with self._session_factory() as session:
            rows = await session.scalars(
                _UNEMBEDDED_NOTES, {"status": EmbeddingStatus.PENDING, "limit": limit}
            )
            return tuple(parse_tsid(note_id) for note_id in rows)

    async def fill_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFill:
        candidates, units = await self._load_pending(note_id, limit)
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
            if _is_retryable(error):
                # 연결·타임아웃·429·5xx 입니다. 다음 주기가 그대로 다시 받습니다.
                raise
            # **결정적 거절입니다.** 묶음으로는 어느 행이 원인인지 모르니 한 줄씩 다시
            # 물어 원인만 포기로 남깁니다. 안 그러면 그 행 하나가 회의를 영원히 동결 못
            # 하게 하고 매 주기 유료 호출을 냅니다.
            return await self._abandon_rejected(note_id, candidates, units)
        # 응답이 요청보다 짧을 수 있습니다. 못 받은 것은 안 쓰고 다음 주기가 다시 삽니다.
        candidate_rows = [
            {"key": key, "text": body, **self._embedding_values(vector)}
            for (key, body), vector in zip(candidates, vectors, strict=False)
        ]
        unit_rows = [
            {"key": key, **self._embedding_values(vector)}
            for (key, _), vector in zip(units, vectors[len(candidates) :], strict=False)
        ]
        async with self._session_factory() as session, session.begin():
            if candidate_rows:
                await session.execute(_SAVE_CANDIDATE_EMBEDDING, candidate_rows)
            if unit_rows:
                await session.execute(_SAVE_UNIT_EMBEDDING, unit_rows)
            # **쓴 뒤에 남은 것을 직접 봅니다.** 채운 개수로 대신하면 provider 가 짧게
            # 답한 만큼이 "채울 것 없음" 으로 읽혀 그 행이 영영 안 채워집니다.
            pending = await session.scalar(_PENDING_EMBEDDINGS, _remaining_params(note_id))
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
                if not _is_abandonable(error):
                    # 429·5xx·연결입니다. 남은 행을 다음 주기에 넘깁니다 — 여기서 계속
                    # 두드리면 한 주기에 남은 행 수만큼 유료 호출이 연타로 나갑니다.
                    break
                rejected[is_candidate].append({"key": key, "status": EmbeddingStatus.ABANDONED})
                continue
            row = {"key": key, **self._embedding_values(vector)}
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
            await _write_rows(session, _SAVE_CANDIDATE_EMBEDDING, embedded[True])
            await _write_rows(session, _SAVE_UNIT_EMBEDDING, embedded[False])
            await _write_rows(session, _ABANDON_CANDIDATE, rejected[True])
            await _write_rows(session, _ABANDON_UNIT, rejected[False])

    def _embedding_values(self, vector: Sequence[float]) -> dict[str, Any]:
        return {
            "embedding": _literal(vector),
            "model": self._embeddings.model,
            "status": EmbeddingStatus.EMBEDDED,
        }

    async def _has_pending(self, note_id: Tsid) -> bool:
        async with self._session_factory() as session:
            return bool(await session.scalar(_PENDING_EMBEDDINGS, _remaining_params(note_id)))

    async def _load_pending(
        self, note_id: Tsid, limit: int
    ) -> tuple[list[tuple[str, str]], list[tuple[int, str]]]:
        """후보를 먼저 채웁니다. 한 주기가 사는 임베딩 수는 둘을 합쳐 `limit` 입니다."""
        async with self._session_factory() as session:
            candidates = (
                await session.execute(
                    _PENDING_CANDIDATES, {**_remaining_params(note_id), "limit": limit}
                )
            ).all()
            remaining = limit - len(candidates)
            units = (
                (
                    await session.execute(
                        _PENDING_UNITS, {**_remaining_params(note_id), "limit": remaining}
                    )
                ).all()
                if remaining > 0
                else []
            )
        return (
            [(key, body) for key, body in candidates],
            [(key, body) for key, body in units],
        )


def _remaining_params(note_id: Tsid) -> dict[str, Any]:
    """아직 임베딩을 안 산 행을 고르는 조건입니다."""
    return {"note_id": str(note_id), "status": EmbeddingStatus.PENDING}


async def _write_rows(
    session: AsyncSession, statement: TextClause, rows: list[dict[str, Any]]
) -> None:
    if rows:
        await session.execute(statement, rows)


def _is_abandonable(error: BaseException) -> bool:
    """이 행을 포기해도 되나입니다. 입력을 거절당한 것만 참입니다.

    인증 실패는 다시 물어도 같은 답이지만 **입력 탓이 아닙니다.** 여기서 가르지 않으면
    키를 고쳐도 그 행이 재시도 대상에 안 돌아옵니다.
    """
    return not _is_retryable(error) and translate(error).kind is not FailureKind.PERMISSION_DENIED


_TRANSIENT_STATUSES = frozenset({408, 429})


def _is_retryable(error: BaseException) -> bool:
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
    statement = insert(ProposalIndexRecord)
    excluded = statement.excluded
    unchanged = text("candidate_index.content = excluded.content")
    return statement.on_conflict_do_update(
        index_elements=[ProposalIndexRecord.candidate_id],
        set_={
            "content": excluded.content,
            "revision": excluded.revision,
            "kind": excluded.kind,
            "status": excluded.status,
            "close_reason": excluded.close_reason,
            # content 가 그대로면 이미 산 벡터를 버리지 않습니다. 바뀌었으면 비워서
            # 다음 주기가 새로 삽니다 — 옛 벡터를 물면 의미 축이 거짓말을 합니다.
            # **포기한 후보도 그때 되살아납니다.** 초장문으로 거절당한 것이 정상 길이로
            # AMEND 되면 새 본문은 새로 시도해야 합니다.
            "embedding": text(
                f"CASE WHEN {unchanged} THEN candidate_index.embedding ELSE NULL END"
            ),
            "embedding_model": text(
                f"CASE WHEN {unchanged} THEN candidate_index.embedding_model ELSE NULL END"
            ),
            "embedding_status": text(
                f"CASE WHEN {unchanged} THEN candidate_index.embedding_status "
                f"ELSE '{EmbeddingStatus.PENDING}' END"
            ),
            ProposalIndexRecord.__table__.c.metadata: text(
                f"CASE WHEN {unchanged} THEN candidate_index.metadata "
                "ELSE candidate_index.metadata - 'embedding_abandoned' END"
            ),
        },
        # 늦게 닿은 낡은 판이 최신 본문과 산 벡터를 덮지 않습니다. 같은 판은 다시 써도 같습니다.
        where=text("candidate_index.revision <= excluded.revision"),
    )


def _proposal_values(note_id: Tsid, proposal: Proposal) -> dict[str, Any]:
    return {
        "candidate_id": str(proposal.id),
        "note_id": str(note_id),
        "created_sequence": proposal.created_sequence,
        "content": proposal.content,
        "embedding": None,
        "embedding_model": None,
        "embedding_status": EmbeddingStatus.PENDING,
        # 되돌린 옛 앱이 읽는 칸이고, 위 upsert 가 판 역행을 막는 데도 씁니다.
        "revision": proposal.revision,
        "kind": proposal.kind.value,
        "status": (ProposalStatus.CLOSED if proposal.closed else ProposalStatus.OPEN).value,
        # 스냅숏은 닫힌 사유를 안 싣습니다. 옛 앱은 이 칸을 읽기만 하고 판정에 안 씁니다.
        "close_reason": None,
        "attributes": {},
    }
