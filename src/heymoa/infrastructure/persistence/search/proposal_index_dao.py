"""후보와 배치를 색인하는 쪽입니다. 세 축이 읽는 것이 여기 쌓입니다."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    Select,
    Text,
    Update,
    and_,
    bindparam,
    exists,
    func,
    null,
    or_,
    select,
    union,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import aliased

from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.live.errors import LiveAuthError
from heymoa.application.interfaces.proposal_index import (
    EmbeddingFillDto,
    ProposalIndexReader,
    ProposalIndexWriter,
    ProposalScoreDto,
    RelatedQueryDto,
    ShortlistQueryDto,
)
from heymoa.domain.value_objects.proposal import ProposalStatus
from heymoa.infrastructure.failures import is_rejection
from heymoa.infrastructure.injection import Injected, component
from heymoa.infrastructure.llm.failures import FailureKind, translate
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.columns import fixed
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.deletion.records import DeletedNoteRecord
from heymoa.infrastructure.persistence.search.embeddings import (
    Embeddings,
    EmbeddingStatus,
)
from heymoa.infrastructure.persistence.search.note_lock import lock_note
from heymoa.infrastructure.persistence.search.proposal_index_statements import (
    PROPOSAL,
    UNIT,
    UNITS,
    abandon,
    abandon_candidate,
    link_batch,
    proposal_values,
    revived_query,
    save_candidate_embedding,
    save_unit_embedding,
    upsert_statement,
)
from heymoa.infrastructure.persistence.search.records import (
    ProposalIndexRecord,
)

__all__ = ["ProposalIndexDao"]

"""되돌린 옛 앱은 상태 컬럼이 아니라 metadata 의 이 표식으로 포기를 읽습니다. 상태와 같이
움직여야 롤백한 앱이 되살아난 명제를 영영 안 임베딩하는 일이 없습니다(0010·0011 downgrade 와 같은 키)."""


@component
class ProposalIndexDao(BaseDao, ProposalIndexWriter, ProposalIndexReader):
    def __init__(
        self,
        database: Injected[TransactionRunner],
        embeddings: Injected[Embeddings],
        revival_batches: int,
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings
        self._revival_batches = revival_batches

    @transactional(READ_ONLY)
    def find_scores(self, probe: ShortlistQueryDto) -> tuple[ProposalScoreDto, ...]:
        """검색 축을 한 질의로 잽니다.

        **색인을 타는 자리가 아닙니다.** 회의 하나의 후보는 100 남짓이라 `note_id` 색인으로
        좁히고 나면 전수 계산이 더 빠릅니다. 그래서 `candidate_index` 에는 trgm GIN·HNSW 를 두지
        않습니다(0021). 그 둘이 값을 하는 회의 **간** 검색은 `transcripts` tool 의 경로입니다.
        """
        note_id = str(probe.note_id)
        surface = func.similarity(PROPOSAL.content, probe.text)
        if not probe.embedding:
            statement: Select[Any] = select(PROPOSAL.candidate_id, surface, null(), null()).where(
                PROPOSAL.note_id == note_id
            )
        else:
            revived = revived_query(note_id, list(probe.embedding), self._revival_batches)
            statement = (
                select(
                    PROPOSAL.candidate_id,
                    surface,
                    1 - PROPOSAL.embedding.cosine_distance(list(probe.embedding)),
                    revived.c.place,
                )
                .outerjoin(revived, revived.c.revived_id == PROPOSAL.candidate_id)
                .where(PROPOSAL.note_id == note_id)
            )
        return tuple(
            ProposalScoreDto(
                proposal_id=parse_tsid(proposal_id),
                surface=float(surface_score),
                semantic=None if semantic is None else float(semantic),
                revival_place=revival_place,
            )
            for proposal_id, surface_score, semantic, revival_place in current_session().execute(
                statement
            )
        )

    async def find_related_scores(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto]
    ) -> tuple[tuple[ProposalScoreDto, ...], ...]:
        if not probes:
            return ()
        return await self._measure_related(note_id, probes)

    @transactional(READ_ONLY)
    def _measure_related(
        self, note_id: Tsid, probes: Sequence[RelatedQueryDto]
    ) -> tuple[tuple[ProposalScoreDto, ...], ...]:
        """명제 여럿의 검색 축을 한 질의로 잽니다. 의미 축은 그 명제의 저장된 임베딩으로 잽니다.

        `measure_axes` 처럼 회의 하나로 좁힌 전수 계산입니다. 질의 수 × 회의 명제 수 행이 나옵니다.
        """
        note = str(note_id)
        texts = ARRAY(Text())
        given = (
            func.unnest(
                bindparam("ids", [str(probe.proposal_id) for probe in probes], type_=texts),
                bindparam("texts", [probe.text for probe in probes], type_=texts),
            )
            .table_valued("source_id", "query_text", with_ordinality="ordinal")
            .render_derived(name="probes")
        )
        source, candidate = aliased(ProposalIndexRecord), aliased(ProposalIndexRecord)
        statement = (
            select(
                given.c.ordinal,
                candidate.candidate_id,
                func.similarity(candidate.content, given.c.query_text),
                1 - candidate.embedding.cosine_distance(source.embedding),
            )
            .select_from(given)
            .outerjoin(
                source, and_(source.candidate_id == given.c.source_id, source.note_id == note)
            )
            # 후보 풀은 열린 명제뿐이라 닫힌 명제는 재지 않습니다.
            .join(
                candidate,
                and_(candidate.note_id == note, candidate.status == ProposalStatus.OPEN.value),
            )
            .order_by(given.c.ordinal)
        )
        measured: list[list[ProposalScoreDto]] = [[] for _ in probes]
        # 같은 명제가 질의마다 한 줄씩 옵니다. 명제마다 한 번만 풉니다.
        ids: dict[str, Tsid] = {}
        for ordinal, proposal_id, surface, semantic in current_session().execute(statement):
            if proposal_id not in ids:
                ids[proposal_id] = parse_tsid(proposal_id)
            measured[int(ordinal) - 1].append(
                ProposalScoreDto(
                    proposal_id=ids[proposal_id],
                    surface=float(surface),
                    semantic=None if semantic is None else float(semantic),
                )
            )
        return tuple(tuple(axes) for axes in measured)

    @transactional()
    def upsert_all(self, note_id: Tsid, proposals: Sequence[ProposalDto]) -> None:
        """새 명제와 판이 오른 명제만 씁니다. 판이 같으면 본문·상태도 같습니다.

        스냅숏은 cycle 마다 명제 전부를 줍니다. 전부 쓰면 실제 회의 12 개에서 최종 명제의
        32 배를 썼습니다. 판은 서버가 변경마다 올리는 낙관적 동시성 키라(`expectedTargetRevision`)
        같은 판이면 다시 쓸 것이 없습니다.

        열린 명제를 쓰면 같은 트랜잭션에서 회의를 관계 판정 대기로 표시합니다. 이미 판정받은 명제도
        표시하지만, 폴링이 남은 것 없이 읽고 바로 지웁니다.
        """
        if not proposals:
            return
        session = current_session()
        lock_note(str(note_id))
        if session.scalar(select(exists().where(DeletedNoteRecord.note_id == note_id))):
            return
        known = dict(
            session.execute(
                select(PROPOSAL.candidate_id, PROPOSAL.revision).where(
                    PROPOSAL.note_id == str(note_id)
                )
            )
            .tuples()
            .all()
        )
        changed = [p for p in proposals if known.get(str(p.id), -1) < p.revision]
        if not changed:
            return
        session.execute(upsert_statement(), [proposal_values(note_id, p) for p in changed])
        fresh = [p for p in changed if str(p.id) not in known]
        if fresh:
            session.execute(
                link_batch(str(note_id)),
                [{"proposal": str(p.id), "created": p.created_sequence} for p in fresh],
            )

    @transactional(READ_ONLY)
    def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        """임베딩을 안 산 행이 있는 회의입니다. 두 테이블의 `*_embedding_pending` 부분 색인을 탑니다."""
        pending = EmbeddingStatus.PENDING
        statement = union(
            select(PROPOSAL.note_id).where(fixed(PROPOSAL.embedding_status, pending)),
            select(UNIT.note_id).where(fixed(UNIT.embedding_status, pending)),
        ).limit(limit)
        return tuple(parse_tsid(note_id) for note_id in current_session().scalars(statement))

    async def update_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFillDto:
        candidates, units = await self._load_pending(note_id, limit)
        texts = [body for _, body in (*candidates, *units)]
        if not texts:
            return EmbeddingFillDto(0, pending=False)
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
        pending = await self._save_embeddings(note_id, candidate_rows, unit_rows)
        return EmbeddingFillDto(len(candidate_rows) + len(unit_rows), pending=pending)

    @transactional()
    def _save_embeddings(
        self,
        note_id: Tsid,
        candidate_rows: list[dict[str, Any]],
        unit_rows: list[dict[str, Any]],
    ) -> bool:
        _write_rows(save_candidate_embedding(), candidate_rows)
        _write_rows(save_unit_embedding(), unit_rows)
        # **쓴 뒤에 남은 것을 직접 봅니다.** 채운 개수로 대신하면 provider 가 짧게
        # 답한 만큼이 "채울 것 없음" 으로 읽혀 그 행이 영영 안 채워집니다.
        return _has_pending(note_id)

    async def _abandon_rejected(
        self,
        note_id: Tsid,
        candidates: list[tuple[str, str]],
        units: list[tuple[int, str]],
    ) -> EmbeddingFillDto:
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
                rejected[is_candidate].append(
                    {"key": key, "text": body} if is_candidate else {"key": key}
                )
                continue
            row = {"key": key, **self._embedding_values(vector)}
            embedded[is_candidate].append({**row, "text": body} if is_candidate else row)
        await self._persist(embedded, rejected)
        filled = len(embedded[True]) + len(embedded[False])
        abandoned = len(rejected[True]) + len(rejected[False])
        return EmbeddingFillDto(filled, pending=await self._pending(note_id), abandoned=abandoned)

    @transactional()
    def _persist(
        self,
        embedded: dict[bool, list[dict[str, Any]]],
        rejected: dict[bool, list[dict[str, Any]]],
    ) -> None:
        """표별로 묶습니다. 질의 수가 행 수에 안 비례해야 합니다 — 넷으로 고정입니다."""
        _write_rows(save_candidate_embedding(), embedded[True])
        _write_rows(save_unit_embedding(), embedded[False])
        _write_rows(abandon_candidate(), rejected[True])
        _write_rows(abandon(UNITS, UNITS.c.id), rejected[False])

    def _embedding_values(self, vector: Sequence[float]) -> dict[str, Any]:
        return {"vector": list(vector), "model": self._embeddings.model}

    @transactional(READ_ONLY)
    def _pending(self, note_id: Tsid) -> bool:
        return _has_pending(note_id)

    @transactional(READ_ONLY)
    def _load_pending(
        self, note_id: Tsid, limit: int
    ) -> tuple[list[tuple[str, str]], list[tuple[int, str]]]:
        """후보를 먼저 채웁니다. 한 주기가 사는 임베딩 수는 둘을 합쳐 `limit` 입니다.

        **후보 id 순입니다.** TSID 가 시간순이라 먼저 생긴 후보가 먼저 채워집니다.
        """
        session = current_session()
        note = str(note_id)
        pending = EmbeddingStatus.PENDING
        candidates = session.execute(
            select(PROPOSAL.candidate_id, PROPOSAL.content)
            .where(PROPOSAL.note_id == note, fixed(PROPOSAL.embedding_status, pending))
            .order_by(PROPOSAL.candidate_id)
            .limit(limit)
        ).tuples()
        found = list(candidates)
        remaining = limit - len(found)
        if remaining <= 0:
            return found, []
        units = session.execute(
            select(UNIT.id, UNIT.text)
            .where(UNIT.note_id == note, fixed(UNIT.embedding_status, pending))
            .order_by(UNIT.id)
            .limit(remaining)
        ).tuples()
        return found, list(units)


def _has_pending(note_id: Tsid) -> bool:
    """이 회의에 임베딩이 아직 없는 행이 남았나입니다."""
    note, pending = str(note_id), EmbeddingStatus.PENDING
    statement = select(
        or_(
            exists().where(PROPOSAL.note_id == note, fixed(PROPOSAL.embedding_status, pending)),
            exists().where(UNIT.note_id == note, fixed(UNIT.embedding_status, pending)),
        )
    )
    return bool(current_session().scalar(statement))


def _write_rows(statement: Update, rows: list[dict[str, Any]]) -> None:
    if rows:
        current_session().execute(statement, rows)


def _is_abandonable(error: BaseException) -> bool:
    """이 행을 포기해도 되나입니다. 입력을 거절당한 것만 참입니다.

    인증 실패는 다시 물어도 같은 답이지만 **입력 탓이 아닙니다.** 여기서 가르지 않으면
    키를 고쳐도 그 행이 재시도 대상에 안 돌아옵니다.
    """
    return not _is_retryable(error) and translate(error).kind is not FailureKind.PERMISSION_DENIED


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
    return not is_rejection(status)
