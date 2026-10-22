"""프로젝트 지식 색인입니다. 서버 원본에서 언제든 다시 만들 수 있는 파생 데이터입니다."""

from collections.abc import Sequence
from typing import Annotated, Any, cast

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Float,
    Select,
    Table,
    Text,
    and_,
    bindparam,
    case,
    delete,
    func,
    null,
    or_,
    select,
    true,
    update,
)
from sqlalchemy import cast as cast_to
from sqlalchemy.dialects.postgresql import ARRAY, insert

from heymoa.application.dto.meeting_analysis.input import MeetingProposalDto
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.interfaces.project_knowledge_index import (
    EligibleScoresDto,
    KnowledgeScoreDto,
    ProjectKnowledgeRepository,
    ScoreFloorDto,
)
from heymoa.domain.exceptions import SearchUnavailableError
from heymoa.infrastructure.error_mapping import error_mapped
from heymoa.infrastructure.injection import Inject, component
from heymoa.infrastructure.persistence.database.base_dao import BaseDao, transactional
from heymoa.infrastructure.persistence.database.transaction import (
    READ_ONLY,
    current_session,
)
from heymoa.infrastructure.persistence.database.transaction_runner import TransactionRunner
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS, Embeddings
from heymoa.infrastructure.persistence.search.records import ProposalIndexRecord
from heymoa.infrastructure.persistence.search.records.project_knowledge_item import (
    ProjectKnowledgeItemRecord,
    ProjectKnowledgeVersionRecord,
    to_approved_item,
    to_index_row,
)
from heymoa.infrastructure.persistence.search.unavailable import UNAVAILABLE

__all__ = ["ProjectKnowledgeDao"]

_ITEM = ProjectKnowledgeItemRecord
_ITEMS = cast(Table, ProjectKnowledgeItemRecord.__table__)
_VERSION = ProjectKnowledgeVersionRecord
_TEXTS = ARRAY(Text())

_EVERY_PAIR = ScoreFloorDto(surface=0.0, semantic=1.0)
"""`similarity()` 는 0 이상이라 표면 문턱 0 이면 모든 쌍이 넘습니다."""


@component
class ProjectKnowledgeDao(BaseDao, ProjectKnowledgeRepository):
    def __init__(
        self,
        database: Annotated[TransactionRunner, Inject],
        embeddings: Annotated[Embeddings, Inject],
        embedding_batch: int,
    ) -> None:
        super().__init__(database)
        self._embeddings = embeddings
        self._embedding_batch = embedding_batch

    @transactional(READ_ONLY)
    def find_version(self, project_id: Tsid) -> int | None:
        version = current_session().scalar(
            select(_VERSION.approval_version).where(_VERSION.project_id == str(project_id))
        )
        return None if version is None else int(version)

    async def apply_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        if not await self._write_changes(project_id, approval_version, items, ended):
            return False
        await self._fill_embeddings(project_id)
        return True

    @transactional()
    def advance_version(self, project_id: Tsid, approval_version: int) -> None:
        current_session().execute(_advance_version(str(project_id), approval_version))

    async def find_all_by_references(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> tuple[ApprovedItemDto, ...]:
        if not references:
            return ()
        loaded = await self._load_items(project_id, references)
        return tuple(loaded[reference] for reference in references if reference in loaded)

    @error_mapped(UNAVAILABLE)
    async def find_scores(
        self, project_id: Tsid, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        if not queries or not await self._count_items(project_id):
            return tuple(() for _ in queries)
        try:
            vectors = await self._embed(list(queries))
        except Exception as error:
            raise SearchUnavailableError("지식 검색어를 임베딩하지 못했습니다") from error
        return await self._measure(project_id, queries, vectors, _EVERY_PAIR)

    async def find_eligible_scores(
        self, project_id: Tsid, proposals: tuple[MeetingProposalDto, ...], floor: ScoreFloorDto
    ) -> EligibleScoresDto:
        items = await self._count_items(project_id) if proposals else 0
        if not items:
            return EligibleScoresDto(tuple(() for _ in proposals), 0)
        texts = tuple(proposal.content for proposal in proposals)
        vectors = await self._proposal_vectors(proposals)
        per_query = await self._measure(project_id, texts, vectors, floor)
        return EligibleScoresDto(per_query, len(proposals) * items)

    @transactional(READ_ONLY)
    def _load_items(
        self, project_id: Tsid, references: tuple[ApprovedReferenceDto, ...]
    ) -> dict[ApprovedReferenceDto, ApprovedItemDto]:
        statement = select(
            _ITEM.item_id,
            _ITEM.revision,
            _ITEM.kind,
            _ITEM.content,
            _ITEM.task_status,
            _ITEM.assignee_type,
            _ITEM.assignee_ref,
            _ITEM.assignee_name,
            _ITEM.due,
            _ITEM.evidence,
        ).where(
            _ITEM.project_id == str(project_id),
            _ITEM.item_id.in_([str(reference.id) for reference in references]),
        )
        items = map(to_approved_item, current_session().execute(statement))
        return {item.reference: item for item in items}

    @transactional(READ_ONLY)
    def _count_items(self, project_id: Tsid) -> int:
        statement = select(func.count()).where(_ITEM.project_id == str(project_id))
        return int(current_session().scalar(statement) or 0)

    async def _proposal_vectors(self, proposals: tuple[MeetingProposalDto, ...]) -> list[str]:
        """저장본이 있는 명제는 그것을 쓰고, 없는 명제만 삽니다.

        id·revision·문장이 모두 같아야 저장본입니다. 검토 화면에서 문장이 바뀌면 revision 이 올라
        옛 문장의 임베딩을 쓰지 않습니다.
        """
        stored = await self._stored_embeddings([str(p.reference.id) for p in proposals])
        keys = [
            (str(proposal.reference.id), proposal.reference.revision, proposal.content)
            for proposal in proposals
        ]
        missing = [index for index, key in enumerate(keys) if key not in stored]
        bought = iter(await self._embed([proposals[index].content for index in missing]))
        return [stored[key] if key in stored else next(bought) for key in keys]

    @transactional(READ_ONLY)
    def _stored_embeddings(self, ids: list[str]) -> dict[tuple[str, int, str], str]:
        """실시간 분류가 이미 산 명제 임베딩입니다(APP-856). 같은 모델로 만든 것만 씁니다."""
        proposal = ProposalIndexRecord
        statement = select(
            proposal.candidate_id,
            proposal.revision,
            proposal.content,
            cast_to(proposal.embedding, Text),
        ).where(
            proposal.candidate_id.in_(ids),
            proposal.embedding.is_not(None),
            proposal.embedding_model == self._embeddings.model,
        )
        return {
            (candidate_id, int(revision), content): vector
            for candidate_id, revision, content, vector in current_session().execute(statement)
        }

    async def _embed(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        vectors = await self._embeddings.aembed_documents(texts)
        if len(vectors) != len(texts):
            raise ValueError("질의 임베딩 수가 질의 수와 다릅니다")
        return [_literal(vector) for vector in vectors]

    @transactional(READ_ONLY)
    def _measure(
        self,
        project_id: Tsid,
        queries: tuple[str, ...],
        vectors: list[str],
        floor: ScoreFloorDto,
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        measured: list[list[KnowledgeScoreDto]] = [[] for _ in queries]
        # 같은 항목이 질의마다 한 줄씩 옵니다. 항목마다 한 번만 풉니다.
        references: dict[tuple[str, int], ApprovedReferenceDto] = {}
        statement = _measure_statement(project_id, queries, vectors, floor)
        for ordinal, item_id, revision, surface, semantic in current_session().execute(statement):
            key = (item_id, int(revision))
            if key not in references:
                references[key] = ApprovedReferenceDto(parse_tsid(item_id), key[1])
            measured[int(ordinal) - 1].append(
                KnowledgeScoreDto(
                    references[key],
                    float(surface),
                    None if semantic is None else float(semantic),
                )
            )
        return tuple(tuple(axes) for axes in measured)

    @transactional()
    def _write_changes(
        self,
        project_id: Tsid,
        approval_version: int,
        items: tuple[ApprovedItemDto, ...],
        ended: tuple[Tsid, ...],
    ) -> bool:
        """쓰기 시작한 판을 표시하고 끝난 항목을 지운 뒤 바뀐 항목을 덮어씁니다.

        더 새 판이 이미 표시돼 있으면 아무것도 쓰지 않고 거짓입니다. 한 트랜잭션이라 반쯤 쓴 쪽이 남지 않습니다.
        """
        session = current_session()
        if session.scalar(_mark_writing(str(project_id), approval_version)) is None:
            return False
        if ended:
            session.execute(
                delete(_ITEM).where(
                    _ITEM.project_id == str(project_id),
                    _ITEM.item_id.in_([str(item_id) for item_id in ended]),
                )
            )
        if items:
            session.execute(_upsert_items(), [to_index_row(project_id, item) for item in items])
        return True

    async def _fill_embeddings(self, project_id: Tsid) -> None:
        """임베딩이 없는 행을 묶음으로 채웁니다.

        벡터 수가 본문 수와 다르면 어느 벡터가 어느 본문 것인지 알 수 없어 하나도 적지 않고 실패합니다.
        """
        # 제공자 요청 크기 상한(index_embedding_batch)만큼 묶어 사므로 묶음 수만큼 돕니다.
        while pending := await self._load_unembedded(project_id):
            vectors = await self._embeddings.aembed_documents([content for _, content in pending])
            if len(vectors) != len(pending):
                raise ValueError("본문 임베딩 수가 본문 수와 다릅니다")
            await self._save_embeddings(
                [
                    {"project": str(project_id), "item": item_id, "body": content, "vector": vector}
                    for (item_id, content), vector in zip(pending, vectors, strict=True)
                ]
            )

    @transactional(READ_ONLY)
    def _load_unembedded(self, project_id: Tsid) -> list[tuple[str, str]]:
        statement = (
            select(_ITEM.item_id, _ITEM.content)
            .where(_ITEM.project_id == str(project_id), _ITEM.embedding.is_(None))
            .order_by(_ITEM.item_id)
            .limit(self._embedding_batch)
        )
        return list(current_session().execute(statement).tuples())

    @transactional()
    def _save_embeddings(self, rows: list[dict[str, Any]]) -> None:
        """그 사이 본문이 바뀌었으면 안 씁니다. 옛 본문의 벡터를 물면 의미 축이 거짓입니다."""
        statement = (
            update(_ITEMS)
            .where(
                _ITEMS.c.project_id == bindparam("project"),
                _ITEMS.c.item_id == bindparam("item"),
                _ITEMS.c.content == bindparam("body"),
            )
            .values(
                embedding=bindparam("vector", type_=Vector(DIMENSIONS)),
                embedding_model=self._embeddings.model,
            )
        )
        current_session().execute(statement, rows)


def _mark_writing(project_id: str, approval_version: int) -> Any:
    """그 판의 쪽을 쓰기 시작했다고 표시합니다. 더 새 판이 이미 표시돼 있으면 아무 행도 돌려주지 않습니다.

    `replacing_version` 이 그 표시입니다. 늦게 온 옛 판의 쪽이 새 판이 지운 항목을 되살리지 못하게 막습니다.
    """
    statement = insert(_VERSION).values(
        project_id=project_id, approval_version=None, replacing_version=approval_version
    )
    return statement.on_conflict_do_update(
        index_elements=[_VERSION.project_id],
        set_={"replacing_version": statement.excluded.replacing_version},
        where=_VERSION.replacing_version <= statement.excluded.replacing_version,
    ).returning(_VERSION.project_id)


def _advance_version(project_id: str, approval_version: int) -> Any:
    """적힌 승인 버전보다 클 때만 바꿉니다. 늦게 끝난 옛 따라잡기가 판을 되돌리지 못합니다."""
    statement = insert(_VERSION).values(
        project_id=project_id,
        approval_version=approval_version,
        replacing_version=approval_version,
    )
    return statement.on_conflict_do_update(
        index_elements=[_VERSION.project_id],
        set_={
            "approval_version": func.greatest(
                _VERSION.approval_version, statement.excluded.approval_version
            )
        },
        where=_VERSION.replacing_version <= statement.excluded.approval_version,
    )


def _upsert_items() -> Any:
    """저장된 것보다 옛 revision 은 쓰지 않습니다. 같으면 산 벡터를 두고, 바뀌었으면 비워서 새로 삽니다."""
    statement = insert(_ITEM)
    excluded = statement.excluded
    same = _ITEM.revision == excluded.revision
    copied = (
        "revision",
        "kind",
        "content",
        "task_status",
        "assignee_type",
        "assignee_ref",
        "assignee_name",
        "due",
        "evidence",
    )
    return statement.on_conflict_do_update(
        index_elements=[_ITEM.project_id, _ITEM.item_id],
        set_={
            **{name: excluded[name] for name in copied},
            "embedding": case((same, _ITEM.embedding), else_=null()),
            "embedding_model": case((same, _ITEM.embedding_model), else_=null()),
        },
        where=_ITEM.revision <= excluded.revision,
    )


def _measure_statement(
    project_id: Tsid, queries: tuple[str, ...], vectors: list[str], floor: ScoreFloorDto
) -> Select[Any]:
    """질의 전체를 한 번에 잽니다. 프로젝트로 좁히고 나면 질의마다 항목 전체를 재는 전수 계산이면 충분합니다.

    질의 벡터는 `queries` 에서 한 번만 바꿉니다. 맞대는 자리에서 바꾸면 쌍마다 벡터 문자열을 다시 파싱해
    운영 규모(명제 430 × 항목 815)에서 시간의 대부분이 거기 듭니다(APP-847 measure.md). 의미 축이 없으면
    `semantic >= …` 가 참이 아니어서 표면 축으로만 넘습니다. 영벡터의 코사인은 `NaN` 인데 Postgres 는 `NaN` 을
    어느 수보다 크게 비교하므로, 문턱 미달로 따로 빼야 Python 의 비교와 같은 쪽으로 갈립니다.
    """
    given = (
        func.unnest(
            bindparam("texts", list(queries), type_=_TEXTS),
            bindparam("embeddings", vectors, type_=_TEXTS),
        )
        .table_valued("query_text", "query_embedding", with_ordinality="ordinal")
        .render_derived(name="given")
    )
    asked = (
        select(
            given.c.ordinal,
            given.c.query_text,
            cast_to(given.c.query_embedding, Vector(DIMENSIONS)).label("query_vector"),
        )
        .cte("queries")
        .prefix_with("MATERIALIZED")
    )
    scored = (
        select(
            asked.c.ordinal,
            _ITEM.item_id,
            _ITEM.revision,
            func.similarity(_ITEM.content, asked.c.query_text).label("surface"),
            (1 - _ITEM.embedding.cosine_distance(asked.c.query_vector)).label("semantic"),
        )
        .select_from(asked)
        .join(_ITEM, true())
        .where(_ITEM.project_id == str(project_id))
        .cte("scored")
        # 펼치면 문턱 비교와 결과 칸에서 두 축을 두 번씩 계산합니다. 한 번만 계산하면 시간이 절반입니다.
        .prefix_with("MATERIALIZED")
    )
    return (
        select(scored)
        .where(
            or_(
                scored.c.surface >= floor.surface,
                and_(
                    scored.c.semantic >= floor.semantic, scored.c.semantic != cast_to("NaN", Float)
                ),
            )
        )
        .order_by(scored.c.ordinal, scored.c.item_id)
    )


def _literal(vector: Sequence[float]) -> str:
    return str(list(vector))
